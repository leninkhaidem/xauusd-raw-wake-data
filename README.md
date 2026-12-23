# XAUUSD Raw Wake Data (5 sessions)

Raw platform data package: per-wake context snapshots for 5 XAUUSD intraday sessions,
plus the underlying MT5 bars, news and calendar data, the frozen strategy (`v2.5.0`),
and the researched **WIN-A** successor (`v2.6.0-win-a`).

The `position_state` field inside every wake snapshot is a neutral flat $10,000 account
so that no prior positions or outcomes leak through the wake packets themselves.

## WIN-A (recommended research strategy)

**WIN-A** = US-Overlap Macro-Structure Consensus **2.5R** (entry window 12:00–14:30 UTC,
`1.5 × M15 ATR` stop, no premature BE, flatten 17:00 UTC). Verified on the included
20-day bar history: **21 trades, +18.21R, PF 3.28**.

| Artifact | Path |
|---|---|
| Strategy spec + full 21-trade audit | [`docs/WIN_A_STRATEGY.md`](docs/WIN_A_STRATEGY.md) |
| Agent playbook (Lead Desk PM) | [`strategy/v2.6.0-win-a/PLAYBOOK.md`](strategy/v2.6.0-win-a/PLAYBOOK.md) |
| Specialist + PM prompts | [`strategy/v2.6.0-win-a/prompts/`](strategy/v2.6.0-win-a/prompts/) |
| One-command verification | [`analysis/verify_win_a.py`](analysis/verify_win_a.py) |
| Trade-by-trade CSV (written by script) | `analysis/win_a_trades.csv` |

```bash
# needs: pandas, numpy
python3 analysis/verify_win_a.py
```

Frozen prior playbook (unchanged): `strategy/playbook.md` + `strategy/prompts/` (`v2.5.0`).

## Layout

```
raw/
  wakes/
    manifest.json                      # index: session_date, wake_index, time_utc, file, blinded_token
    2026-11-02/wake_01.json … wake_13.json
    2026-11-03/wake_01.json … wake_13.json
    2026-11-04/wake_01.json … wake_13.json
    2026-11-05/wake_01.json … wake_13.json
    2026-11-06/wake_01.json … wake_13.json
  bars/                                # MT5 bars (CSV)
    XAUUSD_{M5,M15,H1}.csv
    XAGUSD_{M5,M15,H1}.csv
    DXY_{M5,M15,H1}.csv
    USDJPY_{M5,M15,H1}.csv
    US500_{M5,M15,H1}.csv
    USOIL_{M5,M15,H1}.csv
  news/
    macro_news_2026-11-02_2026-11-06.jsonl   # Benzinga headlines
  calendar/
    usd_historical_2026-11-01.csv            # economic calendar snapshot
docs/
  WIN_A_STRATEGY.md                    # WIN-A specification + audit tables
analysis/
  verify_win_a.py                      # standalone reproducible verification (raw/ → trades)
  win_a_trades.csv                     # generated trade-by-trade audit log
strategy/
  playbook.md                          # frozen strategy v2.5.0 (Lead Desk PM playbook)
  prompts/                             # frozen v2.5.0 specialist + PM prompts
  v2.6.0-win-a/
    PLAYBOOK.md                        # WIN-A agent-ready Lead Desk PM playbook
    prompts/                           # WIN-A specialist + PM prompts
```

## Wake snapshots

Each session has 13 wakes at 15-minute intervals, 13:00 → 16:00 UTC (session profile
`us_morning`; new-entry cutoff 14:30 UTC in the reference playbook). Each `wake_XX.json`
is the platform-generated context packet for that wake. Top-level fields:

- `broker_quote` — bid/ask/spread at the wake, with availability timestamps.
- `broker_specs` — instrument contract details (XAUUSD, 3 digits, contract size 100,
  volume step 0.01, min 0.01, max 200, demo/retail hedging).
- `recent_bars_summary` — M15 and H1 bars available up to the wake.
- `structure` — timeframes, current/prior session, nearest swing/structural levels.
- `cross_asset_summary` — session ATR, DXY/JPY/silver context, reference status.
- `reference_bars_summary` — reference-symbol bar summaries (DXY, USDJPY, XAGUSD,
  US500, USOIL) as of the wake.
- `orderflow_summary` — GC (COMEX gold futures) order-flow state: rolling CVD, session
  CVD, volume profile, POC/VWAP levels, book health. (Raw MBP-10 tick files are not
  included; this summary is what the platform computed from them.)
- `macro_news` — headlines visible at the wake.
- `calendar_state` — scheduled macro events, next high-impact distance, blackout state.
- `data_health`, `gc_state`, `reference_quotes`, `input_event_ids`, `session_profile`,
  `symbol`, `schema_version`.
- `decision_at_utc` — the platform's blinded wake token (`DAY_01T13:00:00.000Z` etc.);
  use `manifest.json` for the real date/time of each wake (`time_utc`, `session_date`).
- `position_state` — neutralized flat account ($10,000 balance/equity, no positions).

All timestamps inside packets and CSV/JSONL files are UTC. `*_ts_ns` fields are epoch
nanoseconds.

## Bars

`raw/bars/<SYMBOL>_<TF>.csv` columns:
`symbol, timeframe, open_ts_ns, close_ts_ns, available_at_ns, open, high, low, close,
tick_volume, spread`. Cover 2026-10-12 through 2026-11-06 (all M5/M15/H1 history in the
source store). XAUUSD prices have 3 decimals; `spread` is in points (1 point = 0.001).

## News and calendar

- `raw/news/*.jsonl`: `headline_id, source, published_at_ns, received_at_ns,
  available_at_ns, latency_estimated, title, summary, currencies, impact, tags, url,
  provenance`.
- `raw/calendar/*.csv`: scheduled USD events with `scheduled_at_ns, currency, title,
  impact, consensus_before, actual_first, prior_revision, blackout_from_ns,
  blackout_until_ns`.

## Strategy reference

- **v2.5.0 (frozen):** `strategy/playbook.md` and `strategy/prompts/*.md` — original
  3-agent tier (structure + macro + orderflow → Lead Desk PM), 13:00–14:15 UTC window,
  1.0R TP, +0.8R BE.
- **v2.6.0-win-a (WIN-A):** `strategy/v2.6.0-win-a/` — researched successor. Full math,
  ablation, caveats, and the 21-trade audit live in `docs/WIN_A_STRATEGY.md`. Run
  `python3 analysis/verify_win_a.py` to rebuild every number from `raw/bars` with zero
  lookahead.
