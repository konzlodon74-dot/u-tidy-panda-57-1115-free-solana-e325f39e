"""Cross-sectional momentum rotation for hourly Solana-ecosystem bars.

Every 6 hours the seven assets are ranked by a blend of trailing 12h and 24h
log returns, penalised by realised hourly volatility. The top three are held
equally weighted (per-symbol cap ~30% of equity); anything that falls out of
the top three, or drops sharply over 6 hours, is sold. If equity falls more
than ~12% below its peak, exposure is cut hard until the drawdown recovers.
Fully deterministic: no clock, no randomness, no network.
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
# Tiny stability prior so the very first ranking (little history) prefers the
# liquid majors; real momentum quickly swamps these values.
PRIOR = {"SOL": 0.004, "WETH": 0.003, "JITOSOL": 0.0025, "RAY": 0.001,
         "WIF": 0.0, "POPCAT": 0.0, "FARTCOIN": 0.0}
REBALANCE_EVERY = 6        # hours between rotations
TOP_N = 3
MAX_WEIGHT = 0.30          # per-symbol cap as a fraction of equity
SLIPPAGE_BPS = 500
SHARP_DROP_6H = -0.04      # sell a holding down this much over 6h at rotation
PANIC_DROP_6H = -0.06      # sell immediately, any hour, on this 6h drop
DD_CUT = 0.12              # drawdown from peak that triggers de-risking
DD_RECOVER = 0.06          # drawdown back under this restores full exposure

history = {s: [] for s in SYMBOLS}   # closes, oldest first, one per batch
peak_equity = 0
de_risked = False
tradeable_batches = 0


def log_return(closes, hours):
    """Log return over the last `hours` bars, using whatever history exists."""
    if len(closes) < 2:
        return 0.0
    back = min(hours, len(closes) - 1)
    old, new = closes[-1 - back], closes[-1]
    if old <= 0 or new <= 0:
        return 0.0
    return math.log(new / old)


def hourly_volatility(closes, hours=24):
    """Stdev of hourly log returns over the trailing window."""
    window = closes[-(hours + 1):]
    if len(window) < 3:
        return 0.0
    rets = [math.log(window[i] / window[i - 1])
            for i in range(1, len(window)) if window[i - 1] > 0 and window[i] > 0]
    if len(rets) < 2:
        return 0.0
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


def score(symbol):
    closes = history[symbol]
    momentum = 0.55 * log_return(closes, 12) + 0.45 * log_return(closes, 24)
    return PRIOR.get(symbol, 0.0) + momentum - 0.5 * hourly_volatility(closes)


def position_value(state, symbol):
    held = state.positions.get(symbol)
    return state.value(symbol, held.qty) if held else 0


def on_batch(state, batch):
    global peak_equity, de_risked, tradeable_batches

    for bar in batch.get("bars", []):
        sym = bar.get("symbol")
        if sym in history:
            history[sym].append(int(bar["c"]))
            if len(history[sym]) > 96:
                history[sym] = history[sym][-96:]

    if state.warming_up:
        return []

    equity = max(state.equity, 1)
    peak_equity = max(peak_equity, equity)
    drawdown = 1.0 - equity / peak_equity if peak_equity else 0.0
    if drawdown > DD_CUT:
        de_risked = True
    elif drawdown < DD_RECOVER:
        de_risked = False

    orders = []
    sold = set()

    # Panic exit any hour: a holding in freefall leaves immediately.
    for sym in sorted(state.positions):
        if log_return(history.get(sym, []), 6) < PANIC_DROP_6H:
            orders.append({"side": "sell", "symbol": sym,
                           "qty": state.positions[sym].qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            sold.add(sym)

    is_rotation = (tradeable_batches % REBALANCE_EVERY == 0)
    tradeable_batches += 1
    if not is_rotation:
        return orders

    # Incumbency bonus: a held name must be beaten by a clear margin before
    # it is rotated out, which cuts fee-and-impact churn from near-ties.
    def rank_score(sym):
        return score(sym) + (0.004 if sym in state.positions else 0.0)

    ranked = sorted(SYMBOLS, key=lambda s: (-rank_score(s), s))
    # Only hold names whose momentum is not clearly negative; in a broad
    # selloff this parks the book in cash instead of riding it down.
    targets = [s for s in ranked[:TOP_N] if score(s) > -0.005]
    if not targets and ranked:
        targets = ranked[:1]

    exposure = 0.35 if de_risked else 0.95
    if drawdown > 0.18:
        exposure = 0.15
    target_weight = min(MAX_WEIGHT, exposure / len(targets))

    # Sell dropouts and sharp fallers; trim anything far above target.
    for sym in sorted(state.positions):
        if sym in sold:
            continue
        held = state.positions[sym]
        value = position_value(state, sym)
        if sym not in targets or log_return(history.get(sym, []), 6) < SHARP_DROP_6H:
            orders.append({"side": "sell", "symbol": sym, "qty": held.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            sold.add(sym)
        elif value > (target_weight + 0.05) * equity and held.qty > 0:
            excess = value - target_weight * equity
            trim_qty = int(held.qty * excess / value) if value else 0
            if 0 < trim_qty < held.qty:
                orders.append({"side": "sell", "symbol": sym, "qty": trim_qty,
                               "max_slippage_bps": SLIPPAGE_BPS})

    # Buys are funded from cash on hand only: sell proceeds settle next bar.
    cash_budget = int(state.cash * 0.99)
    wants = []
    for sym in targets:
        if sym in sold:
            continue
        need = target_weight * equity - position_value(state, sym)
        if need > 0.015 * equity:
            wants.append((sym, need))
    total_want = sum(n for _, n in wants)
    for sym, need in wants:
        amount = need
        if total_want > cash_budget and total_want > 0:
            amount = need * cash_budget / total_want
        amount = int(min(amount, state.weight_room(sym), cash_budget))
        # Thin pools punish size: shrink a buy whose modelled price impact
        # exceeds ~1.5% rather than paying it in full.
        impact = state.impact_bps(sym, amount) if amount > 0 else None
        if impact and impact > 150:
            amount = int(amount * 150 / impact)
        if amount > 0.005 * equity:
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": amount,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash_budget -= amount

    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
