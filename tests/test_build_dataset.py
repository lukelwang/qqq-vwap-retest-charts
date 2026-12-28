import json
import math
from collections import Counter
from statistics import median

import numpy as np
import pandas as pd
import pytest

from scripts import build_dataset as dataset


def minutes(date="2026-01-02", count=390, price=100.0):
    index = pd.date_range(f"{date} 09:30", periods=count, freq="min", tz=dataset.ET)
    return pd.DataFrame(
        {"open": price, "high": price + 1, "low": price - 1, "close": price, "volume": 10},
        index=index,
    )


def test_opening_bar_cannot_establish_and_straddling_bars_do_not_count():
    bars = minutes(count=61).assign(vwap=100.0)
    bars.iloc[0] = [103, 104, 102, 103, 10, 100]
    assert dataset.find_retest(bars) is None


@pytest.mark.parametrize("side,clean,touch", [
    ("up", (101, 103), (100, 102)),
    ("down", (97, 99), (98, 100)),
])
def test_earliest_clean_side_and_first_exact_touch_win_even_on_choppy_days(side, clean, touch):
    bars = minutes(count=20).assign(vwap=100.0)
    bars.loc[bars.index[1:3], ["low", "high"]] = touch  # Equality cannot establish.
    bars.loc[bars.index[3:7], ["low", "high"]] = clean
    bars.loc[bars.index[7], ["low", "high"]] = touch
    bars.loc[bars.index[7], "close"] = 100.123456 if side == "up" else 99.123456
    bars.loc[bars.index[8], ["low", "high"]] = (97, 99) if side == "up" else (101, 103)
    assert dataset.find_retest(bars) == {
        "side": side,
        "established_time_et": "09:33",
        "retest_time_et": "09:37",
        "retest_ts": int(bars.index[7].timestamp()),
        "retest_m5_ts": int(bars.index[5].timestamp()),
        "retest_price": 100.1235 if side == "up" else 99.1235,
        "retest_vwap": 100.0,
    }


@pytest.mark.parametrize("minute", [60, 61])
def test_retest_cutoff_includes_1030_only(minute):
    bars = minutes(count=62, price=102.0).assign(vwap=100.0)
    bars.loc[bars.index[minute], dataset.OHLC] = [98, 99, 97, 98]
    result = dataset.find_retest(bars)
    if minute == 60:
        assert result["side"] == "up"
        assert result["established_time_et"] == "09:31"
        assert result["retest_time_et"] == "10:30"
        assert result["retest_ts"] == result["retest_m5_ts"] == 1767367800
    else:
        assert result is None


def test_establishment_at_cutoff_has_no_time_for_a_retest():
    bars = minutes(count=62).assign(vwap=100.0)
    bars.loc[bars.index[60], "vwap"] = 102.0
    assert dataset.find_retest(bars) is None


def test_compare_unrounded_developing_vwap_and_round_only_for_output():
    bars = minutes(count=3).assign(vwap=[100, 98.99999, 99.00002])
    result = dataset.find_retest(bars)
    assert result["side"] == "up"
    assert result["retest_vwap"] == 99


def test_resampling_preserves_ohlcv_and_uses_independent_5m_vwap():
    bars = minutes(count=10)
    bars.iloc[:5] = [
        [99, 101, 98, 100, 1],
        [100, 106, 99, 105, 2],
        [105, 105, 96, 97, 3],
        [97, 101, 97, 99, 4],
        [99, 104, 99, 104, 5],
    ]
    m5 = dataset.resample_m5(bars)
    assert list(m5.index) == [bars.index[0], bars.index[5]]
    assert m5.iloc[0].to_dict() == {"open": 99, "high": 106, "low": 96, "close": 104, "volume": 15}
    assert m5.volume.sum() == bars.volume.sum()
    vwap = dataset.developing_vwap(m5)
    assert vwap.iloc[0] == 102
    assert vwap.iloc[0] != dataset.developing_vwap(bars).iloc[4]
    assert vwap.iloc[1] == pytest.approx((102 * 15 + 100 * 50) / 65)


def test_zero_volume_before_and_after_first_trade_and_daily_reset():
    bars = pd.concat([minutes(count=5), minutes("2026-01-05", count=2, price=200)])
    bars["volume"] = [0, 0, 1, 0, 3, 0, 10]
    bars["high"] = [101, 107, 104, 107, 110, 201, 207]
    assert dataset.developing_vwap(bars).tolist() == [100, 100, 101, 101, 102.5, 200, 202]


@pytest.mark.parametrize("timeframe", ["m1", "m5"])
def test_sma_seed_and_continuous_ema_from_prior_session(timeframe):
    prior = minutes("2025-12-31")
    prior["close"] = 100 + np.sin(np.arange(len(prior)))
    today = minutes(price=125.0)
    bars = pd.concat([prior, today])
    if timeframe == "m5":
        bars = dataset.resample_m5(bars)
    result = dataset.with_indicators(bars)
    for period in (9, 21, 50):
        values = result[f"ema{period}"]
        assert values.iloc[:period - 1].isna().all()
        seed = bars.close.iloc[:period].mean()
        assert values.iloc[period - 1] == pytest.approx(seed)
        # Compare with pandas' recursive EMA starting at the explicit SMA seed.
        seeded = bars.close.iloc[period - 1:].copy()
        seeded.iloc[0] = seed
        expected = seeded.ewm(span=period, adjust=False).mean()
        np.testing.assert_allclose(values.iloc[period - 1:], expected, rtol=1e-12)
        assert np.isfinite(values.loc["2026"]).all()
        assert values.loc["2026"].iloc[0] != 125


def test_missing_prior_bars_cannot_produce_unwarmed_2026_output():
    with pytest.raises(ValueError, match="warm-up"):
        dataset.with_indicators(minutes())


@pytest.mark.parametrize("date,count", [
    ("2026-07-01", 390), ("2026-11-27", 210), ("2026-12-24", 210),
])
def test_rth_boundaries_and_half_day_flag(date, count):
    raw = minutes(date, count=392)
    raw.index -= pd.Timedelta(minutes=1)
    session = dataset.regular_hours(raw.tz_convert("UTC"))
    assert len(session) == count
    assert session.index[0].strftime("%H:%M") == "09:30"
    assert session.index[-1].strftime("%H:%M") == ("12:59" if count == 210 else "15:59")
    assert len(dataset.resample_m5(session)) == count // 5
    summary = dataset.summarize(session.assign(vwap=100, source="IBKR"), 100, {})
    assert summary["is_half_day"] is (count == 210)


def test_ibkr_wins_entire_overlapping_date_and_yahoo_uses_unadjusted_close():
    ibkr = minutes("2026-11-27", count=210).rename_axis("ts").reset_index()
    yahoo = pd.concat([minutes("2026-11-27", price=200), minutes("2026-11-30", price=300)])
    yahoo = yahoo.rename(columns=str.title).tz_convert("UTC")
    yahoo["Adj Close"] = 999
    combined = dataset.combine_sources(ibkr, yahoo)
    assert combined.index.is_unique and combined.index.is_monotonic_increasing
    assert combined.source.value_counts().to_dict() == {"IBKR": 210, "Yahoo": 390}
    assert (combined.loc["2026-11-27"].close == 100).all()
    assert (combined.loc["2026-11-30"].close == 300).all()


def test_yahoo_repair_recovers_consecutive_totals_and_vwap_without_changing_auctions():
    true = minutes().assign(volume=80_000 + np.arange(390) * 100)
    true["close"] += np.sin(np.arange(390))
    true.loc[true.index[[0, -1]], "volume"] = [3_270_000, 2_700_000]
    raw = true.copy()
    spikes = true.index[[1, 24, 25, 150, 388]]
    raw.loc[spikes, "volume"] = true.volume.cumsum().loc[spikes]

    fixed = dataset.repair_yahoo_cumulative_volume(raw)
    assert (raw.volume != fixed.volume).sum() == len(spikes)
    pd.testing.assert_frame_equal(fixed, true)
    for bars in (lambda x: x, dataset.resample_m5):
        np.testing.assert_allclose(
            dataset.developing_vwap(bars(fixed)), dataset.developing_vwap(bars(true)),
            rtol=0, atol=1e-12,
        )


def test_yahoo_repair_reanchors_near_total_but_ignores_doubled_print():
    raw = minutes().assign(volume=100_000)
    raw.loc[raw.index[0], "volume"] = 3_000_000
    # Prior total 4.9M. The next delta is implausible, but 5.6M is a usable anchor.
    raw.loc[raw.index[20:24], "volume"] = [5_600_000, 5_680_000, 11_500_000, 5_850_000]
    fixed = dataset.repair_yahoo_cumulative_volume(raw)
    assert fixed.volume.iloc[20:24].tolist() == [100_000, 80_000, 100_000, 70_000]


def test_unrepaired_volume_spike_fails_validation_and_is_never_repaired_on_ibkr():
    raw = minutes().assign(volume=100_000)
    raw.loc[raw.index[40], "volume"] = 4_100_000
    with pytest.raises(ValueError, match="Volume spike.*2026-01-02 10:10:00.*4100000"):
        dataset.validate_minutes(raw)
    with pytest.raises(ValueError, match="Volume spike"):
        dataset.combine_sources(raw, minutes("2026-11-30"))


def test_volume_guard_floor_and_interior_boundaries():
    bars = minutes().assign(volume=10_000)
    bars.loc[bars.index[[0, -2, -1]], "volume"] = 2_000_000
    bars.loc[bars.index[1], "volume"] = 500_000
    dataset.validate_minutes(bars)
    for pos in (1, -3):
        invalid = bars.copy()
        invalid.loc[invalid.index[pos], "volume"] = 500_001
        with pytest.raises(ValueError, match="Volume spike"):
            dataset.validate_minutes(invalid)


def test_all_yahoo_sessions_including_nonqualifiers_use_repaired_volume():
    raw = dataset.regular_hours(pd.read_parquet(dataset.YAHOO))
    fixed = dataset.combine_sources(minutes().iloc[:0], raw)
    assert fixed.loc["2026-12-03 09:54", "volume"] == 117_930
    assert fixed.loc["2026-12-18 09:32", "volume"] == 429_980
    manifest = json.loads((dataset.OUTPUT / "manifest.json").read_text())
    changed = (raw.volume != fixed.volume).sum()
    assert changed == manifest["yahoo_volume_bars_repaired"] == 336
    assert fixed.index.normalize().nunique() == 19
    for date, session in fixed.groupby(fixed.index.date):
        assert 15_000_000 <= session.volume.sum() <= 60_000_000, date
        assert session.volume.iloc[0] < 10_000_000
        auctions = session.index[[0, -1]]
        assert session.volume.loc[auctions].equals(raw.volume.loc[auctions])
        session = session.assign(vwap=dataset.developing_vwap(session))
        signal = dataset.find_retest(session)
        path = dataset.OUTPUT / f"days/{date}.json"
        if signal is None:
            assert not path.exists()
        else:
            day = json.loads(path.read_text())
            assert day["summary"]["side"] == signal["side"]
            assert day["summary"]["retest_ts"] == signal["retest_ts"]
            assert [bar["v"] for bar in day["m1"]] == session.volume.tolist()
            for frame, bars in [("m1", session), ("m5", dataset.resample_m5(session))]:
                typical = (bars.high + bars.low + bars.close) / 3
                vwap = (typical * bars.volume).cumsum() / bars.volume.cumsum()
                assert [bar["vwap"] for bar in day[frame]] == [round(v, 4) for v in vwap]


@pytest.mark.parametrize("column,value", [
    ("open", 0), ("close", np.nan), ("high", np.inf), ("low", -1),
    ("low", 100.1), ("high", 99.9), ("volume", -1), ("volume", np.inf),
])
def test_invalid_ohlcv_is_rejected(column, value):
    bars = minutes().astype(float)
    bars.loc[bars.index[10], column] = value
    with pytest.raises(ValueError, match="Invalid OHLCV"):
        dataset.validate_minutes(bars)


def test_duplicate_unsorted_and_missing_minutes_are_rejected():
    bars = minutes()
    for invalid in [pd.concat([bars.iloc[:1], bars]), bars.iloc[::-1], bars.drop(bars.index[2])]:
        with pytest.raises(ValueError):
            dataset.validate_minutes(invalid)


def test_nonqualifying_session_still_supplies_previous_close_and_ema(tmp_path):
    prior = minutes("2025-12-31", price=80)
    skipped = minutes(price=100)
    today = minutes("2026-01-05", price=110)
    today.iloc[1] = [114, 115, 113, 114, 10]
    bars = pd.concat([prior, skipped, today]).assign(source="IBKR")
    stale = tmp_path / "days/2026-01-02.json"
    stale.parent.mkdir()
    stale.write_text("{}")
    manifest = dataset.build_dataset(bars, tmp_path)
    assert not stale.exists()
    assert manifest["counts"]["non_qualifying_days"] == 1
    assert manifest["days"][0]["prev_close_return_pct"] == 10
    day = json.loads((tmp_path / "days/2026-01-05.json").read_text())
    assert day["m1"][0]["ema9"] == 102
    assert day["m5"][0]["ema9"] == 102


def test_summary_uses_session_extremes_and_distinct_return_bases():
    bars = minutes(count=390).assign(source="Yahoo", vwap=102.0)
    bars.loc[bars.index[100], "low"] = 93
    bars.loc[bars.index[250], "high"] = 109
    bars.loc[bars.index[-1], ["high", "close"]] = [106, 105]
    summary = dataset.summarize(bars, 97, {})
    assert (summary["open"], summary["high"], summary["low"], summary["close"]) == (100, 109, 93, 105)
    assert summary["vwap_close"] == 102
    assert summary["close_vs_vwap_pct"] == 2.94
    assert summary["day_return_pct"] == 5
    assert summary["prev_close_return_pct"] == 8.25


def test_manifest_coverage_and_source_totals():
    manifest = json.loads((dataset.OUTPUT / "manifest.json").read_text())
    assert (manifest["symbol"], manifest["year"], manifest["window_et"]) == ("QQQ", 2026, "09:30-10:30")
    assert manifest["counts"] == {
        "total_2026_sessions": 247, "qualifying_days": 229, "ride_up_count": 110,
        "ride_down_count": 119, "non_qualifying_days": 18,
    }
    assert manifest["date_coverage"] == {
        "first_session": "2026-01-02", "last_session": "2026-12-24",
        "first_qualifying": "2026-01-02", "last_qualifying": "2026-12-23",
    }
    assert manifest["source_breakdown"] == {
        "IBKR": {"sessions": 228, "qualifying": 214, "first": "2026-01-02", "last": "2026-11-27"},
        "Yahoo": {"sessions": 19, "qualifying": 15, "first": "2026-11-30", "last": "2026-12-24"},
    }


def test_january_open_uses_december_closes():
    first = json.loads((dataset.OUTPUT / "days/2026-01-02.json").read_text())
    assert first["summary"]["prev_close_return_pct"] == round((613.11 - 614.28) / 614.28 * 100, 2)
    for frame, expected in [
        ("m1", [616.0042, 615.5383, 615.5322]),
        ("m5", [616.0791, 616.1709, 616.8351]),
    ]:
        assert [first[frame][0][f"ema{p}"] for p in (9, 21, 50)] == expected


def test_generated_daily_volumes_and_no_interior_spikes():
    for path in (dataset.OUTPUT / "days").glob("*.json"):
        day = json.loads(path.read_text())
        volume = [bar["v"] for bar in day["m1"]]
        if day["summary"]["source"] == "Yahoo":
            assert 15_000_000 <= sum(volume) <= 60_000_000, path
        else:
            assert 10_000_000 <= sum(volume) <= 100_000_000, path
        assert [bar["v"] for bar in day["m5"]] == [
            sum(volume[i:i + 5]) for i in range(0, len(volume), 5)
        ], path
        for i in range(1, len(volume) - 2):
            local = median(volume[max(0, i - 10):i + 11])
            assert volume[i] <= max(30 * local, 500_000), (path, i)


def test_all_generated_files_match_manifest_and_have_complete_finite_bars():
    manifest = json.loads((dataset.OUTPUT / "manifest.json").read_text())
    entries = manifest["days"]
    files = sorted((dataset.OUTPUT / "days").glob("*.json"))
    counts = manifest["counts"]
    assert [f.stem for f in files] == [s["date"] for s in entries]
    assert len(files) == counts["qualifying_days"]
    assert Counter(s["side"] for s in entries) == {
        "up": counts["ride_up_count"], "down": counts["ride_down_count"],
    }
    for source, stats in manifest["source_breakdown"].items():
        assert sum(s["source"] == source for s in entries) == stats["qualifying"]

    for path, summary in zip(files, entries):
        raw = path.read_text()
        assert all(token not in raw for token in ("NaN", "Infinity", "null")), path
        data = json.loads(raw)
        assert data["summary"] == summary
        start = int(pd.Timestamp(f"{path.stem} 09:30", tz=dataset.ET).timestamp())
        assert data["first_hour_end_ts"] == start + 3600
        assert start < summary["retest_ts"] <= start + 3600
        assert summary["retest_m5_ts"] == summary["retest_ts"] // 300 * 300
        retest = data["m1"][(summary["retest_ts"] - start) // 60]
        assert (retest["vwap"], retest["c"]) == (summary["retest_vwap"], summary["retest_price"])
        assert summary["is_half_day"] is (path.stem in {"2026-11-27", "2026-12-24"})
        length = 210 if summary["is_half_day"] else 390
        for frame, step in [("m1", 60), ("m5", 300)]:
            bars = data[frame]
            assert [b["t"] for b in bars] == list(range(start, start + length * 60, step))
            for bar in bars:
                assert set(bar) == {"t", "o", "h", "l", "c", "v", "vwap", "ema9", "ema21", "ema50"}
                assert all(math.isfinite(value) for value in bar.values())
                assert isinstance(bar["t"], int) and isinstance(bar["v"], int)
                assert bar["v"] >= 0 and 0 < bar["l"] <= min(bar["o"], bar["c"])
                assert bar["h"] >= max(bar["o"], bar["c"])
