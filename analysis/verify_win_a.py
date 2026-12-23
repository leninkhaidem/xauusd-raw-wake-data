#!/usr/bin/env python3
"""
Standalone reproducible verification of WIN-A
(US-Overlap Macro-Structure Consensus 2.5R).

Builds a strictly causal M15 panel from raw/bars CSV files (no .pkl dependency),
simulates trades with M5 intrabar resolution when available, and prints:

  - all 21 WIN-A trades with signal inputs and audit fields
  - comparison table vs WIN-B / WIN-A+Cal30 / v2.5.0 Baseline / v2.5.0 All-Hours
  - spread/slippage stress tests
  - $10,000 account compounding (0.5% and 1.0% risk/trade)

Usage (from repo root):
  python3 analysis/verify_win_a.py

Exports:
  analysis/win_a_trades.csv
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Paths — always relative to repo root (parent of analysis/)
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
BARS = REPO_ROOT / "raw" / "bars"
WAKES = REPO_ROOT / "raw" / "wakes"
CALENDAR = REPO_ROOT / "raw" / "calendar" / "usd_historical_2026-11-01.csv"
OUT_CSV = Path(__file__).resolve().parent / "win_a_trades.csv"

SPREAD_USD = 0.168  # $0.168/oz round-trip (MT5 point=0.001 → 168 points)


# ---------------------------------------------------------------------------
# Bar / indicator helpers (strictly causal)
# ---------------------------------------------------------------------------
def load_bars(sym: str, tf: str) -> pd.DataFrame:
    path = BARS / f"{sym}_{tf}.csv"
    if not path.exists():
        raise FileNotFoundError(f"Missing bar file: {path}")
    df = pd.read_csv(path)
    df["open_dt"] = pd.to_datetime(df["open_ts_ns"], unit="ns", utc=True)
    df["close_dt"] = pd.to_datetime(df["close_ts_ns"], unit="ns", utc=True)
    df = df.sort_values("close_ts_ns").drop_duplicates("close_ts_ns").reset_index(drop=True)
    return df


def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_c = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_c).abs(),
            (df["low"] - prev_c).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def build_panel() -> pd.DataFrame:
    """Causal M15 panel: every feature uses only closed bars at/before close_ts_ns."""
    xau = load_bars("XAUUSD", "M15")
    xau_h1 = load_bars("XAUUSD", "H1")

    # --- H1 structure bias (closed H1 bars only) ---
    xau_h1["h1_atr14"] = calc_atr(xau_h1, 14)
    xau_h1["h1_ema8"] = xau_h1["close"].ewm(span=8, adjust=False).mean()
    xau_h1["h1_ema21"] = xau_h1["close"].ewm(span=21, adjust=False).mean()
    xau_h1["h1_hh"] = xau_h1["high"].rolling(3).max() > xau_h1["high"].shift(3).rolling(3).max()
    xau_h1["h1_hl"] = xau_h1["low"].rolling(3).min() > xau_h1["low"].shift(3).rolling(3).min()
    xau_h1["h1_lh"] = xau_h1["high"].rolling(3).max() < xau_h1["high"].shift(3).rolling(3).max()
    xau_h1["h1_ll"] = xau_h1["low"].rolling(3).min() < xau_h1["low"].shift(3).rolling(3).min()
    # Bias: HH+HL or two consecutive higher closes → +1; LH+LL or two lower closes → -1
    xau_h1["h1_bias_v25"] = np.where(
        (xau_h1["h1_hh"] & xau_h1["h1_hl"])
        | ((xau_h1["close"] > xau_h1["close"].shift(1)) & (xau_h1["close"].shift(1) > xau_h1["close"].shift(2))),
        1,
        np.where(
            (xau_h1["h1_lh"] & xau_h1["h1_ll"])
            | ((xau_h1["close"] < xau_h1["close"].shift(1)) & (xau_h1["close"].shift(1) < xau_h1["close"].shift(2))),
            -1,
            0,
        ),
    )
    xau_h1["h1_trend_ema"] = np.where(xau_h1["h1_ema8"] > xau_h1["h1_ema21"], 1, -1)

    h1_cols = ["close_ts_ns", "h1_bias_v25", "h1_trend_ema", "h1_atr14"]
    panel = pd.merge_asof(xau, xau_h1[h1_cols], on="close_ts_ns", direction="backward")

    # --- M15 indicators (closed M15 only) ---
    panel["atr14"] = calc_atr(panel, 14)
    panel["bar_rng"] = panel["high"] - panel["low"]
    panel["bar_ratio"] = panel["bar_rng"] / panel["atr14"]
    panel["close_pos"] = np.where(
        panel["bar_rng"] > 0,
        (panel["close"] - panel["low"]) / panel["bar_rng"],
        0.5,
    )
    panel["clean_up"] = panel["close"] > panel["high"].shift(1)
    panel["clean_down"] = panel["close"] < panel["low"].shift(1)

    panel["date"] = panel["open_dt"].dt.strftime("%Y-%m-%d")
    panel["close_hour"] = panel["close_dt"].dt.hour
    panel["close_min"] = panel["close_dt"].dt.minute
    panel["dow"] = panel["open_dt"].dt.day_of_week
    panel["week"] = panel["open_dt"].dt.isocalendar().week.astype(int)

    # --- Cross-asset 3-bar returns (causal merge_asof) ---
    for sym in ["DXY", "USDJPY", "XAGUSD", "US500"]:
        ref = load_bars(sym, "M15")
        ref_atr = calc_atr(ref, 14)
        ref[f"{sym}_ret3"] = ref["close"].pct_change(3) * 100
        ref[f"{sym}_ret3_atr"] = (ref["close"] - ref["close"].shift(3)) / ref_atr
        # US500 session ATR move used only for liquidation halt documentation
        ref[f"{sym}_session_atr"] = (ref["close"] - ref.groupby(ref["open_dt"].dt.strftime("%Y-%m-%d"))["close"].transform("first")) / ref_atr
        cols = ["close_ts_ns", f"{sym}_ret3"]
        if sym == "US500":
            cols.append(f"{sym}_session_atr")
        panel = pd.merge_asof(panel, ref[cols], on="close_ts_ns", direction="backward")

    # Macro vote (exact v2.5.0 / WIN-A formula)
    bull_v = (
        (panel["DXY_ret3"] < -0.05).astype(int)
        + (panel["USDJPY_ret3"] < -0.05).astype(int)
        + (panel["XAGUSD_ret3"] > 0.10).astype(int)
    )
    bear_v = (
        (panel["DXY_ret3"] > 0.05).astype(int)
        + (panel["USDJPY_ret3"] > 0.05).astype(int)
        + (panel["XAGUSD_ret3"] < -0.10).astype(int)
    )
    panel["macro_net"] = bull_v - bear_v
    panel["dxy_3b"] = panel["DXY_ret3"]
    panel["jpy_3b"] = panel["USDJPY_ret3"]
    panel["xag_3b"] = panel["XAGUSD_ret3"]

    # Splits: Train W42–43 (≤ Oct 23), Val W44 (≤ Oct 30), Holdout W45 (Nov 2–6)
    panel["split"] = np.where(
        panel["date"] <= "2026-10-23",
        "TRAIN",
        np.where(panel["date"] <= "2026-10-30", "VAL", "TEST"),
    )
    return panel


def load_m5() -> pd.DataFrame:
    df = load_bars("XAUUSD", "M5")
    return df.sort_values("open_ts_ns").reset_index(drop=True)


def load_calendar_times() -> list[pd.Timestamp]:
    if not CALENDAR.exists():
        return []
    cal = pd.read_csv(CALENDAR)
    return list(pd.to_datetime(cal["scheduled_at_ns"], unit="ns", utc=True))


def load_wake_orderflow() -> dict:
    """Optional GC orderflow labels for TEST-week wake timestamps (live non-opposition)."""
    man_path = WAKES / "manifest.json"
    if not man_path.exists():
        return {}
    with open(man_path) as f:
        manifest = json.load(f)
    wake_of = {}
    for wm in manifest["wakes"]:
        with open(REPO_ROOT / wm["file"]) as f:
            w = json.load(f)
        of = w["orderflow_summary"]
        q = w["broker_quote"]
        mid = (q["bid"] + q["ask"]) / 2
        cvd = of["session_cvd"]["cvd_contracts"] if of.get("session_cvd") else 0
        d5 = of["rolling"]["5m"]["delta_contracts"] if of.get("rolling", {}).get("5m") else 0
        d15 = of["rolling"]["15m"]["delta_contracts"] if of.get("rolling", {}).get("15m") else 0
        px15 = of["rolling"]["15m"]["price_change_usd"] if of.get("rolling", {}).get("15m") else 0
        vwap = of["vwap"]["projected_cfd_vwap"] if of.get("vwap") else None
        poc = of["volume_profile"]["projected_cfd_poc"] if of.get("volume_profile") else None
        bull = (
            int(cvd > 0)
            + int(d5 > 0)
            + int(d15 > 0)
            + int(vwap is not None and mid > vwap)
            + int(poc is not None and mid > poc)
        )
        bear = (
            int(cvd < 0)
            + int(d5 < 0)
            + int(d15 < 0)
            + int(vwap is not None and mid < vwap)
            + int(poc is not None and mid < poc)
        )
        abs_cond = (abs(d15) >= 100) and ((d15 > 0 and px15 <= 0) or (d15 < 0 and px15 >= 0))
        abs_dir = ("BUY" if d15 > 0 else "SELL") if abs_cond else "NONE"
        opp_abs = abs_cond and ((cvd > 0 and abs_dir == "SELL") or (cvd < 0 and abs_dir == "BUY"))
        if abs_cond:
            conv = "NEUTRAL"
        elif bull >= 4:
            conv = "STRONG_BULL"
        elif bear >= 4:
            conv = "STRONG_BEAR"
        elif bull == 3 and bear <= 1:
            conv = "LEAN_BULL"
        elif bear == 3 and bull <= 1:
            conv = "LEAN_BEAR"
        else:
            conv = "NEUTRAL"
        ts_key = f"{wm['session_date']} {wm['time_utc']}"
        wake_of[ts_key] = {"conv": conv, "opp_abs": opp_abs}
    return wake_of


# ---------------------------------------------------------------------------
# Signal construction
# ---------------------------------------------------------------------------
def build_signals(panel: pd.DataFrame) -> dict[str, np.ndarray]:
    ch = panel["close_hour"].values
    cm = panel["close_min"].values
    h1 = panel["h1_bias_v25"].values
    mn = panel["macro_net"].values
    br = panel["bar_ratio"].values
    cp = panel["close_pos"].values
    cu = panel["clean_up"].values
    cd = panel["clean_down"].values

    # US windows on SIGNAL bar close time
    us_win = (ch == 13) | ((ch == 14) & (cm <= 15))  # v2.5.0: 13:00–14:15
    us_ext = (ch == 12) | (ch == 13) | ((ch == 14) & (cm <= 30))  # WIN-A: 12:00–14:30

    st_sb = (h1 == 1) & (br >= 0.8) & (br <= 2.2) & (cp >= 0.66) & cu
    st_sr = (h1 == -1) & (br >= 0.8) & (br <= 2.2) & (cp <= 0.34) & cd

    # Full v2.5.0 / WIN-A entry gate (structure + macro consensus, ≥1 STRONG)
    sig_v25 = np.where(
        (br <= 3.0) & (h1 == 1) & (mn >= 1) & (st_sb | (mn >= 2)),
        1,
        np.where(
            (br <= 3.0) & (h1 == -1) & (mn <= -1) & (st_sr | (mn <= -2)),
            -1,
            0,
        ),
    )

    m15_breakout = np.where(st_sb, "UP", np.where(st_sr, "DOWN", "NONE"))

    return {
        "sig_v25": sig_v25,
        "us_win": us_win,
        "us_ext": us_ext,
        "st_sb": st_sb,
        "st_sr": st_sr,
        "m15_breakout": m15_breakout,
        "sig_wina": np.where(us_ext, sig_v25, 0),
        "sig_v25_us": np.where(us_win, sig_v25, 0),
        "sig_v25_all": sig_v25,  # all hours
    }


# ---------------------------------------------------------------------------
# Backtest engine (zero lookahead, SL-first when both hit same bar)
# ---------------------------------------------------------------------------
def backtest(
    df: pd.DataFrame,
    sig_arr: np.ndarray,
    *,
    sl_atr: float = 1.5,
    tp_rr: float = 2.5,
    max_hold_bars: int = 16,
    spread: float = SPREAD_USD,
    extra_cost: float = 0.0,
    be_r: float | None = None,
    flatten_hour: int | None = 17,
    max_daily_losses: int = 2,
    use_m5: bool = True,
    m5_df: pd.DataFrame | None = None,
    cal_times: list | None = None,
    cal_standdown_min: int = 0,
    wake_of: dict | None = None,
    signal_meta: dict | None = None,
) -> pd.DataFrame:
    trades = []
    n = len(df)
    cost = spread + extra_cost
    opens = df["open"].values
    highs = df["high"].values
    lows = df["low"].values
    closes = df["close"].values
    atrs = df["atr14"].values
    dates = df["date"].values
    splits = df["split"].values
    chours = df["close_hour"].values
    weeks = df["week"].values
    open_ts = df["open_ts_ns"].values
    close_ts = df["close_ts_ns"].values
    open_dts = df["open_dt"].tolist()
    close_dts = df["close_dt"].tolist()

    if use_m5 and m5_df is not None and len(m5_df):
        m5_ots = m5_df["open_ts_ns"].values
        m5_cts = m5_df["close_ts_ns"].values
        m5_h = m5_df["high"].values
        m5_l = m5_df["low"].values
        m5_available = True
        m5_start = m5_ots[0]
    else:
        m5_available = False
        m5_start = None

    # Signal-bar metadata arrays (optional, for audit log)
    if signal_meta is not None:
        h1_arr = signal_meta["h1"]
        mn_arr = signal_meta["mn"]
        dxy_arr = signal_meta["dxy"]
        jpy_arr = signal_meta["jpy"]
        xag_arr = signal_meta["xag"]
        brk_arr = signal_meta["brk"]
        br_arr = signal_meta["br"]
        cp_arr = signal_meta["cp"]
    else:
        h1_arr = mn_arr = dxy_arr = jpy_arr = xag_arr = brk_arr = br_arr = cp_arr = None

    daily_losses: dict = {}
    i = 50  # ATR / indicator warmup
    while i < n - 2:
        side = int(sig_arr[i])
        if side == 0:
            i += 1
            continue
        d = dates[i]
        if daily_losses.get(d, 0) >= max_daily_losses:
            i += 1
            continue
        if cal_standdown_min > 0 and cal_times:
            t_sig = close_dts[i]
            if any(0 <= (ct - t_sig).total_seconds() / 60.0 <= cal_standdown_min for ct in cal_times):
                i += 1
                continue
        atr = atrs[i]
        if not np.isfinite(atr) or atr <= 0:
            i += 1
            continue

        stop_dist = sl_atr * atr
        tp_dist = tp_rr * stop_dist
        # Entry at NEXT bar open (signal bar already closed — zero lookahead)
        if side == 1:
            entry = opens[i + 1] + cost  # BUY at ASK = bid_open + spread
            sl = entry - stop_dist
            tp = entry + tp_dist
        else:
            entry = opens[i + 1]  # SELL at BID
            sl = entry + stop_dist
            tp = entry - tp_dist

        exit_px = None
        reason = "TIME"
        exit_j = min(i + max_hold_bars, n - 1)
        cur_sl = sl
        used_m5 = False
        resolution = "M15"

        for j in range(i + 1, min(i + 1 + max_hold_bars, n)):
            if m5_available and open_ts[j] >= m5_start:
                idx0 = int(np.searchsorted(m5_ots, open_ts[j], side="left"))
                idx1 = int(np.searchsorted(m5_cts, close_ts[j], side="right"))
                for k in range(idx0, idx1):
                    used_m5 = True
                    resolution = "M5"
                    if side == 1:
                        hit_sl = m5_l[k] <= cur_sl
                        hit_tp = m5_h[k] >= tp
                        if hit_sl and hit_tp:
                            exit_px, reason, exit_j = cur_sl, "SL", j
                            break
                        elif hit_sl:
                            exit_px, reason, exit_j = cur_sl, ("BE" if cur_sl >= entry else "SL"), j
                            break
                        elif hit_tp:
                            exit_px, reason, exit_j = tp, "TP", j
                            break
                        if be_r is not None and (m5_h[k] - entry) >= be_r * stop_dist and cur_sl < entry:
                            cur_sl = entry
                    else:
                        hit_sl = (m5_h[k] + cost) >= cur_sl
                        hit_tp = (m5_l[k] + cost) <= tp
                        if hit_sl and hit_tp:
                            exit_px, reason, exit_j = cur_sl, "SL", j
                            break
                        elif hit_sl:
                            exit_px, reason, exit_j = cur_sl, ("BE" if cur_sl <= entry else "SL"), j
                            break
                        elif hit_tp:
                            exit_px, reason, exit_j = tp, "TP", j
                            break
                        if be_r is not None and (entry - (m5_l[k] + cost)) >= be_r * stop_dist and cur_sl > entry:
                            cur_sl = entry
                if exit_px is not None:
                    break
            else:
                resolution = "M15"
                if side == 1:
                    hit_sl = lows[j] <= cur_sl
                    hit_tp = highs[j] >= tp
                    if hit_sl and hit_tp:
                        exit_px, reason, exit_j = cur_sl, "SL", j
                        break
                    elif hit_sl:
                        exit_px, reason, exit_j = cur_sl, ("BE" if cur_sl >= entry else "SL"), j
                        break
                    elif hit_tp:
                        exit_px, reason, exit_j = tp, "TP", j
                        break
                    if be_r is not None and (highs[j] - entry) >= be_r * stop_dist and cur_sl < entry:
                        cur_sl = entry
                else:
                    hit_sl = (highs[j] + cost) >= cur_sl
                    hit_tp = (lows[j] + cost) <= tp
                    if hit_sl and hit_tp:
                        exit_px, reason, exit_j = cur_sl, "SL", j
                        break
                    elif hit_sl:
                        exit_px, reason, exit_j = cur_sl, ("BE" if cur_sl <= entry else "SL"), j
                        break
                    elif hit_tp:
                        exit_px, reason, exit_j = tp, "TP", j
                        break
                    if be_r is not None and (entry - (lows[j] + cost)) >= be_r * stop_dist and cur_sl > entry:
                        cur_sl = entry

            if flatten_hour is not None and chours[j] >= flatten_hour:
                exit_px = closes[j] if side == 1 else (closes[j] + cost)
                reason, exit_j = "FLAT", j
                break

        if exit_px is None:
            exit_px = closes[exit_j] if side == 1 else (closes[exit_j] + cost)

        r_mult = ((exit_px - entry) if side == 1 else (entry - exit_px)) / stop_dist
        if r_mult < 0:
            daily_losses[d] = daily_losses.get(d, 0) + 1

        entry_utc = str(open_dts[i + 1])[:16]
        exit_utc = str(close_dts[exit_j])[:16]
        ts_key = f"{d} {str(open_dts[i + 1])[11:16]}"
        of_info = (wake_of or {}).get(ts_key)

        # SL / TP prices for audit
        if side == 1:
            sl_px, tp_px = entry - stop_dist, entry + tp_rr * stop_dist
        else:
            sl_px, tp_px = entry + stop_dist, entry - tp_rr * stop_dist

        row = {
            "trade_n": len(trades) + 1,
            "date": d,
            "split": splits[i],
            "week": int(weeks[i]),
            "signal_close_utc": str(close_dts[i])[:16],
            "entry_utc": entry_utc,
            "exit_utc": exit_utc,
            "side": "BUY" if side == 1 else "SELL",
            "entry": round(float(entry), 3),
            "sl": round(float(sl_px), 3),
            "tp": round(float(tp_px), 3),
            "stop_dist": round(float(stop_dist), 2),
            "exit": round(float(exit_px), 3),
            "reason": reason,
            "spread_applied": round(float(cost), 3),
            "resolution": resolution if used_m5 or (m5_available and open_ts[i + 1] >= m5_start) else "M15",
            "r": round(float(r_mult), 4),
            "bars": int(exit_j - i),
            "of_conv": of_info["conv"] if of_info else "",
            "of_opp_abs": of_info["opp_abs"] if of_info else "",
        }
        if h1_arr is not None:
            row.update(
                {
                    "h1_bias": int(h1_arr[i]),
                    "macro_net": int(mn_arr[i]),
                    "dxy_3b": round(float(dxy_arr[i]), 4) if np.isfinite(dxy_arr[i]) else None,
                    "jpy_3b": round(float(jpy_arr[i]), 4) if np.isfinite(jpy_arr[i]) else None,
                    "xag_3b": round(float(xag_arr[i]), 4) if np.isfinite(xag_arr[i]) else None,
                    "m15_breakout": str(brk_arr[i]),
                    "bar_ratio": round(float(br_arr[i]), 3) if np.isfinite(br_arr[i]) else None,
                    "close_pos": round(float(cp_arr[i]), 3) if np.isfinite(cp_arr[i]) else None,
                }
            )
        # Mark resolution more carefully: TRAIN weeks often lack overlapping M5
        if m5_available:
            # If any holding bar overlapped M5 range, flag M5; else M15
            hold_start = open_ts[i + 1]
            hold_end = close_ts[exit_j]
            if hold_end < m5_start or hold_start > m5_cts[-1]:
                row["resolution"] = "M15"
            else:
                row["resolution"] = "M5"
        else:
            row["resolution"] = "M15"

        trades.append(row)
        i = exit_j + 1
    return pd.DataFrame(trades)


def full_metrics(tdf: pd.DataFrame, panel: pd.DataFrame) -> dict:
    rs = tdf["r"].values
    n = len(rs)
    if n == 0:
        return {
            "N": 0,
            "WR": 0.0,
            "AvgWin": 0.0,
            "AvgLoss": 0.0,
            "TotR": 0.0,
            "AvgR": 0.0,
            "PF": 0.0,
            "MaxDD_R": 0.0,
            "Sharpe": 0.0,
            "Sortino": 0.0,
            "MaxConsLoss": 0,
            "Splits": {},
            "Weeks": {},
        }
    wins = rs[rs > 0]
    losses = rs[rs < 0]
    wr = float((rs > 0).mean() * 100)
    avg_w = float(wins.mean()) if len(wins) else 0.0
    avg_l = float(losses.mean()) if len(losses) else 0.0
    tot_r = float(rs.sum())
    avg_r = float(rs.mean())
    pf = float(wins.sum() / (-losses.sum())) if len(losses) else 99.9
    eq = np.cumsum(rs)
    dd = float(min(0.0, (eq - np.maximum.accumulate(np.maximum(0, eq))).min()))
    all_days = sorted(panel[panel["dow"] < 5]["date"].unique())
    d_r = tdf.groupby("date")["r"].sum().reindex(all_days, fill_value=0.0).values
    sharpe = float(d_r.mean() / d_r.std(ddof=1) * np.sqrt(252)) if d_r.std(ddof=1) > 0 else 0.0
    down = d_r[d_r < 0]
    sortino = float(d_r.mean() / np.sqrt(np.mean(down**2)) * np.sqrt(252)) if len(down) > 0 else 99.9
    max_cl = 0
    cur = 0
    for x in rs:
        if x < 0:
            cur += 1
            max_cl = max(max_cl, cur)
        else:
            cur = 0
    splits_m = {}
    for sp in ["TRAIN", "VAL", "TEST"]:
        s = tdf[tdf["split"] == sp]["r"].values
        sw = s[s > 0].sum()
        sl = -s[s < 0].sum()
        splits_m[sp] = {
            "N": int(len(s)),
            "WR": round(float((s > 0).mean() * 100), 1) if len(s) else 0.0,
            "TotR": round(float(s.sum()), 2) if len(s) else 0.0,
            "PF": round(float(sw / sl), 2) if sl > 0 else (99.9 if len(s) else 0.0),
        }
    weeks_m = {f"W{int(w)}": round(float(v), 2) for w, v in tdf.groupby("week")["r"].sum().items()}
    return {
        "N": n,
        "WR": round(wr, 1),
        "AvgWin": round(avg_w, 2),
        "AvgLoss": round(avg_l, 2),
        "TotR": round(tot_r, 2),
        "AvgR": round(avg_r, 3),
        "PF": round(pf, 2),
        "MaxDD_R": round(dd, 2),
        "Sharpe": round(sharpe, 2),
        "Sortino": round(sortino, 2),
        "MaxConsLoss": max_cl,
        "Splits": splits_m,
        "Weeks": weeks_m,
    }


def print_comparison(name: str, m: dict) -> None:
    sp = m["Splits"]
    print(
        f"{name:40s} N={m['N']:2d} WR={m['WR']:5.1f}% TotR={m['TotR']:+7.2f}R "
        f"AvgR={m['AvgR']:+.3f} PF={m['PF']:5.2f} DD={m['MaxDD_R']:6.2f}R "
        f"| TR={sp.get('TRAIN',{}).get('TotR',0):+6.2f} "
        f"VA={sp.get('VAL',{}).get('TotR',0):+6.2f} "
        f"TE={sp.get('TEST',{}).get('TotR',0):+6.2f}"
    )


def account_sizing(rs: np.ndarray, med_sl: float, risks=(0.005, 0.01)) -> list[dict]:
    rows = []
    for rpct in risks:
        eq = 10000.0
        peak = 10000.0
        max_dd_pct = 0.0
        max_dd_usd = 0.0
        for r in rs:
            risk_usd = eq * rpct
            eq += risk_usd * r
            if eq > peak:
                peak = eq
            dd_usd = eq - peak
            dd_pct = dd_usd / peak * 100
            if dd_pct < max_dd_pct:
                max_dd_pct = dd_pct
                max_dd_usd = dd_usd
        lot_typical = round((10000.0 * rpct) / (med_sl * 100.0), 2)
        rows.append(
            {
                "risk_pct": rpct * 100,
                "risk_usd_init": round(10000 * rpct, 0),
                "typical_lots": lot_typical,
                "end_equity": round(eq, 2),
                "net_pnl_usd": round(eq - 10000, 2),
                "net_ret_pct": round((eq / 10000 - 1) * 100, 2),
                "max_dd_pct": round(max_dd_pct, 2),
                "max_dd_usd": round(max_dd_usd, 2),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Expected reference numbers (from verified study report_data.json)
# ---------------------------------------------------------------------------
EXPECTED = {
    "WIN_A": {"N": 21, "TotR": 18.21, "TRAIN": 7.28, "VAL": 4.54, "TEST": 6.38},
    "WIN_A_CAL30": {"N": 20, "TotR": 15.71, "TRAIN": 7.28, "VAL": 4.54, "TEST": 3.88},
    "WIN_B_BE1R": {"N": 22, "TotR": 17.05, "TRAIN": 7.67, "VAL": 3.0, "TEST": 6.38},
    "V25_BASE": {"N": 21, "TotR": 9.02, "TRAIN": 5.02, "VAL": 3.0, "TEST": 1.0},
}


def check_match(label: str, m: dict, exp: dict) -> bool:
    ok = (
        m["N"] == exp["N"]
        and abs(m["TotR"] - exp["TotR"]) < 0.02
        and abs(m["Splits"]["TRAIN"]["TotR"] - exp["TRAIN"]) < 0.02
        and abs(m["Splits"]["VAL"]["TotR"] - exp["VAL"]) < 0.02
        and abs(m["Splits"]["TEST"]["TotR"] - exp["TEST"]) < 0.02
    )
    status = "MATCH" if ok else "MISMATCH"
    print(
        f"  [{status}] {label}: N={m['N']} TotR={m['TotR']:+.2f} "
        f"(expected N={exp['N']} TotR={exp['TotR']:+.2f})"
    )
    return ok


def main() -> int:
    print("=" * 88)
    print("WIN-A STANDALONE VERIFICATION")
    print(f"Repo root : {REPO_ROOT}")
    print(f"Bars dir  : {BARS}")
    print("=" * 88)

    print("\n[1/5] Building causal M15 panel from raw CSV…")
    panel = build_panel()
    print(f"  Panel shape: {panel.shape} | splits: {panel['split'].value_counts().to_dict()}")

    print("[2/5] Loading M5 bars + calendar + wake orderflow…")
    xau_m5 = load_m5()
    cal_times = load_calendar_times()
    wake_of = load_wake_orderflow()
    print(f"  M5 bars: {len(xau_m5)} | HIGH calendar events: {len(cal_times)} | wake OF keys: {len(wake_of)}")

    sigs = build_signals(panel)
    signal_meta = {
        "h1": panel["h1_bias_v25"].values,
        "mn": panel["macro_net"].values,
        "dxy": panel["dxy_3b"].values,
        "jpy": panel["jpy_3b"].values,
        "xag": panel["xag_3b"].values,
        "brk": sigs["m15_breakout"],
        "br": panel["bar_ratio"].values,
        "cp": panel["close_pos"].values,
    }

    bt_kw = dict(use_m5=True, m5_df=xau_m5, cal_times=cal_times, wake_of=wake_of)

    print("[3/5] Running strategy simulations…")
    strats = {
        "WIN_A": backtest(
            panel,
            sigs["sig_wina"],
            sl_atr=1.5,
            tp_rr=2.5,
            max_hold_bars=16,
            be_r=None,
            flatten_hour=17,
            signal_meta=signal_meta,
            **bt_kw,
        ),
        "WIN_A_CAL30": backtest(
            panel,
            sigs["sig_wina"],
            sl_atr=1.5,
            tp_rr=2.5,
            max_hold_bars=16,
            be_r=None,
            flatten_hour=17,
            cal_standdown_min=30,
            **bt_kw,
        ),
        "WIN_B_BE1R": backtest(
            panel,
            sigs["sig_wina"],
            sl_atr=1.5,
            tp_rr=2.5,
            max_hold_bars=16,
            be_r=1.0,
            flatten_hour=17,
            **bt_kw,
        ),
        "V25_BASE": backtest(
            panel,
            sigs["sig_v25_us"],
            sl_atr=1.5,
            tp_rr=1.0,
            max_hold_bars=12,
            be_r=0.8,
            flatten_hour=16,
            **bt_kw,
        ),
        "V25_ALL_HOURS": backtest(
            panel,
            sigs["sig_v25_all"],
            sl_atr=1.5,
            tp_rr=1.0,
            max_hold_bars=12,
            be_r=0.8,
            flatten_hour=None,
            **bt_kw,
        ),
    }

    # --- Trade audit ---
    wa = strats["WIN_A"]
    print("\n" + "=" * 88)
    print("WIN-A TRADE-BY-TRADE AUDIT (21 trades)")
    print("=" * 88)
    hdr = (
        f"{'#':>2} {'Split':5s} {'Entry UTC':16s} {'Exit UTC':16s} {'Side':4s} "
        f"{'Entry':>9s} {'SL':>9s} {'TP':>9s} {'Stop$':>6s} {'Exit':>9s} "
        f"{'Why':4s} {'Spr':>5s} {'Res':3s} {'R':>7s} "
        f"{'h1':>3s} {'mn':>3s} {'dxy3b':>7s} {'jpy3b':>7s} {'xag3b':>7s} {'brk':5s}"
    )
    print(hdr)
    print("-" * len(hdr))
    for _, t in wa.iterrows():
        print(
            f"{int(t['trade_n']):2d} {t['split']:5s} {t['entry_utc']:16s} {t['exit_utc']:16s} {t['side']:4s} "
            f"{t['entry']:9.3f} {t['sl']:9.3f} {t['tp']:9.3f} {t['stop_dist']:6.2f} {t['exit']:9.3f} "
            f"{t['reason']:4s} {t['spread_applied']:5.3f} {t['resolution']:3s} {t['r']:+7.4f} "
            f"{int(t['h1_bias']):+3d} {int(t['macro_net']):+3d} "
            f"{t['dxy_3b']:7.4f} {t['jpy_3b']:7.4f} {t['xag_3b']:7.4f} {t['m15_breakout']:5s}"
        )

    # Export CSV
    wa.to_csv(OUT_CSV, index=False)
    print(f"\nExported: {OUT_CSV.relative_to(REPO_ROOT)}")

    # --- Comparison ---
    print("\n" + "=" * 88)
    print("SUMMARY COMPARISON (Train W42–43 / Val W44 / Holdout W45)")
    print("=" * 88)
    summary = {}
    labels = {
        "WIN_A": "WIN-A (USext 12:00–14:30, 2.5R, no BE)",
        "WIN_B_BE1R": "WIN-B (same + BE @ +1.0R)",
        "WIN_A_CAL30": "WIN-A + 30m Pre-HIGH Cal Blackout",
        "V25_BASE": "v2.5.0 Baseline (13:00–14:15, 1.0R, BE0.8)",
        "V25_ALL_HOURS": "v2.5.0 All-Hours (1.0R, BE0.8)",
    }
    for k, tdf in strats.items():
        m = full_metrics(tdf, panel)
        summary[k] = m
        print_comparison(labels[k], m)

    print("\n[4/5] Checking against verified study totals…")
    all_ok = True
    for k, exp in EXPECTED.items():
        all_ok &= check_match(k, summary[k], exp)

    # Bootstrap
    rng = np.random.default_rng(42)
    rs_a = wa["r"].values
    boots = [rng.choice(rs_a, size=len(rs_a), replace=True).mean() for _ in range(10000)]
    ci_lo, ci_hi = np.percentile(boots, [2.5, 97.5])
    p_boot = float(np.mean(np.array(boots) <= 0))
    print(
        f"\nWIN-A bootstrap (10k): mean={rs_a.mean():+.3f}R "
        f"95% CI=[{ci_lo:+.3f}, {ci_hi:+.3f}] P(mean<=0)={p_boot:.4f}"
    )

    # --- Spread stress ---
    print("\n" + "=" * 88)
    print("SPREAD / SLIPPAGE STRESS TEST (WIN-A)")
    print("=" * 88)
    for extra in [0.0, 0.20, 0.40, 0.60, 0.85]:
        tot = SPREAD_USD + extra
        t_c = backtest(
            panel,
            sigs["sig_wina"],
            sl_atr=1.5,
            tp_rr=2.5,
            max_hold_bars=16,
            be_r=None,
            flatten_hour=17,
            extra_cost=extra,
            use_m5=True,
            m5_df=xau_m5,
        )
        m = full_metrics(t_c, panel)
        print(
            f"  RT cost ${tot:.3f}/oz | N={m['N']:2d} WR={m['WR']:5.1f}% "
            f"TotR={m['TotR']:+7.2f} AvgR={m['AvgR']:+.3f} PF={m['PF']:5.2f} "
            f"TR={m['Splits']['TRAIN']['TotR']:+6.2f} "
            f"VA={m['Splits']['VAL']['TotR']:+6.2f} "
            f"TE={m['Splits']['TEST']['TotR']:+6.2f}"
        )

    # --- Sizing ---
    print("\n" + "=" * 88)
    print("$10,000 ACCOUNT COMPOUNDING (WIN-A)")
    print("=" * 88)
    med_sl = float(wa["stop_dist"].median())
    avg_sl = float(wa["stop_dist"].mean())
    print(f"  Avg stop distance: ${avg_sl:.2f}/oz | Median: ${med_sl:.2f}/oz")
    print(f"  Contract size 100 → $1 move ≈ $100/lot")
    for row in account_sizing(rs_a, med_sl, risks=(0.005, 0.01, 0.015, 0.02)):
        tag = "conservative" if row["risk_pct"] == 0.5 else ("recommended" if row["risk_pct"] == 1.0 else "")
        print(
            f"  Risk {row['risk_pct']:4.1f}% (${row['risk_usd_init']:.0f}/trade, "
            f"~{row['typical_lots']:.2f} lots) {tag:12s}: "
            f"End=${row['end_equity']:,.2f} ({row['net_ret_pct']:+.2f}%, "
            f"+${row['net_pnl_usd']:,.0f}) | MaxDD={row['max_dd_pct']:.2f}% "
            f"(${row['max_dd_usd']:+,.0f})"
        )

    # Resolution note
    print("\n[5/5] Resolution flags:")
    print(wa.groupby(["split", "resolution"]).size().to_string())

    print("\n" + "=" * 88)
    if all_ok:
        print("VERIFICATION PASSED — all key totals match the verified study.")
        return 0
    print("VERIFICATION FAILED — totals diverge from the verified study.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
