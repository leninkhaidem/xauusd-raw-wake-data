# XAUUSD Raw Wake Data (5 sessions)

Raw platform data package: per-wake context snapshots for 5 XAUUSD intraday sessions,
plus the underlying MT5 bars, news and calendar data, and the existing frozen strategy
(`v2.5.0`) for reference.

**No evaluation results are included** — no trades, no PnL, no decisions, no specialist
reports, no scores. The `position_state` field inside every wake snapshot is a neutral
flat $10,000 account so that no prior positions or outcomes leak through.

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
strategy/
  playbook.md                          # existing frozen strategy v2.5.0 (Lead Desk PM playbook)
  prompts/                             # existing specialist + PM prompts
    lead_desk_pm.md
    structure_analyst.md
    macro_analyst.md
    orderflow_analyst.md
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

`strategy/playbook.md` and `strategy/prompts/*.md` are the existing frozen v2.5.0
strategy (3-agent tier: structure + macro + orderflow analysts, then Lead Desk PM).
They are provided as reference for what is currently in use; review/critique/redesign
as you see fit.
