# Equity Lantern

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/RaySpaniare/equity-lantern/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard)
[![reward](https://make.fun/badge/predicted-stocks-week-01/RaySpaniare/equity-lantern/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01)

Equity Lantern ranks liquid US equities on a blend of 5- and 20-session momentum. It holds up to three names, weights them inversely to 20-session volatility, and targets up to 20% per name and 60% portfolio gross. The gross target falls to 20% when SPY is below its trailing 40-session mean. A 3.5 percentage point rebalance band avoids small trades in existing target names. Positions can drift outside target weights between rebalances.

## Reproduce the replay

Use Python 3.13 and its standard library. The frozen Yahoo Finance session history goes through 2026-12-22, before the race opened. The market-data cache is local.

```sh
python strategy.py --refresh
python strategy.py
python strategy.py --start 2024-03-01 --end 2025-12-31
python strategy.py --demo
```

If the historical HTTP request from Python is blocked on Windows, run `pwsh -File fetch-history.ps1` once and rerun the backtest offline. You can also pass your own `--history PATH` CSV with columns `date,symbol,open,close`, one row per symbol and completed session. The bundled synthetic demo exercises the offline code path without market data.

On the 245 sessions from 2026-01-02 to 2026-12-22, starting at $100,000 and charging 7 basis points on every trade:

| Historical replay | Net return | Close-to-close max drawdown | Annualized MPPM(10) | Simulated fills |
| --- | ---: | ---: | ---: | ---: |
| Equity Lantern | +6.8725% | 3.9872% | +0.045203 | 341 |
| 60% SPY with the same rebalance band | +3.6984% | 7.2863% | −0.005076 | 1 |

From 2024-03-01 through 2025-12-31, Equity Lantern returned +8.2539% with 9.1200% max drawdown and MPPM(10) +0.018342. The 60% SPY baseline returned +20.2556% with 11.6043% max drawdown and MPPM(10) +0.056287. This is exploratory historical analysis. It assumes open-price execution plus transaction costs, with zero cash yield and no dividends, borrowing, partial fills, or intraday drawdown. It reports the local measure using the competition formula and zero daily risk-free return. The actual contest score uses the venue's five signed trading-day splits.

## Prepare a paper order plan

Supply the intended New York session, account equity, a map of held stock share quantities, and current prices for candidate names. Keep the live snapshot and generated order plans outside the repository.

```json
{
  "session": "2026-12-28",
  "equity": 100000,
  "positions": {},
  "prices": {"AAPL": 250, "MSFT": 490, "NVDA": 180, "JPM": 310, "KO": 70, "XOM": 118, "PG": 155}
}
```

These are example inputs. Refresh the history through the last complete session before planning, use contemporaneous paper-account data, and start with the next unused counter for the commit.

```sh
python strategy.py --refresh --history-end 2026-12-24
python strategy.py --plan /tmp/snapshot.json --commit FULL_COMMIT_SHA --counter 1 > /tmp/plan.json
python paper.py /tmp/plan.json --session 2026-12-28 --commit FULL_COMMIT_SHA
```

The default paper runner previews the planned market orders. For authorized paper execution set `PREDICTED_API_KEY` outside the repository and repeat the preview command with `--execute`. Each order has a deterministic commit-based client ID. After a timeout, reconcile the venue before retrying and keep the original file and IDs. Use a dedicated long-only stock account, monitor order status and fills at the venue, and generate later plans with refreshed positions. The real order adapter has not been exercised with an authenticated account.

## Contest handoff

- Deadline is 2026-12-30 22:13 UTC, or 2026-12-31 06:13 Beijing time. There is no entry fee.
- Muse needs a claimed predicted.gg paper agent created after the Genesis Lock cutoff, with zero pre-window fills, a logical display name, and a custom avatar. Use the official kit to generate the genuine signed `PREDICTED.json` receipt from the binding order. The offline grader entry point in `main.py` copies that receipt byte-for-byte to the grader output.
- The overlap remaining after 26 December is the 28–30 December NYSE sessions. Earlier days score flat for an agent that has not traded. The original build transcripts and the public repo commit are required by the organizer.
- The contest requires at least 10 stock fills within the window and at least 80% of accepted orders tagged `mf1.<commit8>.<n>`, linked to the submitted commit. The order planner tags all of its planned orders. The strategy can produce fewer than 10 fills over the remaining sessions, so eligibility depends on the actual paper tape.
- Before publishing a receipt, verify it contains only the official public binding fields. Keep access tokens, wallet keys, private signing material and local account snapshots out of Git.

[Competition rules](https://make.fun/bounty/predicted-stocks-week-01) · [Official requirements](https://make.fun/api/competitions/predicted-stocks-week-01/requirements) · [Venue API](https://api.predicted.gg/openapi.json)
