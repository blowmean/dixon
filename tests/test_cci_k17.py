"""S1-K17: Lambert CCI on the next-open book, with a fixed-hold time exit.

Chapter lock: long when CCI(10) < −100 at the close (strict), fill at the
next open, and flat on `time_exit_n` 5 — a fixed hold with the entry session
counting as day 1. No short, no trail, and no Public preset.

CCI is the Lambert Commodity Channel Index on typical price (H+L+C)/3: the
distance from its own N-bar average, divided by 0.015 × the mean absolute
deviation. The compare is strict (<), so a reading equal to the line does not
fire; RSI and Williams %R stay inclusive. A zero mean deviation (a flat tape)
is undefined and does not fire. The overnight grid stays `s1-board-v1` at 25
cells, and the SPY/QQQ overnight book stays off it.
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
from dixon.compute_indicators import cci, sma
from dixon.costs import CostModel
from dixon.db import connect
from dixon.rules import (
    CCI_LT_THRESHOLD_DEFAULT,
    CCI_PERIOD_DEFAULT,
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
FIXTURE = Path(__file__).parent / "fixtures" / "cci_k17_aapl.json"
GOLDEN_START = date(2024, 1, 2)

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
    """The locked S1-K17 chapter preset, before canonicalisation."""
    return _rules(
        long={
            "logic": "AND",
            "conditions": [{"type": "cci_lt", "period": 10, "threshold": -100}],
        },
        time_exit_n=5,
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
            "id": "k17",
            "name": "cci",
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
    """Warm-up oscillation, one sharp dip that drives CCI(10) below −100, then recovery.

    The 40 warm-up bars oscillate gently (100 ± 0.5) so CCI stays defined and
    near ±67, never near −100. A single deep bar (99 → 60) drives CCI(10)
    below −100 for exactly three bars (40, 41, 42) and the recovery returns it
    above −100 well before the 5-bar hold ends, so the fixed hold exits once
    and does not re-enter.
    """
    closes = [100.0 + 0.5 * (1 if i % 2 == 0 else -1) for i in range(40)]
    closes += [99.0, 60.0, 85.0, 98.0, 102.0, 104.0, 105.0, 105.0, 105.0, 105.0]
    return closes


def _cci_series(closes, period=10):
    rows = _ohlc(closes)
    high = pd.Series([r[1] for r in rows], dtype=float)
    low = pd.Series([r[2] for r in rows], dtype=float)
    close = pd.Series([r[3] for r in rows], dtype=float)
    return cci(high, low, close, period)


def _first_below(series, threshold=-100.0):
    """First index where the CCI is strictly below the threshold, or None."""
    for i in range(len(series)):
        value = series.iloc[i]
        if value is not None and not pd.isna(value) and float(value) < threshold:
            return i
    return None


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


def test_cci_matches_the_lambert_formula_and_rejects_a_flat_tape():
    rows = _ohlc(public_closes())
    high = pd.Series([r[1] for r in rows], dtype=float)
    low = pd.Series([r[2] for r in rows], dtype=float)
    close = pd.Series([r[3] for r in rows], dtype=float)
    got = cci(high, low, close, 10)

    tp = (high + low + close) / 3.0
    sma_tp = sma(tp, 10)
    mean_dev = (tp - sma_tp).abs().rolling(10, min_periods=10).mean()
    hand = ((tp - sma_tp) / (0.015 * mean_dev)).mask(
        mean_dev.isna() | (mean_dev == 0) | ~np.isfinite((tp - sma_tp) / (0.015 * mean_dev))
    )
    pd.testing.assert_series_equal(got, hand, check_names=False)

    # A flat tape has a zero mean deviation: undefined, not 0.
    flat = pd.Series([100.0] * 30)
    flat_rows = _ohlc(list(flat))
    fhigh = pd.Series([r[1] for r in flat_rows], dtype=float)
    flow = pd.Series([r[2] for r in flat_rows], dtype=float)
    fclose = pd.Series([r[3] for r in flat_rows], dtype=float)
    assert cci(fhigh, flow, fclose, 10).isna().all()

    # Warm-up: the first period − 1 bars are missing.
    assert got.iloc[:9].isna().all()
    assert got.iloc[9] is not None or not got.iloc[9:].isna().all()


def test_cci_lt_is_strict_and_missing_never_fires():
    below = {"type": "cci_lt", "period": 10, "threshold": -100.0}
    on_line = SignalView(close=1, mas={}, mas_prev={}, cci={10: -100.0})
    under = SignalView(close=1, mas={}, mas_prev={}, cci={10: -100.0 - 1e-9})
    over = SignalView(close=1, mas={}, mas_prev={}, cci={10: -99.999})
    missing = SignalView(close=1, mas={}, mas_prev={})
    assert not condition_true(below, on_line)
    assert condition_true(below, under)
    assert not condition_true(below, over)
    assert not condition_true(below, missing)


def test_public_preset_is_the_lock():
    rules = validate_rules(_public())
    assert rules["long"]["logic"] == "AND"
    assert rules["long"]["conditions"] == [
        {"type": "cci_lt", "period": 10, "threshold": -100.0}
    ]
    assert rules["flat"]["conditions"] == []
    assert rules["short"]["conditions"] == []
    assert rules["time_exit_n"] == 5
    assert "trail_pct" not in rules
    assert "book" not in rules
    assert windows_used(rules) == []
    reqs = signal_requirements(rules)
    assert reqs["cci_periods"] == [10]
    assert CCI_PERIOD_DEFAULT == 10
    assert CCI_LT_THRESHOLD_DEFAULT == -100.0

    # Omitted knobs store the chapter lines. 14 and −120 are legal.
    stored = validate_rules(
        _rules(long={"logic": "AND", "conditions": [{"type": "cci_lt"}]})
    )
    assert stored["long"]["conditions"][0]["period"] == 10
    assert stored["long"]["conditions"][0]["threshold"] == -100.0
    assert validate_rules(
        _rules(long={"logic": "AND", "conditions": [{"type": "cci_lt", "period": 14, "threshold": -120}]})
    )["long"]["conditions"][0]["threshold"] == -120.0

    # time_exit_n is a top-level rule, not a condition, and is optional.
    assert validate_rules(_empty_sides()).get("time_exit_n") is None
    assert "time_exit_n" not in validate_rules(_empty_sides())


def test_validation_rejects_bad_knobs_and_the_overnight_book():
    with pytest.raises(ValueError, match="cci_lt period"):
        validate_rules(_rules(long={"logic": "AND", "conditions": [{"type": "cci_lt", "period": 0}]}))
    with pytest.raises(ValueError, match="cci_lt period"):
        validate_rules(_rules(long={"logic": "AND", "conditions": [{"type": "cci_lt", "period": 501}]}))
    with pytest.raises(ValueError, match="cci_lt threshold"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "cci_lt", "threshold": "low"}]})
        )
    with pytest.raises(ValueError, match="must be an integer"):
        validate_rules(
            _rules(long={"logic": "AND", "conditions": [{"type": "cci_lt", "period": True}]})
        )
    with pytest.raises(ValueError, match="time_exit_n"):
        validate_rules(_rules(time_exit_n=0))
    with pytest.raises(ValueError, match="time_exit_n"):
        validate_rules(_rules(time_exit_n=1.5))
    with pytest.raises(ValueError, match="overnight book is long consec_down_n only"):
        validate_rules(
            {
                **_rules(
                    long={"logic": "AND", "conditions": [{"type": "cci_lt"}]},
                ),
                "book": "overnight",
            }
        )
    # A time exit on the overnight book is rejected like a trail.
    from dixon.rules import OVERNIGHT_BOOK

    with pytest.raises(ValueError, match="does not take a time exit"):
        validate_rules(
            {
                "book": OVERNIGHT_BOOK,
                "long": {"logic": "AND", "conditions": [{"type": "consec_down_n", "n": 3}]},
                "flat": {"logic": "AND", "conditions": []},
                "short": {"logic": "AND", "conditions": []},
                "time_exit_n": 5,
            }
        )


def test_time_exit_holds_n_bars_entry_session_is_day_1():
    """A fixed hold exits at the open of session E + N (entry session E is day 1)."""
    start = date(2024, 3, 1)
    # Flat 100 for warm-up, then close 101 at index 5 (close > SMA(5)).
    closes = [100.0] * 5 + [101.0] + [101.0] * 10
    rows = _with_volume(_ohlc(closes))
    con = _insert(rows, start=start)
    rules = _rules(
        long={"logic": "AND", "conditions": [{"type": "price_gt_ma", "window": 5}]},
        time_exit_n=3,
    )
    try:
        result = _run(con, rules, start, start + timedelta(days=len(rows) - 1))
    finally:
        con.close()
    # Signal at index 5 (first close above SMA(5)); entry fills index 6's open.
    assert result["trades"][0]["entry_date"] == _day(start, 6)
    # Held 3 bars (indices 6, 7, 8); exit fills index 9's open.
    assert result["trades"][0]["exit_date"] == _day(start, 9)
    assert result["trades"][0]["exit_reason"] == "time"
    assert result["trades"][0]["entry_price"] == pytest.approx(rows[6][0])
    assert result["trades"][0]["exit_price"] == pytest.approx(rows[9][0])


def test_time_exit_fires_even_when_the_entry_is_still_true():
    """A still-true entry does not reset the clock: the hold forces flat."""
    start = date(2024, 3, 1)
    closes = [100.0] * 5 + [101.0] * 10
    rows = _with_volume(_ohlc(closes))
    con = _insert(rows, start=start)
    rules = _rules(
        long={"logic": "AND", "conditions": [{"type": "price_gt_ma", "window": 5}]},
        time_exit_n=5,
    )
    try:
        result = _run(con, rules, start, start + timedelta(days=len(rows) - 1))
    finally:
        con.close()
    # close stays above SMA(5) throughout, so the entry predicate remains true;
    # the fixed hold still exits at entry + 5.
    assert result["trades"][0]["entry_date"] == _day(start, 6)
    assert result["trades"][0]["exit_date"] == _day(start, 11)
    assert result["trades"][0]["exit_reason"] == "time"


def test_backtest_fills_the_next_open_and_holds_five_bars():
    start = GOLDEN_START
    closes = public_closes()
    rows = _with_volume(_ohlc(closes))
    sig = _first_below(_cci_series(closes))
    assert sig is not None, "public_closes() must drive CCI(10) below −100"
    con = _insert(rows, start=start)
    try:
        end = start + timedelta(days=len(rows) - 1)
        result = _run(con, _public(), start, end)
    finally:
        con.close()
    assert result["metrics"]["trade_count"] == 1
    trade = result["trades"][0]
    assert trade["side"] == "long"
    assert trade["exit_reason"] == "time"
    assert trade["entry_date"] == _day(start, sig + 1)
    assert trade["exit_date"] == _day(start, sig + 1 + 5)
    assert trade["entry_price"] == pytest.approx(rows[sig + 1][0])
    assert trade["exit_price"] == pytest.approx(rows[sig + 6][0])
    assert trade["entry_price"] != pytest.approx(closes[sig])
    sides = {point["date"]: point["side"] for point in result["equity_curve"]}
    assert sides[_day(start, sig)] == "flat"
    assert sides[_day(start, sig + 1)] == "long"
    assert sides[_day(start, sig + 5)] == "long"
    assert sides[_day(start, sig + 6)] == "flat"


def test_golden_aapl_cci_is_bit_stable_on_the_default_us_book():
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
    assert result["trades"][0]["exit_reason"] == "time"
    assert result["open_position"] is None
    assert result["metrics"]["total_pnl"] == pytest.approx(result["trades"][0]["pnl"])
    assert _roundtrip(_locked(result)) == expected["result"]
    assert expected["symbol"] == "AAPL"
    assert expected["period"] == 10
    assert expected["threshold"] == -100
    assert expected["time_exit_n"] == 5
    assert expected["entry"] == "cci(10) < -100"
    assert expected["exit"] == "fixed hold 5 bars (time_exit_n)"
    assert expected["costs"] == "us-v1.2-defaults"
    assert expected["note"] == "Lambert CCI, strict compare, no Public preset"


def write_golden_fixture(path: Path | None = None) -> dict:
    """Regenerate tests/fixtures/cci_k17_aapl.json. Not used by pytest."""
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
        "period": 10,
        "threshold": -100,
        "time_exit_n": 5,
        "entry": "cci(10) < -100",
        "exit": "fixed hold 5 bars (time_exit_n)",
        "book": "next-open",
        "costs": "us-v1.2-defaults",
        "note": "Lambert CCI, strict compare, no Public preset",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "closed_pnl": result["trades"][0]["pnl"],
        "result": _roundtrip(_locked(result)),
    }
    dest = path or FIXTURE
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return payload


def test_api_persists_the_chapter_defaults_and_rejects_bad_knobs():
    start = GOLDEN_START
    rows = _with_volume(_ohlc(public_closes()), volume=1000)
    _insert(rows, start=start)
    client = TestClient(app)
    created = client.post(
        "/strategies",
        json={
            "name": "CCI 10 < −100",
            "symbol": "aapl",
            "timeframe": "daily",
            "rules": _rules(
                long={"logic": "AND", "conditions": [{"type": "cci_lt"}]},
                time_exit_n=5,
            ),
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["rules"]["long"]["conditions"] == [
        {"type": "cci_lt", "period": 10, "threshold": -100.0}
    ]
    assert body["rules"]["time_exit_n"] == 5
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
    assert run.json()["trades"][0]["exit_reason"] == "time"

    con = connect()
    try:
        names = {row[0] for row in con.execute("SELECT DISTINCT name FROM indicator_cache").fetchall()}
    finally:
        con.close()
    # CCI is built from OHLC, not cached on the close-only indicator table.
    assert not any("CCI" in name for name in names)

    rejected = client.post(
        "/strategies",
        json={
            "name": "bad cci",
            "symbol": "AAPL",
            "rules": _rules(long={"logic": "AND", "conditions": [{"type": "cci_lt", "period": 0}]}),
        },
    )
    assert rejected.status_code == 400


def test_board_stays_25_cells_and_cci_is_not_a_cell():
    cells = grid_cells()
    assert GRID_VERSION == "s1-board-v1"
    assert len(cells) == 25
    assert sum(1 for cell in cells if cell.family == "anchor") == 5
    board = (ROOT / "dixon" / "strategy_board.py").read_text()
    assert "cci_lt" not in board
    assert "time_exit_n" not in board
    for cell in cells:
        rules = cell.rules()
        assert "book" not in rules
        assert "time_exit_n" not in rules
        blob = cell.rules_json
        assert "cci_lt" not in blob
        for side in ("long", "flat", "short"):
            for cond in rules[side]["conditions"]:
                assert cond["type"] != "cci_lt"


def test_research_panel_has_no_cci_preset_but_configures_the_condition():
    script = (STATIC / "app.js").read_text()
    html = (STATIC / "index.html").read_text()
    formulas = (ROOT / "indicators" / "FORMULAS.md").read_text()
    readme = (ROOT / "README.md").read_text()

    # No Public preset: CCI has no PUBLIC_PATTERNS id.
    assert 'id: "cci"' not in script
    assert 'id: "cci10"' not in script
    # But the condition is configurable in the editor.
    assert '["cci_lt", "CCI < threshold"]' in script
    assert "function isCciType" in script
    assert "cci_lt: { period: 10, threshold: -100 }" in script
    assert "isCciType(type)" in script
    # The time-exit knob is wired like the trail knob.
    assert "stTimeExitN" in script
    assert "readTimeExitN" in script
    assert "setTimeExitN" in script
    assert "time_exit_n" in script
    assert "stTimeExitN" in html
    assert "cci_lt" in formulas and "time_exit_n" in formulas
    assert "cci_lt" in readme and "time_exit_n" in readme


def test_long_beats_flat_only_when_the_streak_is_still_true():
    rules = validate_rules(_public())
    view = SignalView(close=90, mas={}, mas_prev={}, cci={10: -120.0})
    assert target_side(rules, view, "flat") == "long"
    # CCI above the line holds the open side (no flat condition fires).
    quiet = SignalView(close=90, mas={}, mas_prev={}, cci={10: -50.0})
    assert target_side(rules, quiet, "long") == "long"
    # The time exit is not a condition: target_side never returns it.
    assert target_side(rules, quiet, "flat") == "flat"
