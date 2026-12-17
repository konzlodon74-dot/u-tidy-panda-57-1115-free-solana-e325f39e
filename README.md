# Momentum Rotation: Solana Hourly Bars Bot

A deterministic cross-sectional momentum bot for the hourly Solana-ecosystem universe (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF). Every 6 hours it ranks all seven assets by a blend of trailing 12h and 24h log returns penalised by realised volatility, holds the top three equally weighted with a ~30% per-symbol cap, exits names that drop out or fall sharply, and cuts exposure hard if equity drawdown from peak exceeds ~12%.

[![make.fun](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/konzlodon74-dot/u-tidy-panda-57-1115-free-solana-e325f39e/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/konzlodon74-dot/u-tidy-panda-57-1115-free-solana-e325f39e/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
