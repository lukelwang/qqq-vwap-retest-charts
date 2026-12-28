"""Build the static 2026 QQQ retest gallery from the two local RTH archives."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
IBKR = Path("/Users/lukewang/code/qqq-chart-trainer/data/raw/m1")
YAHOO = ROOT / "data" / "qqq_1m_yahoo_recent.parquet"
OUTPUT = ROOT / "public/data"
ET = "America/New_York"
EARLY_CLOSES = pd.DatetimeIndex(["2025-12-24", "2026-11-27", "2026-12-24"], tz=ET)
OHLC = ["open", "high", "low", "close"]
PERIODS = (9, 21, 50)


def regular_hours(frame):
    frame = frame.rename(columns=str.lower)
    if "ts" in frame:
        frame = frame.set_index("ts")
    frame = frame[OHLC + ["volume"]].copy()
    frame.index = frame.index.tz_convert(ET).as_unit("ns")
    frame = frame.between_time("09:30", "16:00", inclusive="left")
    early = frame.index.normalize().isin(EARLY_CLOSES)
    return frame[~early | (frame.index.hour < 13)]


def repair_yahoo_cumulative_volume(session_df):
    """Replace intermittent session totals with plausible increments, preserving auctions."""
    volume = session_df.volume.tolist()
    baseline = [v for v in volume[1:-1] if v <= 1_000_000]
    if not baseline:
        raise ValueError(f"No Yahoo volume baseline at {session_df.index[0]}")
    fallback = median(baseline)
    cum_true = volume[0]
    for i in range(1, len(volume) - 1):
        raw = volume[i]
        # A single large early print can mask the next cumulative reading.
        history = volume[max(1, i - 20):i]
        local_med = median(history) if len(history) >= 5 else fallback
        if raw > max(15 * local_med, 500_000) and (
            raw >= 0.75 * cum_true or raw > 30 * local_med
        ):
            delta = raw - cum_true
            volume[i] = delta if 0 < delta <= max(5 * local_med, 500_000) else round(local_med)
            # Re-anchor to nearby totals, but never carry a doubled print forward.
            if 0.75 * cum_true <= raw <= 1.25 * cum_true:
                cum_true = max(cum_true + volume[i], raw)
                continue
        cum_true += volume[i]
    return session_df.assign(volume=volume)


def validate_minutes(frame):
    if not frame.index.is_monotonic_increasing or not frame.index.is_unique:
        raise ValueError("Expected strictly increasing, unique timestamps")
    prices = frame[OHLC]
    valid = (
        np.isfinite(prices).all(axis=1)
        & (prices > 0).all(axis=1)
        & (frame.low <= np.minimum(frame.open, frame.close))
        & (frame.high >= np.maximum(frame.open, frame.close))
        & np.isfinite(frame.volume)
        & (frame.volume >= 0)
    )
    if not valid.all():
        raise ValueError(f"Invalid OHLCV at {frame.index[~valid][0]}")
    for date, session in frame.groupby(frame.index.normalize()):
        count = 210 if date in EARLY_CLOSES else 390
        expected = pd.date_range(date + pd.Timedelta("9h30min"), periods=count, freq="min")
        if not session.index.equals(expected):
            raise ValueError(f"Incomplete or misaligned RTH session on {date.date()}")
        local = session.volume.rolling(21, center=True, min_periods=1).median()
        spikes = (session.volume > (30 * local).clip(lower=500_000)).iloc[1:-2]
        if spikes.any():
            ts = spikes.idxmax()
            raise ValueError(f"Volume spike at {ts}: volume={session.volume.loc[ts]}")


def combine_sources(ibkr, yahoo):
    ibkr = regular_hours(ibkr)
    yahoo = regular_hours(yahoo)
    overlap = yahoo.index.normalize().isin(ibkr.index.normalize().unique())
    yahoo = yahoo[~overlap & (yahoo.index.year == 2026)].copy()
    # Validate before merging so sorting cannot hide an out-of-order archive.
    validate_minutes(ibkr)
    raw = yahoo.volume.copy()
    if not np.isfinite(raw).all() or (raw < 0).any():
        raise ValueError("Invalid raw Yahoo volume")
    for _, session in yahoo.groupby(yahoo.index.normalize()):
        repaired = repair_yahoo_cumulative_volume(session)
        yahoo.loc[session.index, "volume"] = repaired.volume
    validate_minutes(yahoo)
    combined = pd.concat([ibkr.assign(source="IBKR"), yahoo.assign(source="Yahoo")]).sort_index()
    combined.attrs["yahoo_volume_bars_repaired"] = int((yahoo.volume != raw).sum())
    return combined


def load_minutes(ibkr_dir=IBKR, yahoo_path=YAHOO):
    months = ["2025-12"] + [f"2026-{month:02d}" for month in range(1, 12)]
    ibkr = pd.concat(pd.read_parquet(ibkr_dir / f"{month}.parquet") for month in months)
    return combine_sources(ibkr, pd.read_parquet(yahoo_path))


def resample_m5(minutes):
    # 09:30 ET is a five-minute boundary. Group only occupied RTH buckets.
    return minutes.groupby(minutes.index.floor("5min")).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )


def developing_vwap(bars):
    session = bars.index.normalize()
    typical = (bars.high + bars.low + bars.close) / 3.0
    value = (typical * bars.volume).groupby(session).cumsum()
    volume = bars.volume.groupby(session).cumsum()
    # Until the first trade, carry the opening bar's typical price.
    return (value / volume.where(volume > 0)).fillna(typical.groupby(session).transform("first"))


def ema(closes, period):
    values = closes.to_numpy(dtype=float)
    result = np.full(len(values), np.nan)
    if len(values) >= period:
        result[period - 1] = values[:period].mean()
        k = 2 / (period + 1)
        for i in range(period, len(values)):
            result[i] = values[i] * k + result[i - 1] * (1 - k)
    return result


def with_indicators(bars):
    bars = bars.copy()
    bars["vwap"] = developing_vwap(bars)
    for period in PERIODS:
        values = ema(bars.close, period)
        if not np.isfinite(values[bars.index.year == 2026]).all():
            raise ValueError(f"Insufficient warm-up for 2026 EMA{period}")
        bars[f"ema{period}"] = values
    return bars


def find_retest(minutes):
    side = None
    for bar in minutes.between_time("09:31", "10:30").itertuples():
        if side is None:
            if bar.low > bar.vwap:
                side = "up"
            elif bar.high < bar.vwap:
                side = "down"
            else:
                continue
            established = bar.Index
        elif (side == "up" and bar.low <= bar.vwap) or (side == "down" and bar.high >= bar.vwap):
            return {
                "side": side,
                "established_time_et": established.strftime("%H:%M"),
                "retest_time_et": bar.Index.strftime("%H:%M"),
                "retest_ts": int(bar.Index.timestamp()),
                "retest_m5_ts": int(bar.Index.floor("5min").timestamp()),
                "retest_vwap": round(bar.vwap, 4),
                "retest_price": round(bar.close, 4),
            }
    return None


def summarize(minutes, previous_close, retest):
    opening = float(minutes.open.iloc[0])
    close = float(minutes.close.iloc[-1])
    vwap = float(minutes.vwap.iloc[-1])
    return {
        "date": minutes.index[0].date().isoformat(),
        "source": minutes.source.iloc[0],
        "is_half_day": len(minutes) < 300,
        **retest,
        "open": round(opening, 4),
        "close": round(close, 4),
        "high": round(float(minutes.high.max()), 4),
        "low": round(float(minutes.low.min()), 4),
        "vwap_close": round(vwap, 4),
        "close_vs_vwap_pct": round((close - vwap) / vwap * 100, 2),
        "day_return_pct": round((close - opening) / opening * 100, 2),
        "prev_close_return_pct": round((close - previous_close) / previous_close * 100, 2),
    }


def records(bars):
    return [
        {
            "t": int(bar.Index.timestamp()),
            "o": round(bar.open, 4),
            "h": round(bar.high, 4),
            "l": round(bar.low, 4),
            "c": round(bar.close, 4),
            "v": int(bar.volume),
            "vwap": round(bar.vwap, 4),
            "ema9": round(bar.ema9, 4),
            "ema21": round(bar.ema21, 4),
            "ema50": round(bar.ema50, 4),
        }
        for bar in bars.itertuples()
    ]


def write_json(path, data):
    path.write_text(json.dumps(data, allow_nan=False, separators=(",", ":")), encoding="utf-8")


def build_dataset(minutes, output):
    m1 = with_indicators(minutes)
    m5 = with_indicators(resample_m5(minutes))
    sessions = m1.groupby(m1.index.normalize())
    previous = sessions.close.last().shift()
    day_dir = output / "days"
    day_dir.mkdir(parents=True, exist_ok=True)
    sources = {}
    days = []
    for date, session in sessions:
        if date.year != 2026:
            continue
        key = date.date().isoformat()
        source = session.source.iloc[0]
        stats = sources.setdefault(source, {"sessions": 0, "qualifying": 0, "first": key})
        stats["sessions"] += 1
        stats["last"] = key
        retest = find_retest(session)
        if retest is None:
            continue
        stats["qualifying"] += 1
        summary = summarize(session, float(previous.loc[date]), retest)
        days.append(summary)
        write_json(day_dir / f"{key}.json", {
            "summary": summary,
            "first_hour_end_ts": int((date + pd.Timedelta("10h30min")).timestamp()),
            "m1": records(session),
            "m5": records(m5.loc[key]),
        })

    total = sum(s["sessions"] for s in sources.values())
    up = sum(day["side"] == "up" for day in days)
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "symbol": "QQQ",
        "year": 2026,
        "window_et": "09:30-10:30",
        "yahoo_volume_bars_repaired": minutes.attrs.get("yahoo_volume_bars_repaired", 0),
        "counts": {
            "total_2026_sessions": total,
            "qualifying_days": len(days),
            "ride_up_count": up,
            "ride_down_count": len(days) - up,
            "non_qualifying_days": total - len(days),
        },
        "date_coverage": {
            "first_session": min(s["first"] for s in sources.values()),
            "last_session": max(s["last"] for s in sources.values()),
            "first_qualifying": days[0]["date"] if days else None,
            "last_qualifying": days[-1]["date"] if days else None,
        },
        "source_breakdown": sources,
        "days": days,
    }
    write_json(output / "manifest.json", manifest)
    current = {day["date"] for day in days}
    for path in day_dir.glob("2026-??-??.json"):
        if path.stem not in current:
            path.unlink()
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yahoo-path", type=Path, default=YAHOO)
    parser.add_argument("--ibkr-dir", type=Path, default=IBKR)
    args = parser.parse_args()
    result = build_dataset(load_minutes(args.ibkr_dir, args.yahoo_path), OUTPUT)
    print(json.dumps({k: v for k, v in result.items() if k != "days"}, indent=2))
