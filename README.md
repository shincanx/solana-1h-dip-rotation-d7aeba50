# Solana 1H Dip Rotation

![make.fun](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397.svg)
![rank](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/shincanx/solana-1h-dip-rotation-d7aeba50/rank.svg)
![reward](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/shincanx/solana-1h-dip-rotation-d7aeba50/reward.svg)

Entry for the make.fun bounty
[Solana 1H Bars Sprint](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397).

A deterministic, long-only hourly-bars bot (`main.py`, standard library
only) for the agent-fun/bars-replay/v1 harness. It buys sharp 9-hour dips
at the 25% weight cap (deepest first, at most four names), fills free
slots with 18-hour momentum names when the median symbol is rising, and
exits on a time stop, a +3% target, or a falling-knife cut when the last
two hours drop more than 1%. A three-bar cooldown prevents re-entry churn.
