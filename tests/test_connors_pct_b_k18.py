"""S1-K18: Connors %B on the next-open book.

Public pattern: long when close is above SMA(200) and %B of Bollinger
Bands(20, 2σ) is strictly below 0.2 for 3 consecutive closes. Flat when
%B is strictly above 0.8. Signal on the close, fill at the next open.
No short and no trail. SMA(200) only filters entries.

%B is (close − lower) / (upper − lower) on the population bands. BandWidth
is (upper − lower) / mid. The parked S1-K6 squeeze is BandWidth at a
120-bar low. Neither is this preset. The Connors RSI exit (close > SMA(5))
is not this exit. The overnight grid stays `s1-board-v1` at 25 cells, and
the SPY/QQQ overnight book stays off it.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from dixon.api import app
from dixon.backtest import run_backtest
from dixon.compute_indicators import (
    below_threshold_flags,
    bollinger,
    pct_b_below_flags,
    percent_b,
    sma,
)
from dixon.costs import CostModel
from dixon.db import connect
from dixon.overnight import OVERNIGHT_SYMBOLS
from dixon.rules import (
    PCT_B_ABOVE_THRESHOLD_DEFAULT,
    PCT_B_BELOW_THRESHOLD_DEFAULT,
    PCT_B_N_DEFAULT,
    PCT_B_NUM_STD_DEFAULT,
    PCT_B_WINDOW_DEFAULT,
    SignalView,
    condition_true,
    signal_requirements,
    target_side,
    validate_rules,
    windows_used,
)
from dixon.strategy_board import GRID_VERSION, grid_cells

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "dixon" / "static"
FIXTURE = Path(__file__).parent / "fixtures" / "connors_pct_b_k18_aapl.json"
GOLDEN_START = date(2024, 1, 2)
# Parked S1-K6. Not a condition type. BandWidth at a 120-bar low.
S1_K6_SQUEEZE_N = 120

ZERO_COSTS = {
    "hk_commission_bps": 0,
    "hk_spread_ticks": 0,
    "us_commission_per_share": 0,
    "us_commission_min": 0,
    "us_spread_bps": 0,
}


def _empty_sides():
    return {
        "long": {"logic": "AND", "conditions": []},
        "flat": {"logic": "AND", "conditions": []},
        "short": {"logic": "AND", "conditions": []},
    }


def _rules(**sides):
    rules = _empty_sides()
    rules.update(sides)
    return rules


def _public():
    """The locked Public preset, before canonicalisation."""
    return _rules(
        long={
            "logic": "AND",
            "conditions": [
                {"type": "price_gt_ma", "window": 200},
                {
                    "type": "pct_b_below_n",
                    "window": 20,
                    "num_std": 2,
                    "threshold": 0.2,
                    "n": 3,
                },
            ],
        },
        flat={
            "logic": "OR",
            "conditions": [
                {"type": "pct_b_above", "window": 20, "num_std": 2, "threshold": 0.8}
            ],
        },
    )


def _insert(rows, symbol="AAPL", market="US", start=GOLDEN_START):
    con = connect()
    for i, (open_, high, low, close, volume) in enumerate(rows):
        con.execute(
            """
            INSERT INTO daily_bars
              (market, symbol, trade_date, open, high, low, close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [market, symbol, start + timedelta(days=i), open_, high, low, close, volume],
        )
    return con


def _run(con, rules, start, end, costs=None, symbol="AAPL", market="US"):
    return run_backtest(
        con,
        {
            "id": "k18",
            "name": "connors %b",
            "symbol": symbol,
            "market": market,
            "timeframe": "daily",
            "rules": rules,
        },
        start,
        end,
        ZERO_COSTS if costs is None else costs,
    )


def _day(start, offset):
    return (start + timedelta(days=offset)).isoformat()


def _ohlc(closes, *, wick=0.25):
    """Open is this close plus 0.5, so a next-open fill is not the signal close."""
    rows = []
    for close in closes:
        open_ = float(close) + 0.5
        high = max(open_, float(close)) + wick
        low = min(open_, float(close)) - wick
        rows.append((open_, high, low, float(close)))
    return rows


def _with_volume(rows, volume=1_000_000):
    return [(*bar, volume) for bar in rows]


def public_closes():
    """Climb above SMA(200), three %B<0.2 closes, a dip through the average, then a rally.

    Index 212 is the only bar that is both above SMA(200) and the third
    consecutive %B below 0.2. The next open (index 213) is the entry.
    Index 213 then closes below SMA(200) with %B still at or below 0.8, so
    the gate does not flatten. Index 215 closes above SMA(5) with %B still
    at or below 0.8. Index 217 is the first %B above 0.8. Index 218 is the exit.
    """
    closes = [100.0] * 170
    for i in range(40):
        closes.append(102 + i * 0.35 + (0.25 if i % 2 == 0 else -0.25))
    last = closes[-1]
    closes += [last - 6.5, last - 10.0, last - 12.0]
    closes += [100.2, 104.0, 107.0, 112.0, 130.0, 124.0]
    assert len(closes) == 219
    return closes


def gate_block_closes():
    """Same climb, but the third %B<0.2 close is at or below SMA(200)."""
    closes = [100.0] * 170
    for i in range(40):
        closes.append(102 + i * 0.35 + (0.25 if i % 2 == 0 else -0.25))
    last = closes[-1]
    closes += [last - 6.0, last - 10.0, last - 14.0, last - 14.0]
    return closes


def distinct_closes():
    """Wide oscillation, a tightening squeeze, then a three-close break of the lower band.

    Index 150 is an S1-K6 squeeze (%B near 0.5, BandWidth at a 120-bar low).
    Index 153 completes %B below 0.2 for 3 closes while BandWidth is wide.
    """
    wide = [100 + (2.0 if i % 2 == 0 else -2.0) for i in range(80)]
    tight = []
    for i in range(70):
        amp = 2.0 * (1 - i / 80)
        tight.append(100 + (amp if i % 2 == 0 else -amp))
    return wide + tight + [100.0, 70.0, 60.0, 50.0]


def _bandwidth(close, window=20, num_std=2.0):
    """Test-only BandWidth. Not a strategy predicate. S1-K6 stays parked."""
    mid, upper, lower = bollinger(close, window, num_std)
    width = upper - lower
    out = width / mid
    return out.mask((mid == 0) | (width == 0) | ~np.isfinite(out))


def _squeeze(bw, n=S1_K6_SQUEEZE_N):
    """Parked S1-K6: positive BandWidth equals the minimum of the last n bars."""
    mn = bw.rolling(n, min_periods=n).min()
    return bw.notna() & mn.notna() & (bw == mn) & (bw > 0)


def _true_idx(flags: pd.Series) -> list[int]:
    return [i for i in range(len(flags)) if flags.iloc[i] == 1.0]


def _locked(result):
    return {
        "currency": result["currency"],
        "starting_capital": result["starting_capital"],
        "metrics": result["metrics"],
        "trades": result["trades"],
        "open_position": result["open_position"],
        "equity_curve": result["equity_curve"],
    }


def _roundtrip(payload):
    return json.loads(json.dumps(payload, sort_keys=True))


def test_percent_b_matches_the_band_formula_and_is_not_bandwidth():
    close = pd.Series(distinct_closes(), dtype=float)
    pb = percent_b(close, 20, 2.0)
    mid, upper, lower = bollinger(close, 20, 2.0)
    width = upper - lower
    hand = ((close - lower) / width).mask((width == 0) | width.isna() | ~np.isfinite(width))
    pd.testing.assert_series_equal(pb, hand, check_names=False)

    bw = _bandwidth(close, 20, 2.0)
    both = pb.notna() & bw.notna()
    assert int(both.sum()) > 20
    assert not np.allclose(pb[both].to_numpy(), bw[both].to_numpy())

    # A zero-width window has no %B. Window 1 is always zero width.
    flat = pd.Series([100.0] * 25)
    assert percent_b(flat, 20, 2.0).isna().all()
    assert percent_b(flat, 1, 2.0).isna().all()
    assert pct_b_below_flags(flat, 20, 2.0, 0.2, 3).isna().all()


def test_streak_is_strict_and_a_tie_at_the_line_breaks_it():
    """0.2 is not below 0.2. The three closes before the tie do not complete N=3."""
    levels = pd.Series([0.1, 0.1, 0.2, 0.19, 0.1, 0.1])
    flags = below_threshold_flags(levels, 0.2, 3)
    assert _true_idx(flags) == [5]
    assert flags.iloc[2] != 1.0
    assert flags.iloc[4] != 1.0
    # Inclusive <= would have turned the tie bar on. The operator does not.
    inclusive = levels.notna() & (levels <= 0.2)
    assert bool(inclusive.iloc[2])
    assert flags.iloc[2] != 1.0

    above = {"type": "pct_b_above", "window": 20, "num_std": 2.0, "threshold": 0.8}
    on_line = SignalView(close=1, mas={}, mas_prev={}, pct_b={(20, 2.0): 0.8})
    over = SignalView(close=1, mas={}, mas_prev={}, pct_b={(20, 2.0): 0.8 + 1e-9})
    under = SignalView(close=1, mas={}, mas_prev={}, pct_b={(20, 2.0): 0.8 - 1e-9})
    missing = SignalView(close=1, mas={}, mas_prev={})
    assert not condition_true(above, on_line)
    assert condition_true(above, over)
    assert not condition_true(above, under)
    assert not condition_true(above, missing)

    streak = {
        "type": "pct_b_below_n",
        "window": 20,
        "num_std": 2.0,
        "threshold": 0.2,
        "n": 3,
    }
    assert condition_true(
        streak,
        SignalView(close=1, mas={}, mas_prev={}, pct_b_below={(20, 2.0, 0.2, 3): 1.0}),
    )
    assert not condition_true(streak, SignalView(close=1, mas={}, mas_prev={}))


def test_k18_is_not_bandwidth_and_not_the_parked_s1_k6_squeeze():
    """A squeeze near %B 0.5 is not an entry. Three closes under the band are not a squeeze.

    BandWidth < 0.2 is also the wrong rule: the squeeze bar is under that
    line and the %B streak bar is not.
    """
    close = pd.Series(distinct_closes(), dtype=float)
    pb = percent_b(close, 20, 2.0)
    flags = pct_b_below_flags(close, 20, 2.0, 0.2, 3)
    bw = _bandwidth(close, 20, 2.0)
    squeeze = _squeeze(bw, S1_K6_SQUEEZE_N)
    bw_low = bw.notna() & (bw < 0.2)

    assert _true_idx(flags) == [153]
    assert bool(squeeze.iloc[150])
    assert not bool(squeeze.iloc[153])
    assert float(pb.iloc[150]) == pytest.approx(0.5124, abs=1e-3)
    assert float(pb.iloc[150]) > 0.2
    assert flags.iloc[150] != 1.0
    assert bool(bw_low.iloc[150])
    assert float(bw.iloc[153]) > 0.2
    assert not bool(bw_low.iloc[153])
    assert float(pb.iloc[153]) < 0.2
    assert not (set(_true_idx(flags)) & {i for i in range(len(close)) if bool(squeeze.iloc[i])})

    rules_src = (ROOT / "dixon" / "rules.py").read_text()
    for banned in ('"bandwidth"', '"bb_bandwidth"', '"bb_width"', '"squeeze"'):
        assert banned not in rules_src
    for banned in ("bandwidth", "bb_bandwidth", "squeeze"):
        with pytest.raises(ValueError, match="unknown condition"):
            validate_rules(
                _rules(long={"logic": "AND", "conditions": [{"type": banned}]})
            )
    # The parked lookback is documentation, not a knob on the public preset.
    public = validate_rules(_public())
    assert str(S1_K6_SQUEEZE_N) not in json.dumps(public)
    assert "bandwidth" not in json.dumps(public)


def test_public_preset_is_the_lock_and_not_the_connors_sma5_exit():
    rules = validate_rules(_public())
    assert rules["long"]["logic"] == "AND"
    assert rules["long"]["conditions"] == [
        {"type": "price_gt_ma", "window": 200},
        {
            "type": "pct_b_below_n",
            "window": 20,
            "num_std": 2.0,
            "threshold": 0.2,
            "n": 3,
        },
    ]
    assert rules["flat"] == {
        "logic": "OR",
        "conditions": [
            {"type": "pct_b_above", "window": 20, "num_std": 2.0, "threshold": 0.8}
        ],
    }
    assert rules["short"]["conditions"] == []
    assert "trail_pct" not in rules
    assert "book" not in rules
    assert {"type": "price_gt_ma", "window": 5} not in rules["flat"]["conditions"]
    assert windows_used(rules) == [200]
    reqs = signal_requirements(rules)
    assert reqs["pct_b"] == [[20, 2.0]]
    assert reqs["pct_b_below"] == [[20, 2.0, 0.2, 3]]
    assert PCT_B_WINDOW_DEFAULT == 20
    assert PCT_B_NUM_STD_DEFAULT == 2.0
    assert PCT_B_BELOW_THRESHOLD_DEFAULT == 0.2
    assert PCT_B_ABOVE_THRESHOLD_DEFAULT == 0.8
    assert PCT_B_N_DEFAULT == 3

    # Omitted knobs store the public lines. 19 is a legal Bollinger window.
    stored = validate_rules(
        _rules(
            long={"logic": "AND", "conditions": [{"type": "pct_b_below_n"}]},
            flat={"logic": "OR", "conditions": [{"type": "pct_b_above"}]},
        )
    )
    assert stored["long"]["conditions"][0]["window"] == 20
    assert stored["flat"]["conditions"][0]["threshold"] == 0.8
    assert validate_rules(
        _rules(
            long={
                "logic": "AND",
                "conditions": [{"type": "pct_b_below_n", "window": 19, "num_std": 2}],
            }
        )
    )["long"]["conditions"][0]["window"] == 19
    with pytest.raises(ValueError, match="fixed menu"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "price_gt_ma", "window": 19}]})
        )


def test_public_tape_flags_match_the_entry_and_the_exit():
    close = pd.Series(public_closes(), dtype=float)
    pb = percent_b(close, 20, 2.0)
    flags = pct_b_below_flags(close, 20, 2.0, 0.2, 3)
    ma200 = sma(close, 200)
    ma5 = sma(close, 5)
    assert _true_idx(flags)[0] == 212
    assert bool(close.iloc[212] > ma200.iloc[212])
    assert float(pb.iloc[212]) < 0.2
    # Two closes are not three. The bar before the signal is not an entry.
    assert flags.iloc[211] != 1.0
    # The gate does not flatten: still below 0.8, and under the average.
    assert bool(close.iloc[213] < ma200.iloc[213])
    assert float(pb.iloc[213]) <= 0.8
    # SMA(5) would exit here. %B does not.
    assert bool(close.iloc[215] > ma5.iloc[215])
    assert float(pb.iloc[215]) <= 0.8
    assert flags.iloc[215] != 1.0
    assert float(pb.iloc[216]) <= 0.8
    assert float(pb.iloc[217]) > 0.8
    # Same thresholds cannot both complete the streak and exit.
    above = pb > 0.8
    assert not any(flags.iloc[i] == 1.0 and bool(above.iloc[i]) for i in range(len(close)))
    # N=4 and a 0.0 line do not see the same entry. The knobs are live.
    assert pct_b_below_flags(close, 20, 2.0, 0.2, 4).iloc[212] != 1.0
    assert pct_b_below_flags(close, 20, 2.0, 0.0, 3).iloc[212] != 1.0
    # BandWidth on the entry is not a 120-bar low, and it is not the %B reading.
    bw = _bandwidth(close)
    assert not bool(_squeeze(bw).iloc[212])
    assert float(bw.iloc[212]) != pytest.approx(float(pb.iloc[212]))
    assert float(bw.iloc[212]) > float(bw.iloc[200:212].min())


def test_backtest_fills_the_next_open_and_holds_through_sma5_and_sma200():
    start = GOLDEN_START
    closes = public_closes()
    rows = _with_volume(_ohlc(closes))
    con = _insert(rows, start=start)
    try:
        end = start + timedelta(days=len(rows) - 1)
        result = _run(con, _public(), start, end)
        sma5_exit = _rules(
            long=_public()["long"],
            flat={"logic": "OR", "conditions": [{"type": "price_gt_ma", "window": 5}]},
        )
        connors_sma5 = _run(con, sma5_exit, start, end)
    finally:
        con.close()

    assert result["metrics"]["trade_count"] == 1
    trade = result["trades"][0]
    assert trade["side"] == "long"
    assert trade["exit_reason"] == "signal"
    assert trade["entry_date"] == _day(start, 213)
    assert trade["exit_date"] == _day(start, 218)
    assert trade["entry_price"] == pytest.approx(rows[213][0])
    assert trade["exit_price"] == pytest.approx(rows[218][0])
    assert trade["entry_price"] != pytest.approx(closes[212])
    assert trade["exit_price"] != pytest.approx(closes[217])
    sides = {point["date"]: point["side"] for point in result["equity_curve"]}
    assert sides[_day(start, 212)] == "flat"
    assert sides[_day(start, 213)] == "long"
    assert sides[_day(start, 215)] == "long"
    assert sides[_day(start, 217)] == "long"
    assert sides[_day(start, 218)] == "flat"

    assert connors_sma5["trades"][0]["entry_date"] == trade["entry_date"]
    assert connors_sma5["trades"][0]["exit_date"] == _day(start, 216)
    assert connors_sma5["trades"][0]["exit_date"] != trade["exit_date"]

    # A huge wick does not move %B. Same closes, same fills.
    fat = _with_volume(_ohlc(closes, wick=20))
    con = _insert(fat, symbol="MSFT", start=start)
    try:
        wicked = _run(con, _public(), start, end, symbol="MSFT")
    finally:
        con.close()
    assert wicked["trades"][0]["entry_date"] == trade["entry_date"]
    assert wicked["trades"][0]["exit_date"] == trade["exit_date"]
    assert wicked["trades"][0]["entry_price"] == pytest.approx(fat[213][0])

    # History before the window still seeds the bands.
    con = _insert(rows, symbol="SPY", start=start)
    try:
        warmed = _run(con, _public(), start + timedelta(days=212), end, symbol="SPY")
    finally:
        con.close()
    assert warmed["trades"][0]["entry_date"] == _day(start, 213)
    assert warmed["trades"][0]["exit_date"] == _day(start, 218)

    # No next open, no position.
    con = _insert(_with_volume(_ohlc(closes[:213])), symbol="QQQ", start=start)
    try:
        hung = _run(con, _public(), start, start + timedelta(days=212), symbol="QQQ")
    finally:
        con.close()
    assert hung["trades"] == []
    assert hung["open_position"] is None


def test_sma200_gate_blocks_an_entry_the_streak_alone_would_take():
    start = date(2024, 3, 1)
    rows = _with_volume(_ohlc(gate_block_closes()))
    con = _insert(rows, start=start)
    ungated = _rules(
        long={
            "logic": "AND",
            "conditions": [
                {"type": "pct_b_below_n", "window": 20, "num_std": 2, "threshold": 0.2, "n": 3}
            ],
        },
        flat=_public()["flat"],
    )
    try:
        end = start + timedelta(days=len(rows) - 1)
        gated = _run(con, _public(), start, end)
        opened = _run(con, ungated, start, end)
    finally:
        con.close()
    assert gated["trades"] == []
    assert gated["open_position"] is None
    assert opened["open_position"]["side"] == "long"
    assert opened["open_position"]["entry_date"] == _day(start, 213)
    close = pd.Series(gate_block_closes(), dtype=float)
    assert pct_b_below_flags(close, 20, 2, 0.2, 3).iloc[212] == 1.0
    assert float(close.iloc[212]) < float(sma(close, 200).iloc[212])


def test_threshold_and_streak_length_change_the_trade():
    start = GOLDEN_START
    rows = _with_volume(_ohlc(public_closes()))
    con = _insert(rows, start=start)
    softer = _public()
    softer["long"]["conditions"][1]["threshold"] = 0.0
    shorter = _public()
    shorter["long"]["conditions"][1]["n"] = 2
    try:
        end = start + timedelta(days=len(rows) - 1)
        missed = _run(con, softer, start, end)
        early = _run(con, shorter, start, end)
    finally:
        con.close()
    assert missed["trades"] == []
    assert missed["open_position"] is None
    assert early["trades"][0]["entry_date"] == _day(start, 212)


def test_validation_rejects_bad_knobs_and_the_overnight_book():
    with pytest.raises(ValueError, match="num_std"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "pct_b_above", "num_std": 0}]})
        )
    with pytest.raises(ValueError, match="num_std"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "pct_b_below_n", "num_std": -1}]})
        )
    with pytest.raises(ValueError, match="threshold"):
        validate_rules(
            _rules(
                flat={
                    "logic": "OR",
                    "conditions": [{"type": "pct_b_above", "threshold": 100.1}],
                }
            )
        )
    with pytest.raises(ValueError, match="pct_b_below_n n"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "pct_b_below_n", "n": 0}]})
        )
    with pytest.raises(ValueError, match="must be an integer"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "pct_b_below_n", "n": True}]})
        )
    with pytest.raises(ValueError, match="overnight book is long consec_down_n only"):
        validate_rules({**_public(), "book": "overnight"})


def test_golden_aapl_connors_pct_b_is_bit_stable_on_the_default_us_book():
    """Default US costs. One closed long. The fixture is the whole marked book."""
    assert FIXTURE.is_file(), f"missing golden fixture {FIXTURE}"
    expected = json.loads(FIXTURE.read_text())
    start = GOLDEN_START
    rows = _with_volume(_ohlc(public_closes()))
    con = _insert(rows, start=start)
    try:
        end = start + timedelta(days=len(rows) - 1)
        result = _run(con, _public(), start, end, costs={})
    finally:
        con.close()

    assert result["costs"] == CostModel().to_dict()
    assert result["currency"] == "USD"
    assert result["starting_capital"] == 100_000
    assert result["metrics"]["trade_count"] == 1
    assert result["trades"][0]["side"] == "long"
    assert result["trades"][0]["exit_reason"] == "signal"
    assert result["trades"][0]["entry_date"] == _day(start, 213)
    assert result["trades"][0]["exit_date"] == _day(start, 218)
    assert result["open_position"] is None
    assert result["metrics"]["total_pnl"] == pytest.approx(result["trades"][0]["pnl"])
    assert _roundtrip(_locked(result)) == expected["result"]
    assert expected["symbol"] == "AAPL"
    assert expected["window"] == 20
    assert expected["num_std"] == 2
    assert expected["entry"] == "pct_b < 0.2 for 3 closes AND close > SMA(200)"
    assert expected["exit"] == "pct_b > 0.8"
    assert expected["costs"] == "us-v1.2-defaults"
    assert expected["note"] == "Bollinger %B, not BandWidth and not S1-K6"


def write_golden_fixture(path: Path | None = None) -> dict:
    """Regenerate tests/fixtures/connors_pct_b_k18_aapl.json. Not used by pytest."""
    start = GOLDEN_START
    rows = _with_volume(_ohlc(public_closes()))
    con = _insert(rows, start=start)
    try:
        end = start + timedelta(days=len(rows) - 1)
        result = _run(con, _public(), start, end, costs={})
    finally:
        con.close()
    payload = {
        "symbol": "AAPL",
        "window": 20,
        "num_std": 2,
        "entry": "pct_b < 0.2 for 3 closes AND close > SMA(200)",
        "exit": "pct_b > 0.8",
        "book": "next-open",
        "costs": "us-v1.2-defaults",
        "note": "Bollinger %B, not BandWidth and not S1-K6",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "closed_pnl": result["trades"][0]["pnl"],
        "result": _roundtrip(_locked(result)),
    }
    dest = path or FIXTURE
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return payload


def test_api_persists_the_public_defaults_and_does_not_cache_percent_b():
    start = GOLDEN_START
    rows = _with_volume(_ohlc(public_closes()), volume=1000)
    _insert(rows, start=start)
    client = TestClient(app)
    created = client.post(
        "/strategies",
        json={
            "name": "Connors %B",
            "symbol": "aapl",
            "timeframe": "daily",
            "rules": _rules(
                long={
                    "logic": "AND",
                    "conditions": [
                        {"type": "price_gt_ma", "window": 200},
                        {"type": "pct_b_below_n"},
                    ],
                },
                flat={"logic": "OR", "conditions": [{"type": "pct_b_above"}]},
            ),
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["rules"]["long"]["conditions"] == [
        {"type": "price_gt_ma", "window": 200},
        {"type": "pct_b_below_n", "window": 20, "num_std": 2.0, "threshold": 0.2, "n": 3},
    ]
    assert body["rules"]["flat"]["conditions"] == [
        {"type": "pct_b_above", "window": 20, "num_std": 2.0, "threshold": 0.8}
    ]
    assert "trail_pct" not in body["rules"]
    assert "book" not in body["rules"]

    run = client.post(
        f"/strategies/{body['id']}/backtest",
        json={
            "start": start.isoformat(),
            "end": (start + timedelta(days=len(rows) - 1)).isoformat(),
            "costs": ZERO_COSTS,
        },
    )
    assert run.status_code == 200, run.text
    assert run.json()["trades"][0]["entry_date"] == _day(start, 213)
    assert run.json()["trades"][0]["exit_reason"] == "signal"

    con = connect()
    try:
        names = {row[0] for row in con.execute("SELECT DISTINCT name FROM indicator_cache").fetchall()}
    finally:
        con.close()
    assert names == {"MA_200"}
    assert not any("PCT" in name or "BW" in name or name.startswith("BB_") for name in names)

    rejected = client.post(
        "/strategies",
        json={
            "name": "bad sigma",
            "symbol": "AAPL",
            "rules": _rules(
                long={"logic": "AND", "conditions": [{"type": "pct_b_below_n", "num_std": 0}]}
            ),
        },
    )
    assert rejected.status_code == 400


def test_default_costs_are_unchanged_on_a_connors_pct_b_backtest():
    start = GOLDEN_START
    rows = _with_volume(_ohlc(public_closes()), volume=1000)
    con = _insert(rows, start=start)
    try:
        result = _run(con, _public(), start, start + timedelta(days=len(rows) - 1), costs={})
    finally:
        con.close()
    assert result["costs"] == CostModel().to_dict()
    assert result["starting_capital"] == 100_000
    assert result["currency"] == "USD"
    assert result["trades"][0]["entry_commission"] >= 1
    assert result["trades"][0]["exit_commission"] >= 1


def test_board_stays_25_cells_and_the_overnight_book_stays_spy_qqq():
    cells = grid_cells()
    assert GRID_VERSION == "s1-board-v1"
    assert len(cells) == 25
    assert sum(1 for cell in cells if cell.family == "anchor") == 5
    board = (ROOT / "dixon" / "strategy_board.py").read_text()
    assert "pct_b_below_n" not in board
    assert "pct_b_above" not in board
    for cell in cells:
        rules = cell.rules()
        assert "book" not in rules
        blob = cell.rules_json
        assert "pct_b" not in blob
        assert "consec_down_n" not in blob
        for side in ("long", "flat", "short"):
            for cond in rules[side]["conditions"]:
                assert cond["type"] not in {"pct_b_below_n", "pct_b_above", "consec_down_n"}
    assert OVERNIGHT_SYMBOLS == frozenset({"SPY", "QQQ"})


def test_research_panel_wires_the_public_connors_pct_b_preset():
    script = (STATIC / "app.js").read_text()
    html = (STATIC / "index.html").read_text()
    formulas = (ROOT / "indicators" / "FORMULAS.md").read_text()
    readme = (ROOT / "README.md").read_text()
    prd = (ROOT / "PRD.md").read_text()
    start = script.index('id: "connorsPctB"')
    end = script.index('id: "', start + 10)
    block = script[start:end]
    assert "Connors %B" in block
    assert "below 0.2 for 3 consecutive closes" in block
    assert "Exit when %B is above 0.8" in block
    assert "not BandWidth" in block
    assert "S1-K6" in block
    assert '{ type: "price_gt_ma", window: 200 }' in block
    assert '{ type: "pct_b_below_n", window: 20, num_std: 2, threshold: 0.2, n: 3 }' in block
    assert '{ type: "pct_b_above", window: 20, num_std: 2, threshold: 0.8 }' in block
    assert "window: 5" not in block
    assert "trail_pct" not in block
    assert "book" not in block
    assert "pct_b_below_n: { window: 20, num_std: 2, threshold: 0.2, n: 3 }" in script
    assert "pct_b_above: { window: 20, num_std: 2, threshold: 0.8 }" in script
    assert "function isPctBType" in script
    assert "%B below for N closes" in script
    assert "%B above threshold" in script
    assert "below 0.2 for 3 consecutive closes" in html
    assert "above 0.8" in html
    assert "not BandWidth" in html
    assert "S1-K6" in html
    assert "pct_b_below_n" in formulas and "pct_b_above" in formulas
    assert "S1-K6" in formulas
    assert "BandWidth" in formulas
    assert "not BandWidth" in readme or "**Not** BandWidth" in readme
    assert "S1-K6" in readme
    assert "s1-board-v1" in prd
    assert "S1-K6" in prd
    assert "25 cells" in prd


def test_long_beats_flat_only_when_the_streak_is_still_true():
    """Public lines cannot overlap. A caller who overlaps them still keeps long."""
    rules = validate_rules(_public())
    view = SignalView(
        close=110,
        mas={200: 100.0},
        mas_prev={},
        pct_b={(20, 2.0): 0.5},
        pct_b_below={(20, 2.0, 0.2, 3): 1.0},
    )
    # %B 0.5 is not above 0.8, and the view's streak flag is on, so long.
    assert target_side(rules, view, "flat") == "long"
    quiet = SignalView(
        close=110,
        mas={200: 100.0},
        mas_prev={},
        pct_b={(20, 2.0): 0.5},
    )
    assert target_side(rules, quiet, "long") == "long"
    exited = SignalView(
        close=110,
        mas={200: 100.0},
        mas_prev={},
        pct_b={(20, 2.0): 0.81},
    )
    assert target_side(rules, exited, "long") == "flat"
    under = SignalView(
        close=90,
        mas={200: 100.0},
        mas_prev={},
        pct_b={(20, 2.0): 0.1},
        pct_b_below={(20, 2.0, 0.2, 3): 1.0},
    )
    assert target_side(rules, under, "long") == "long"
