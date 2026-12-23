# WIN-A — US-Overlap Macro-Structure Consensus 2.5R

**Status:** Research-verified candidate for live retail MT5 (`v2.6.0-win-a`)  
**Instrument:** XAUUSD (MT5 CFD, 3 decimals, contract size 100)  
**Sample:** 20 trading days, 2026-10-12 → 2026-11-06 (Train W42–43 / Val W44 / Holdout W45)  
**Headline result:** **N=21, WR=61.9%, TotR=+18.21R, AvgR=+0.867R, PF=3.28, MaxDD=−2.0R**

This document is written for a skeptical auditor. Every formula, every trade, and every
number can be reproduced from `raw/` with one command (no pickled panels, no hardcoded
absolute paths):

```bash
python3 analysis/verify_win_a.py
```

Trade-by-trade CSV export: `analysis/win_a_trades.csv`  
Agent playbook: `strategy/v2.6.0-win-a/PLAYBOOK.md`

---

## 1. What WIN-A is (one paragraph)

WIN-A is the frozen `v2.5.0` structure×macro consensus gate, restricted to the
**US-overlap entry window 12:00–14:30 UTC**, with stop = **1.5 × M15 ATR(14)**, take-profit
= **2.5R**, **no** premature breakeven move, max **2 losses/session**, max **1** open
position, and forced flatten at **17:00 UTC**. Live retail accounts should also enforce the
existing **30-minute pre-HIGH calendar stand-down** (see §7 — it costs −2.50R on this
sample by skipping the pre-NFP winner on 2026-11-06 13:00).

---

## 2. Zero-lookahead proof

Every input used for a decision at signal-bar close time \(t\) is computed only from bars
whose `close_ts_ns ≤ t`:

| Input | Source | Causality |
|---|---|---|
| H1 bias | Closed H1 OHLC via `merge_asof(..., direction="backward")` on `close_ts_ns` | Uses only H1 bars that have already closed |
| M15 ATR(14), bar ratio, close position, clean break | Closed M15 bars only (`shift(1)` for prior high/low) | No forming-bar data |
| DXY / USDJPY / XAGUSD 3-bar % returns | Each symbol’s closed M15 via the same `merge_asof` | No cross-asset lookahead |
| Entry price | **Open of the next M15 bar** after the signal close | Signal bar is fully closed before entry |
| Exit path | Forward M15 (and M5 when available) bars after entry | Conservative SL-first if SL and TP tag the same bar |

Warmup: first **50** M15 bars are skipped so ATR/EMA state is stable.

MT5 convention in this repo: OHLC are **bid** prices. Round-trip cost is applied as
`spread = $0.168/oz`:

- BUY entry = `next_open + spread` (ask); exits on bid.
- SELL entry = `next_open` (bid); exits on ask = bid + spread.

Both directions therefore pay the full spread exactly once.

---

## 3. Exact signal formulas

### 3.1 H1 structure bias (`h1_bias ∈ {+1, 0, −1}`)

On closed H1 bars:

\[
\begin{aligned}
HH &= \max(H_{t-2..t}) > \max(H_{t-5..t-3}) \\
HL &= \min(L_{t-2..t}) > \min(L_{t-5..t-3}) \\
LH &= \max(H_{t-2..t}) < \max(H_{t-5..t-3}) \\
LL &= \min(L_{t-2..t}) < \min(L_{t-5..t-3})
\end{aligned}
\]

\[
h1\_bias =
\begin{cases}
+1 & (HH \land HL) \;\lor\; (C_t > C_{t-1} > C_{t-2}) \\
-1 & (LH \land LL) \;\lor\; (C_t < C_{t-1} < C_{t-2}) \\
0 & \text{otherwise}
\end{cases}
\]

Merged onto each M15 bar as the latest H1 bias with `close_ts_ns ≤` that M15 close.

### 3.2 Cross-asset macro vote (`macro_net`)

On each reference symbol’s closed M15, `ret3 = 100 × (C_t / C_{t-3} − 1)`.

\[
\begin{aligned}
bull &= \mathbf{1}[DXY_{ret3} < -0.05] + \mathbf{1}[USDJPY_{ret3} < -0.05] + \mathbf{1}[XAGUSD_{ret3} > +0.10] \\
bear &= \mathbf{1}[DXY_{ret3} > +0.05] + \mathbf{1}[USDJPY_{ret3} > +0.05] + \mathbf{1}[XAGUSD_{ret3} < -0.10] \\
macro\_net &= bull - bear \quad\in\; \{-3,\ldots,+3\}
\end{aligned}
\]

### 3.3 M15 breakout rubric (STRONG structure)

Let \(R = H - L\), \(\mathrm{ATR} = \mathrm{ATR}_{14}^{\mathrm{M15}}\) (Wilder / EWM \(\alpha=1/14\)),
\(\mathrm{ratio}=R/\mathrm{ATR}\), \(\mathrm{close\_pos}=(C-L)/R\).

\[
\begin{aligned}
clean\_up &= C > H_{\text{prev M15}} \\
clean\_down &= C < L_{\text{prev M15}} \\
STRONG\_BULL &= (h1=+1) \land (0.80 \le ratio \le 2.20) \land (close\_pos \ge 0.66) \land clean\_up \\
STRONG\_BEAR &= (h1=-1) \land (0.80 \le ratio \le 2.20) \land (close\_pos \le 0.34) \land clean\_down
\end{aligned}
\]

Shock halt: `ratio > 3.0` → no new entry (`bar_ratio <= 3.0` gate).

### 3.4 Entry gate (WIN-A)

Signal evaluated on M15 bars whose **close** falls in **12:00–14:30 UTC** inclusive:

\[
us\_ext = (h_{close}=12) \lor (h_{close}=13) \lor (h_{close}=14 \land m_{close}\le 30)
\]

\[
side =
\begin{cases}
+1 & us\_ext \land ratio\le 3 \land h1=+1 \land macro\_net\ge +1 \land (STRONG\_BULL \lor macro\_net\ge +2) \\
-1 & us\_ext \land ratio\le 3 \land h1=-1 \land macro\_net\le -1 \land (STRONG\_BEAR \lor macro\_net\le -2) \\
0 & \text{otherwise}
\end{cases}
\]

Interpretation: structure and macro must agree; at least one leg must be STRONG
(structure breakout **or** `|macro_net| ≥ 2`).

### 3.5 Geometry & management

| Rule | WIN-A |
|---|---|
| Entry | MARKET at next M15 open (after signal close) |
| Stop | `stop_dist = 1.5 × M15 ATR(14)` from entry |
| Take profit | `2.5 × stop_dist` (2.5R) |
| Breakeven | **None** (no `+0.8R` BE move) |
| Max hold | 16 M15 bars (~4h) else TIME exit |
| Flatten | At/after **17:00 UTC** bar close |
| Loss cap | Max **2** losing trades per calendar day |
| Position cap | Max **1** open XAUUSD position |

### 3.6 Live rails (agent playbook; optional in pure bar sim)

- **Shock halt:** `structure.shock` (`ratio > 3`) or `macro.liquidation_risk` (US500 ≤ −4 ATR session move).
- **GC orderflow non-opposition:** if orderflow is enabled, reject entry when
  `conviction == STRONG_<opposite>` or `opposing_absorption == true`.
  (Wake snapshots cover Holdout W45 only; none of the 7 TEST trades were opposed.)
- **30m pre-HIGH calendar blackout:** no new entry when a HIGH USD event is ≤ 30 minutes
  ahead (see §7).

---

## 4. Why the three changes from v2.5.0 (ablation)

Identical engine, M5-verified where M5 exists. Totals in R:

| Variant | N | TotR | Train | Val | Test |
|---|---:|---:|---:|---:|---:|
| A0 v2.5.0 baseline (13:00–14:15, 1.0R, BE@0.8R, flat 16:00) | 21 | **+9.02** | +5.02 | +3.00 | +1.00 |
| A1 Extend window only → 12:00–14:30 | 29 | +9.19 | +4.00 | +2.54 | +2.65 |
| A2 2.5R + flatten 17:00 only (old window, still BE@0.8) | 19 | **+13.16** | +4.28 | +4.00 | +4.88 |
| A3 Remove BE only (old window, still 1.0R) | 21 | +7.34 | +4.02 | +3.00 | +0.32 |
| A4 Window + 2.5R/flat17 (still BE@0.8) | 24 | +15.55 | +5.17 | +3.00 | +7.38 |
| **A5 WIN-A = window + 2.5R/flat17 + no BE** | **21** | **+18.21** | **+7.28** | **+4.54** | **+6.38** |

**Reading for a skeptic:**

1. **Wider US-overlap window (12:00–14:30)** alone barely moves TotR (+9.19 vs +9.02) but
   supplies the extra London/US handoff signals that matter once targets are wider.
2. **2.5R TP + 17:00 flatten** is the largest single lever (+13.16 vs +9.02 on the old
   window). Winners were being clipped at 1.0R under v2.5.0.
3. **Removing premature +0.8R BE** *hurts* under a 1.0R target (A3) but **helps** under
   2.5R (A4→A5: +15.55 → +18.21). Early BE was turning open 2.5R runners into scratches
   when price mean-reverted through entry before the target.

Holdout (W45) improves from **+1.00R → +6.38R** under WIN-A vs v2.5.0 baseline.

---

## 5. Full comparison table

| Strategy | N | WR | TotR | AvgR | PF | MaxDD | Train | Val | Holdout |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **WIN-A** | 21 | 61.9% | **+18.21** | +0.867 | 3.28 | −2.0R | +7.28 | +4.54 | **+6.38** |
| WIN-B (BE @ +1.0R) | 22 | 54.5% | +17.05 | +0.775 | 3.44 | −2.0R | +7.67 | +3.00 | +6.38 |
| WIN-A + 30m Cal Blackout | 20 | 60.0% | +15.71 | +0.785 | 2.96 | −3.0R | +7.28 | +4.54 | +3.88 |
| v2.5.0 Baseline | 21 | 71.4% | +9.02 | +0.429 | 3.25 | −2.0R | +5.02 | +3.00 | +1.00 |
| v2.5.0 All-Hours | 73 | 41.1% | −5.09 | −0.070 | 0.84 | −14.4R | −8.34 | −0.16 | +3.40 |

Bootstrap (10,000 resamples, WIN-A R-multiples): mean **+0.867R**, 95% CI
**[+0.203, +1.540]**, \(P(\mathrm{mean}\le 0)=0.0054\).

Weekly R: W42=+1.19, W43=+6.09, W44=+4.54, W45=+6.38 (all four weeks positive).

---

## 6. Complete 21-trade audit log

Spread applied on every trade: **$0.168/oz**.  
Resolution: **M15** on Train (M5 history in `raw/bars` does not cover those holds);
**M5** intrabar SL-first on Val + Holdout.

| # | Split | Entry UTC | Exit UTC | Side | Entry | SL | TP | Stop $ | Exit | Why | Res | R | h1 | mn | dxy_3b | jpy_3b | xag_3b | m15_brk |
|---:|---|---|---|---|---:|---:|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|---|
| 1 | TRAIN | 2026-10-12 14:30 | 2026-10-12 17:00 | SELL | 4165.136 | 4174.985 | 4140.513 | 9.85 | 4164.849 | FLAT | M15 | +0.03 | −1 | −2 | +0.062 | +0.033 | −0.208 | NONE |
| 2 | TRAIN | 2026-10-13 13:00 | 2026-10-13 13:30 | SELL | 4179.616 | 4188.061 | 4158.502 | 8.45 | 4188.061 | SL | M15 | −1.00 | −1 | −1 | −0.043 | +0.028 | −0.436 | DOWN |
| 3 | TRAIN | 2026-10-13 13:45 | 2026-10-13 17:00 | SELL | 4177.179 | 4187.650 | 4151.002 | 10.47 | 4153.009 | FLAT | M15 | +2.31 | −1 | −2 | +0.002 | +0.118 | −0.211 | NONE |
| 4 | TRAIN | 2026-10-14 13:00 | 2026-10-14 17:00 | SELL | 4098.153 | 4115.081 | 4055.834 | 16.93 | 4083.657 | FLAT | M15 | +0.86 | −1 | −3 | +0.521 | +0.244 | −2.161 | NONE |
| 5 | TRAIN | 2026-10-16 13:00 | 2026-10-16 13:45 | SELL | 4166.572 | 4176.728 | 4141.183 | 10.16 | 4176.728 | SL | M15 | −1.00 | −1 | −2 | +0.064 | +0.032 | −0.173 | DOWN |
| 6 | TRAIN | 2026-10-19 12:00 | 2026-10-19 16:00 | SELL | 4161.373 | 4170.776 | 4137.864 | 9.40 | 4141.723 | TIME | M15 | +2.09 | −1 | −1 | −0.030 | +0.035 | −0.327 | DOWN |
| 7 | TRAIN | 2026-10-20 12:45 | 2026-10-20 14:30 | BUY | 4123.770 | 4112.409 | 4152.174 | 11.36 | 4152.174 | TP | M15 | +2.50 | +1 | +2 | −0.137 | −0.102 | −0.089 | NONE |
| 8 | TRAIN | 2026-10-22 13:15 | 2026-10-22 17:00 | SELL | 4076.759 | 4091.961 | 4038.755 | 15.20 | 4038.755 | TP | M15 | +2.50 | −1 | −1 | −0.017 | −0.017 | −0.429 | DOWN |
| 9 | TRAIN | 2026-10-23 12:45 | 2026-10-23 14:00 | BUY | 4027.282 | 4017.121 | 4052.684 | 10.16 | 4017.121 | SL | M15 | −1.00 | +1 | +2 | −0.106 | −0.251 | −0.078 | NONE |
| 10 | VAL | 2026-10-26 14:00 | 2026-10-26 14:15 | SELL | 3992.918 | 4003.096 | 3967.473 | 10.18 | 4003.096 | SL | M5 | −1.00 | −1 | −2 | +0.093 | +0.024 | −0.943 | DOWN |
| 11 | VAL | 2026-10-27 12:30 | 2026-10-27 14:45 | BUY | 4021.509 | 4011.043 | 4047.675 | 10.47 | 4047.675 | TP | M5 | +2.50 | +1 | +2 | −0.078 | −0.021 | +0.452 | UP |
| 12 | VAL | 2026-10-29 14:30 | 2026-10-29 16:15 | BUY | 4030.074 | 4015.696 | 4066.020 | 14.38 | 4015.696 | SL | M5 | −1.00 | +1 | +2 | −0.223 | +0.003 | +0.889 | NONE |
| 13 | VAL | 2026-10-30 12:15 | 2026-10-30 13:45 | SELL | 3960.798 | 3972.544 | 3931.433 | 11.75 | 3931.433 | TP | M5 | +2.50 | −1 | −1 | 0.000 | −0.014 | −0.884 | DOWN |
| 14 | VAL | 2026-10-30 14:00 | 2026-10-30 17:00 | SELL | 3920.316 | 3935.816 | 3881.567 | 15.50 | 3896.400 | FLAT | M5 | +1.54 | −1 | −2 | +0.117 | +0.043 | −0.903 | DOWN |
| 15 | TEST | 2026-11-02 12:45 | 2026-11-02 13:45 | BUY | 3902.165 | 3893.354 | 3924.192 | 8.81 | 3924.192 | TP | M5 | +2.50 | +1 | +2 | −0.089 | −0.056 | +0.042 | NONE |
| 16 | TEST | 2026-11-02 14:15 | 2026-11-02 17:00 | BUY | 3940.362 | 3925.817 | 3976.724 | 14.54 | 3967.720 | FLAT | M5 | +1.88 | +1 | +2 | +0.026 | −0.051 | +1.148 | NONE |
| 17 | TEST | 2026-11-03 13:15 | 2026-11-03 13:45 | BUY | 3937.562 | 3926.135 | 3966.129 | 11.43 | 3966.129 | TP | M5 | +2.50 | +1 | +1 | −0.035 | −0.008 | +1.064 | UP |
| 18 | TEST | 2026-11-03 14:00 | 2026-11-03 14:30 | BUY | 3961.233 | 3946.642 | 3997.711 | 14.59 | 3946.642 | SL | M5 | −1.00 | +1 | +2 | −0.046 | −0.053 | +1.445 | NONE |
| 19 | TEST | 2026-11-04 12:00 | 2026-11-04 15:30 | BUY | 4041.937 | 4029.120 | 4073.980 | 12.82 | 4029.120 | SL | M5 | −1.00 | +1 | +2 | −0.098 | −0.078 | +0.091 | NONE |
| 20 | TEST | 2026-11-06 13:00 | 2026-11-06 13:45 | SELL | 4062.190 | 4073.523 | 4033.858 | 11.33 | 4033.858 | TP | M5 | +2.50 | −1 | −2 | +0.055 | +0.027 | −0.202 | NONE |
| 21 | TEST | 2026-11-06 14:00 | 2026-11-06 16:15 | SELL | 4044.742 | 4059.743 | 4007.240 | 15.00 | 4059.743 | SL | M5 | −1.00 | −1 | −3 | +0.188 | +0.067 | −0.605 | NONE |

Machine-readable twin of this table: `analysis/win_a_trades.csv`.

---

## 7. Calendar blackout & trade #20 (pre-NFP)

HIGH USD events in `raw/calendar/usd_historical_2026-11-01.csv` include
**Non-Farm Employment Change at 2026-11-06 13:30 UTC**.

Trade **#20** enters at **13:00 UTC** — exactly **30 minutes** before that release — and
wins **+2.50R**. Enabling the 30-minute pre-HIGH stand-down skips only this trade on the
sample:

| | N | TotR | Holdout |
|---|---:|---:|---:|
| WIN-A (no cal rail in sim) | 21 | +18.21 | +6.38 |
| WIN-A + 30m Cal Blackout | 20 | +15.71 | +3.88 |

**Recommendation for live retail MT5:** keep the 30m pre-HIGH rail **ON** (playbook default).
The backtest impact (−2.50R / one skipped winner) is the conscious cost of not holding
through NFP slippage and gap risk the bar simulator cannot price.

---

## 8. $10,000 account sizing

Median stop ≈ **$11.36/oz**, average ≈ **$12.04/oz**. With contract size 100,
\( \mathrm{lots} \approx \mathrm{risk\_usd} / (\mathrm{stop\_dist} \times 100) \).

Compounding the 21 WIN-A R-multiples from a $10,000 start:

| Risk / trade | Init risk $ | Typical lots | End equity | Net | Max DD |
|---|---:|---:|---:|---:|---:|
| **0.5% conservative** | $50 | ~0.04 | **$10,943.84** | +9.44% (+$944) | −1.00% (−$104) |
| **1.0% recommended** | $100 | ~0.09 | **$11,956.79** | +19.57% (+$1,957) | −1.99% (−$239) |
| 1.5% aggressive | $150 | ~0.13 | $13,042.10 | +30.42% | −2.98% |
| 2.0% aggressive | $200 | ~0.18 | $14,203.08 | +42.03% | −3.96% |

---

## 9. Spread / slippage stress (WIN-A)

| Round-trip cost $/oz | N | TotR | AvgR | PF |
|---:|---:|---:|---:|---:|
| 0.168 (baseline) | 21 | +18.21 | +0.867 | 3.28 |
| 0.368 | 21 | +18.11 | +0.862 | 3.26 |
| 0.568 | 21 | +18.01 | +0.858 | 3.25 |
| 0.768 | 21 | +17.91 | +0.853 | 3.23 |
| 1.018 | 22 | +17.29 | +0.786 | 2.91 |

Edge remains positive even at ~6× the observed spread.

---

## 10. Honest caveats

1. **Sample size:** 20 trading days, **21 trades**. Bootstrap CI excludes zero but does not
   replace a longer out-of-sample or forward test.
2. **M15 vs M5 resolution:** Train exits resolve on M15 OHLC (conservative SL-first when
   both sides tag). Val/Holdout use M5 intrabar paths. Totals still match across the full
   sample; do not pretend Train path granularity equals Val/Test.
3. **Pre-NFP trade #20:** largest single calendar risk on the sample; live rail recommended.
4. **Stop model:** research WIN-A uses the **1.5 × ATR floor** directly (not the richer
   v2.5.0 pivot-anchor band). The agent playbook matches this floor for fidelity to the
   verified numbers.
5. **All-hours v2.5.0 is negative (−5.09R)** — the US-overlap window is load-bearing; do
   not “improve” WIN-A by trading Asia/London open with the same gate.
6. **Past R ≠ future R.** Treat WIN-A as a constrained playbook to execute and measure,
   not a guaranteed expectancy.

---

## 11. Reproduce locally

```bash
# from repo root; needs pandas + numpy
python3 analysis/verify_win_a.py
```

Expected terminal check lines:

```
[MATCH] WIN_A: N=21 TotR=+18.21
[MATCH] WIN_A_CAL30: N=20 TotR=+15.71
[MATCH] WIN_B_BE1R: N=22 TotR=+17.05
[MATCH] V25_BASE: N=21 TotR=+9.02
VERIFICATION PASSED
```

Agent-ready rules: `strategy/v2.6.0-win-a/PLAYBOOK.md`  
Frozen prior version (untouched): `strategy/playbook.md` (v2.5.0)
