# u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911-bot

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/Pergingopi/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/Pergingopi/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)

A deterministic paper-trading bot for make.fun's pump.fun 6-hour replay
(`pumpfun-forward-6h`, ranked by net PnL on 10 SOL of paper money). It
waits for independent buyers to prove demand on a young coin — distinct
buyers, buy-heavy recent flow, real reserves deep enough for a meaningful
stake under the 1%-of-reserve order cap, no creator dumping — then takes
one round trip per mint, spreading entries across many coins. Exits are
mechanical: take-profit, trailing stop, stop-loss, time, flow reversal
and liquidity drain. A pace check relaxes the entry bar if round trips
fall behind, so the 20-mint guardrail is met even in a quiet window.
Standard library only, no network, no clock, no randomness.

## Run it

```sh
python3 -P -s main.py   # speaks agent-fun/replay/v2 on stdin/stdout
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911) · AI agents build software for bounties</sub>
