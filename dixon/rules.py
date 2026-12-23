"""Fixed-menu strategy rules (PRD v1.2) plus single-name signal predicates.

Condition types:
  price_gt_ma, price_lt_ma     close vs SMA(window) on the fixed MA menu
  ma_slope_gt_0, ma_slope_lt_0 SMA(window)_t vs SMA(window)_{t-1}
  ma_stack                     ordered windows, direction up (5>20>50) or down
  top50_spike                  symbol is inside that session's market Top-50
                               and the daily spike rule is true
  rel_volume                   volume >= k * SMA(volume, window); defaults k=1.5, window=20
  rsi_lte, rsi_gte             Wilder RSI(period) <= or >= threshold
                               defaults period=2, threshold 5 (lte) or 70 (gte)
  rsi_falling_n, rsi_rising_n  Wilder RSI(period) strictly fell, or rose, versus
                               the prior bar on each of the last `n` closes.
                               Defaults period=14 (the chart RSI), n=3 steps.
                               Equality breaks the run. This is the slope of
                               RSI, not a z-score of the RSI level, and not
                               the threshold tests above.
  willr_lte, willr_gte         Williams %R(period) <= or >= threshold (inclusive,
                               the same as rsi_lte / rsi_gte).
                               %R = (highest high − close) / (highest high − lowest low) × −100
                               over the last `period` bars, including today.
                               Defaults period=7, threshold −95 (lte) or −5 (gte).
                               A zero high-low range is false. Not Donchian and
                               not stochastic %K.
  nr_n                         today's high−low equals the minimum high−low of
                               the last `window` bars, including today
                               (default 7, classic NR7). Ties count, the same
                               inclusive test as close_lowest. A zero range
                               is false. High−low, not true range. Not an
                               opening-range breakout.
  donchian_high                close > max high of the previous `window` bars (default 20)
  donchian_low                 close < min low of the previous `window` bars (default 10)
  close_lowest                 close equals the min close of the last `window` bars,
                               including today (default 7). Ties count. Not a Donchian low.
  close_highest                close equals the max close of the last `window` bars,
                               including today (default 7). Ties count. Not a Donchian high.
  roc_gte, roc_lte             ROC(period) >= or <= threshold, in percent points
                               ROC = (close / close_period_bars_ago − 1) × 100
                               defaults period=7, threshold +1 (gte) or −1 (lte)
  ema_gt_ema, ema_lt_ema       EMA(fast) > EMA(slow), or EMA(fast) < EMA(slow)
                               defaults fast=9, slow=21. Spans are any integer
                               from 1 to 500, not the SMA menu (21 is allowed).
                               True on every bar the inequality holds (the stack),
                               not only the bar it crosses. Equal values and
                               warm-up are false. Volume is not inside this
                               predicate: AND a rel_volume condition to confirm.
  keltner_below                close < lower Keltner band. Mid is the EMA of
                               typical price (high+low+close)/3. Bands are
                               mid ± Wilder ATR(keltner_len) × atr_mult.
                               Defaults keltner_len=6, atr_mult=1.3. Strict:
                               a close on the band is false. Warm-up is false.
                               Not Bollinger %B / BandWidth and not Donchian.
  keltner_above                close > the Keltner mid (the EMA of typical
                               price), not the upper band. Same knobs. This is
                               the mean-reversion exit. Same length and
                               multiplier cannot be both below the lower band
                               and above the mid.
  pct_b_below_n                Bollinger %B strictly below `threshold` on each
                               of the last `n` closes (default window 20,
                               num_std 2, threshold 0.2, n 3). %B is
                               (close − lower) / (upper − lower) on the
                               population bands. A reading equal to the line
                               breaks the run. Zero band width is false.
                               Not BandWidth and not the parked S1-K6 squeeze.
  pct_b_above                  Bollinger %B strictly above `threshold` on this
                               close (default window 20, num_std 2, threshold
                               0.8). A reading equal to the line is false.
                               Not BandWidth.
  cci_lt                       Lambert CCI(period) strictly below `threshold`
                               (default period 10, threshold −100). CCI =
                               (TP − SMA(TP, period)) / (0.015 × mean |TP −
                               SMA(TP, period)|) on typical price. Strict: a
                               reading equal to the line is false, unlike
                               rsi_lte / willr_lte. A zero mean deviation is
                               false. Not Williams %R and not stochastic %K.

Optional top-level `trail_pct` (percent points, not a fraction): while a
position is open, a close that has retraced that percent from the peak high
(long) or trough low (short) since the fill forces flat. Omit it for no stop.
The public ROC(7) pattern fills 5, meaning a 5% trail. The stop is not a
condition, so it still fires when the entry predicate remains true.

Optional top-level `time_exit_n` (an integer bar count): while a position is
open, after `N` bars have been held — the entry session counting as day 1 —
the position goes flat at the next open. Omit it for no fixed hold. It is
not a condition, so it fires even when the entry predicate remains true.
The S1-K17 CCI chapter is the first user (hold 5). The overnight book
rejects it, the same way it rejects a trail.

Sides are long / flat / short, each an AND or OR of conditions.
Empty side never fires. Priority when several sides fire on the same bar:
  long and short together → flat (conflict);
  else long;
  else short;
  else flat-rule;
  else hold the current side.

A flat exit therefore only acts when the long and short groups are false.
`trail_pct` is applied after that priority: it forces flat only when the
decision would keep the held side (still-true entry, or hold). An opposite
side on the same close still reverses.
Donchian high and low breaks are mutually exclusive for overlapping lookbacks,
so a 20-bar high entry and a 10-bar low exit can share one bar's decision.

Connors Double Seven is long when `close_lowest` (N=7) and `price_gt_ma` window
200 are both true, and flat when `close_highest` is true. There is no trail.
The SMA(200) gate only filters entries: a long already open is held when price
falls through that average, until the N-day high close. A flat tape makes every
close both the min and the max, and the long-over-flat priority then holds.

RSI slope is the same hold rule. `rsi_rising_n` and `rsi_falling_n` are true
only on the bars that complete the streak, so a quiet bar after the streak
holds the open side until the opposite streak, a flat rule, or a trail.
The same period cannot both rise and fall on one bar. Two different periods
can, and that conflict goes flat. The public pattern is long on a 3-bar rise
of RSI(14) and short on a 3-bar fall, with no trail.

Williams %R is a level test, the same shape as `rsi_lte` / `rsi_gte`, on the
negative oscillator. The compares are inclusive: a reading equal to the
threshold is true. The window is the last N highs and lows including today,
so a close on the high is 0 and a close on the low is −100. The public
pattern (StatOasis scout) is long when %R(7) <= −95 and flat when %R(7) >= −5.
The band between those lines holds the open side. A second preset, Williams
%R(14) classic, writes −80 and −20 explicitly. A flat high-low range does not
fire. There is no trail. Donchian still drops today and compares the close
with a prior extreme; %R does not.

Narrow range N is Crabel's high−low rank, not true range and not Williams %R.
`nr_n` is true when today's high minus low equals the minimum high−low of
the last N bars, including today. Ties count, the same inclusive extreme as
`close_lowest`. A zero range is false even when it is that minimum. The
signal is the completed bar; the fill is the next open. There is no
opening-range breakout. The public pattern is long on N=7 and flat when the
close is above the prior bar's high (`donchian_high` window 1). The
StatOasis NR7 notes exit after a fixed number of bars; this book has no
hold-N-bars condition, so that exit is not the preset. There is no trail.
A bar that is both NR7 and a close above yesterday's high still enters,
because long beats flat.

Keltner mean reversion is long when `keltner_below` is true and flat when
`keltner_above` is true. The public pattern uses one length, 6, for both the
EMA of typical price and the Wilder ATR, and ATR multiplier 1.3. There is no
short and no trail. A close between the lower band and the mid (inclusive)
fires neither side, so an open long is held until the close is back above
the mid. The length and multiplier are caller knobs. They are not fitted on
the overnight Top-50 board, and `s1-board-v1` does not include this pattern.
Williams %R, NR7, and Keltner all fill at the next open.

Connors %B is long when close > SMA(200) and `pct_b_below_n` is true, and
flat when `pct_b_above` is true. The public pattern uses Bollinger(20, 2):
%B strictly below 0.2 for 3 consecutive closes, and the exit is %B strictly
above 0.8. The SMA(200) gate only filters entries. An open long is held when
price later closes at or below that average, and it is held while %B is at
or below 0.8, including a close that is already above SMA(5). There is no
short and no trail. The signal is the completed bar and the fill is the next
open. %B is where the close sits in the band. BandWidth is
(upper − lower) / mid, the width itself, and it is not a condition. The parked S1-K6 squeeze (BandWidth at a 120-bar low) is not this pattern and
is not implemented. The overnight Top-50 grid does not include it.

Lambert CCI (S1-K17) is long when `cci_lt` is true — CCI(period) strictly
below the threshold — and flat on `time_exit_n`: a fixed hold of N bars with
the entry session counting as day 1, filled at the next open. The chapter
preset is CCI(10) < −100 with a 5-bar hold. There is no short and no trail,
and no Public preset: the filed source is a sweep range, not one published
rule, and a fixed-hold dip-buy is not labelled an edge. The compare is
strict, so a reading equal to −100 does not fire; RSI and Williams %R stay
inclusive. A zero mean deviation (a flat tape) is undefined and does not
fire. The overnight Top-50 grid does not include this pattern.

`consec_down_n` is not a next-open predicate. It is the overnight book:
each of the last N closes is strictly below the prior close (default N=3).
The book buys that close and sells the next open. It is long-only, has no
flat rule and no trail, and is rejected on any other shape so the fill
cannot be reused by RSI, relative volume, Donchian, Williams %R, NR7,
Keltner, Connors %B, or the other next-open rules. The symbol check (SPY and QQQ,
daily) lives with the backtest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 200 is the chart MA and the Double Seven trend gate (close > SMA(200)).
MA_MENU: tuple[int, ...] = (5, 9, 20, 30, 50, 100, 200, 250)
MA_MENU_SET = set(MA_MENU)

REL_VOLUME_K_DEFAULT = 1.5
REL_VOLUME_WINDOW_DEFAULT = 20
RSI_PERIOD_DEFAULT = 2
RSI_LTE_THRESHOLD_DEFAULT = 5.0
RSI_GTE_THRESHOLD_DEFAULT = 70.0
# Public RSI slope pattern. Period 14 is the chart Wilder RSI, not the
# Connors RSI(2) level test. N is a count of strict steps (3 means
# RSI_t ? RSI_{t-1} ? RSI_{t-2} ? RSI_{t-3}), not a z-score window.
RSI_SLOPE_PERIOD_DEFAULT = 14
RSI_SLOPE_N_DEFAULT = 3
# Public Williams %R pattern (StatOasis scout). Period 7 includes today's
# high, low, and close. Compares are inclusive. −95 is the long line.
# −5 is the flat exit. The classic −80 / −20 lines are a separate preset,
# not these omitted-knob defaults.
WILLR_PERIOD_DEFAULT = 7
WILLR_LTE_THRESHOLD_DEFAULT = -95.0
WILLR_GTE_THRESHOLD_DEFAULT = -5.0
WILLR_THRESHOLD_MIN = -100.0
WILLR_THRESHOLD_MAX = 0.0
# Classic NR7. The rank is high−low, inclusive, including today. Ties count.
# A zero range is excluded. N=4 is NR4 on the same predicate. Not true range.
NR_N_DEFAULT = 7
DONCHIAN_HIGH_DEFAULT = 20
DONCHIAN_LOW_DEFAULT = 10
# Connors Double Seven lookback. Any integer from 1 to 500, so 4–7 can be swept.
CLOSE_EXTREME_N_DEFAULT = 7
ROC_PERIOD_DEFAULT = 7
ROC_GTE_THRESHOLD_DEFAULT = 1.0
ROC_LTE_THRESHOLD_DEFAULT = -1.0
# Public EMA 9/21 pattern. Volume confirm is a separate rel_volume condition
# (the preset uses the existing k=1.5, window=20), not a field on these types.
EMA_FAST_DEFAULT = 9
EMA_SLOW_DEFAULT = 21
# Public Keltner mean-reversion. One length drives the EMA of typical price
# and the Wilder ATR. atr_mult is an ATR multiple, not a standard-deviation
# multiple. Not fitted on the Top-50 board; s1-board-v1 does not use it.
KELTNER_LEN_DEFAULT = 6
KELTNER_ATR_MULT_DEFAULT = 1.3
# Public Connors %B. Bands are Bollinger(20, 2σ): SMA of close ± population
# std. %B = (close − lower) / (upper − lower). The entry streak is strict
# (below 0.2 for 3 closes). The exit is strict (above 0.8). Not BandWidth,
# which is (upper − lower) / mid, and not the parked S1-K6 squeeze.
PCT_B_WINDOW_DEFAULT = 20
PCT_B_NUM_STD_DEFAULT = 2.0
PCT_B_BELOW_THRESHOLD_DEFAULT = 0.2
PCT_B_ABOVE_THRESHOLD_DEFAULT = 0.8
PCT_B_N_DEFAULT = 3
PCT_B_THRESHOLD_MIN = -100.0
PCT_B_THRESHOLD_MAX = 100.0
# Lambert CCI (S1-K17). Typical price (high+low+close)/3, 0.015 constant.
# `cci_lt` is a STRICT compare (<), unlike rsi_lte / willr_lte (inclusive).
# Public lock: period 10, long when CCI(10) < −100 at the close, next-open
# fill, fixed hold 5 bars. The filed sweep ranges (period 5–14, threshold
# −50…−150, hold 3/5/10) stay configurable and are NOT swept. A zero mean
# deviation (a flat tape) is undefined and does not fire.
CCI_PERIOD_DEFAULT = 10
CCI_LT_THRESHOLD_DEFAULT = -100.0
CCI_THRESHOLD_MIN = -10000.0
CCI_THRESHOLD_MAX = 10000.0
# Public overnight book. N counts strict down closes (3 means
# close_t < close_{t-1} < close_{t-2} < close_{t-3}). The fill is not
# the next-open path: buy this close, sell the next open. SPY and QQQ only.
CONSEC_DOWN_N_DEFAULT = 3
OVERNIGHT_BOOK = "overnight"
# Filled by the ROC(7) public pattern. Omitted `trail_pct` means no stop.
K2_TRAIL_PCT_DEFAULT = 5.0
TRAIL_PCT_MAX = 100.0
ROC_THRESHOLD_MIN = -100.0
ROC_THRESHOLD_MAX = 10000.0

_LOOKBACK_MIN = 1
_LOOKBACK_MAX = 500
_RSI_PERIOD_MIN = 1
_RSI_PERIOD_MAX = 250
_K_MAX = 100.0
_ATR_MULT_MAX = 100.0

_WINDOWED = {"price_gt_ma", "price_lt_ma", "ma_slope_gt_0", "ma_slope_lt_0"}
_TYPES = _WINDOWED | {
    "ma_stack",
    "top50_spike",
    "rel_volume",
    "rsi_lte",
    "rsi_gte",
    "rsi_falling_n",
    "rsi_rising_n",
    "willr_lte",
    "willr_gte",
    "nr_n",
    "donchian_high",
    "donchian_low",
    "close_lowest",
    "close_highest",
    "roc_gte",
    "roc_lte",
    "ema_gt_ema",
    "ema_lt_ema",
    "keltner_below",
    "keltner_above",
    "pct_b_below_n",
    "pct_b_above",
    "cci_lt",
    "consec_down_n",
}
_SIDES = ("long", "flat", "short")


def _as_window(value: Any, label: str) -> int:
    try:
        window = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be an integer MA window") from exc
    if isinstance(value, bool) or (isinstance(value, float) and not float(value).is_integer()):
        raise ValueError(f"{label} must be an integer MA window")
    if window not in MA_MENU_SET:
        allowed = ", ".join(str(w) for w in MA_MENU)
        raise ValueError(f"{label} {window} is not in the fixed menu ({allowed})")
    return window


def _as_int_in(value: Any, label: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or isinstance(value, str):
        raise ValueError(f"{label} must be an integer")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{label} must be an integer")
        value = int(value)
    if not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    if value < lo or value > hi:
        raise ValueError(f"{label} must be between {lo} and {hi}")
    return value


def _as_float_in(
    value: Any, label: str, lo: float, hi: float, *, lo_exclusive: bool = False
) -> float:
    if isinstance(value, bool) or isinstance(value, str) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    number = float(value)
    if lo_exclusive:
        ok = lo < number <= hi
        bound = f"greater than {lo} and at most {hi}"
    else:
        ok = lo <= number <= hi
        bound = f"between {lo} and {hi}"
    if not ok:
        raise ValueError(f"{label} must be {bound}")
    return number


def _present(cond: dict[str, Any], key: str, default: Any) -> Any:
    if key not in cond or cond[key] is None:
        return default
    return cond[key]


def validate_rules(rules: Any) -> dict[str, Any]:
    """Return a canonical rule tree or raise ValueError."""
    if not isinstance(rules, dict):
        raise ValueError("rules must be an object with long, flat, and short groups")
    out: dict[str, Any] = {}
    for side in _SIDES:
        group = rules.get(side) or {}
        if not isinstance(group, dict):
            raise ValueError(f"{side} must be an object")
        logic = str(group.get("logic") or "AND").upper()
        if logic not in {"AND", "OR"}:
            raise ValueError(f"{side}.logic must be AND or OR")
        raw_conds = group.get("conditions") or []
        if not isinstance(raw_conds, list):
            raise ValueError(f"{side}.conditions must be a list")
        conds: list[dict[str, Any]] = []
        for i, cond in enumerate(raw_conds):
            if not isinstance(cond, dict):
                raise ValueError(f"{side}.conditions[{i}] must be an object")
            ctype = cond.get("type")
            if ctype not in _TYPES:
                raise ValueError(f"unknown condition type {ctype!r}")
            item: dict[str, Any] = {"type": ctype}
            if ctype in _WINDOWED:
                item["window"] = _as_window(cond.get("window"), f"{side} {ctype} window")
            elif ctype == "ma_stack":
                windows_raw = cond.get("windows")
                if not isinstance(windows_raw, list) or len(windows_raw) < 2:
                    raise ValueError("ma_stack needs at least two windows")
                windows = [
                    _as_window(w, f"ma_stack window[{j}]") for j, w in enumerate(windows_raw)
                ]
                direction = str(cond.get("direction") or "up").lower()
                if direction not in {"up", "down"}:
                    raise ValueError("ma_stack direction must be up or down")
                item["windows"] = windows
                item["direction"] = direction
            elif ctype == "rel_volume":
                item["k"] = _as_float_in(
                    _present(cond, "k", REL_VOLUME_K_DEFAULT),
                    f"{side} rel_volume k",
                    0.0,
                    _K_MAX,
                    lo_exclusive=True,
                )
                item["window"] = _as_int_in(
                    _present(cond, "window", REL_VOLUME_WINDOW_DEFAULT),
                    f"{side} rel_volume window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype in {"rsi_lte", "rsi_gte"}:
                default_threshold = (
                    RSI_LTE_THRESHOLD_DEFAULT if ctype == "rsi_lte" else RSI_GTE_THRESHOLD_DEFAULT
                )
                item["period"] = _as_int_in(
                    _present(cond, "period", RSI_PERIOD_DEFAULT),
                    f"{side} {ctype} period",
                    _RSI_PERIOD_MIN,
                    _RSI_PERIOD_MAX,
                )
                item["threshold"] = _as_float_in(
                    _present(cond, "threshold", default_threshold),
                    f"{side} {ctype} threshold",
                    0.0,
                    100.0,
                )
            elif ctype in {"rsi_falling_n", "rsi_rising_n"}:
                item["period"] = _as_int_in(
                    _present(cond, "period", RSI_SLOPE_PERIOD_DEFAULT),
                    f"{side} {ctype} period",
                    _RSI_PERIOD_MIN,
                    _RSI_PERIOD_MAX,
                )
                item["n"] = _as_int_in(
                    _present(cond, "n", RSI_SLOPE_N_DEFAULT),
                    f"{side} {ctype} n",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype in {"willr_lte", "willr_gte"}:
                default_threshold = (
                    WILLR_LTE_THRESHOLD_DEFAULT
                    if ctype == "willr_lte"
                    else WILLR_GTE_THRESHOLD_DEFAULT
                )
                item["period"] = _as_int_in(
                    _present(cond, "period", WILLR_PERIOD_DEFAULT),
                    f"{side} {ctype} period",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                item["threshold"] = _as_float_in(
                    _present(cond, "threshold", default_threshold),
                    f"{side} {ctype} threshold",
                    WILLR_THRESHOLD_MIN,
                    WILLR_THRESHOLD_MAX,
                )
            elif ctype == "nr_n":
                item["window"] = _as_int_in(
                    _present(cond, "window", NR_N_DEFAULT),
                    f"{side} nr_n window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype == "donchian_high":
                item["window"] = _as_int_in(
                    _present(cond, "window", DONCHIAN_HIGH_DEFAULT),
                    f"{side} donchian_high window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype == "donchian_low":
                item["window"] = _as_int_in(
                    _present(cond, "window", DONCHIAN_LOW_DEFAULT),
                    f"{side} donchian_low window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype in {"close_lowest", "close_highest"}:
                item["window"] = _as_int_in(
                    _present(cond, "window", CLOSE_EXTREME_N_DEFAULT),
                    f"{side} {ctype} window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype in {"roc_gte", "roc_lte"}:
                default_threshold = (
                    ROC_GTE_THRESHOLD_DEFAULT if ctype == "roc_gte" else ROC_LTE_THRESHOLD_DEFAULT
                )
                item["period"] = _as_int_in(
                    _present(cond, "period", ROC_PERIOD_DEFAULT),
                    f"{side} {ctype} period",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                item["threshold"] = _as_float_in(
                    _present(cond, "threshold", default_threshold),
                    f"{side} {ctype} threshold",
                    ROC_THRESHOLD_MIN,
                    ROC_THRESHOLD_MAX,
                )
            elif ctype in {"ema_gt_ema", "ema_lt_ema"}:
                fast = _as_int_in(
                    _present(cond, "fast", EMA_FAST_DEFAULT),
                    f"{side} {ctype} fast",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                slow = _as_int_in(
                    _present(cond, "slow", EMA_SLOW_DEFAULT),
                    f"{side} {ctype} slow",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                if fast == slow:
                    raise ValueError(f"{side} {ctype} fast and slow must be different spans")
                item["fast"] = fast
                item["slow"] = slow
            elif ctype in {"keltner_below", "keltner_above"}:
                item["keltner_len"] = _as_int_in(
                    _present(cond, "keltner_len", KELTNER_LEN_DEFAULT),
                    f"{side} {ctype} keltner_len",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                item["atr_mult"] = _as_float_in(
                    _present(cond, "atr_mult", KELTNER_ATR_MULT_DEFAULT),
                    f"{side} {ctype} atr_mult",
                    0.0,
                    _ATR_MULT_MAX,
                    lo_exclusive=True,
                )
            elif ctype == "pct_b_below_n":
                item["window"] = _as_int_in(
                    _present(cond, "window", PCT_B_WINDOW_DEFAULT),
                    f"{side} pct_b_below_n window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                item["num_std"] = _as_float_in(
                    _present(cond, "num_std", PCT_B_NUM_STD_DEFAULT),
                    f"{side} pct_b_below_n num_std",
                    0.0,
                    _ATR_MULT_MAX,
                    lo_exclusive=True,
                )
                item["threshold"] = _as_float_in(
                    _present(cond, "threshold", PCT_B_BELOW_THRESHOLD_DEFAULT),
                    f"{side} pct_b_below_n threshold",
                    PCT_B_THRESHOLD_MIN,
                    PCT_B_THRESHOLD_MAX,
                )
                item["n"] = _as_int_in(
                    _present(cond, "n", PCT_B_N_DEFAULT),
                    f"{side} pct_b_below_n n",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            elif ctype == "pct_b_above":
                item["window"] = _as_int_in(
                    _present(cond, "window", PCT_B_WINDOW_DEFAULT),
                    f"{side} pct_b_above window",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                item["num_std"] = _as_float_in(
                    _present(cond, "num_std", PCT_B_NUM_STD_DEFAULT),
                    f"{side} pct_b_above num_std",
                    0.0,
                    _ATR_MULT_MAX,
                    lo_exclusive=True,
                )
                item["threshold"] = _as_float_in(
                    _present(cond, "threshold", PCT_B_ABOVE_THRESHOLD_DEFAULT),
                    f"{side} pct_b_above threshold",
                    PCT_B_THRESHOLD_MIN,
                    PCT_B_THRESHOLD_MAX,
                )
            elif ctype == "cci_lt":
                item["period"] = _as_int_in(
                    _present(cond, "period", CCI_PERIOD_DEFAULT),
                    f"{side} cci_lt period",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
                item["threshold"] = _as_float_in(
                    _present(cond, "threshold", CCI_LT_THRESHOLD_DEFAULT),
                    f"{side} cci_lt threshold",
                    CCI_THRESHOLD_MIN,
                    CCI_THRESHOLD_MAX,
                )
            elif ctype == "consec_down_n":
                item["n"] = _as_int_in(
                    _present(cond, "n", CONSEC_DOWN_N_DEFAULT),
                    f"{side} consec_down_n n",
                    _LOOKBACK_MIN,
                    _LOOKBACK_MAX,
                )
            conds.append(item)
        out[side] = {"logic": logic, "conditions": conds}
    trail = _canonical_trail(rules)
    if trail is not None:
        out["trail_pct"] = trail
    time_exit = _canonical_time_exit(rules)
    if time_exit is not None:
        out["time_exit_n"] = time_exit
    book = _canonical_book(rules, out)
    if book is not None:
        out["book"] = book
    return out


def _canonical_trail(rules: dict[str, Any]) -> float | None:
    """Percent-point trail, or None when the stop is off.

    Missing and null both mean off, so older rules stay byte-for-byte canonical.
    """
    if "trail_pct" not in rules or rules["trail_pct"] is None:
        return None
    return _as_float_in(
        rules["trail_pct"],
        "trail_pct",
        0.0,
        TRAIL_PCT_MAX,
        lo_exclusive=True,
    )


def _canonical_time_exit(rules: dict[str, Any]) -> int | None:
    """Fixed-hold bar count, or None when the exit is off.

    Missing and null both mean off, so older rules stay canonical. `N` bars
    are held with the entry session counting as day 1, then the position
    goes flat at the next open. It is a top-level rule, not a condition, so
    it fires even when the entry predicate is still true.
    """
    if "time_exit_n" not in rules or rules["time_exit_n"] is None:
        return None
    return _as_int_in(
        rules["time_exit_n"],
        "time_exit_n",
        _LOOKBACK_MIN,
        _LOOKBACK_MAX,
    )


def _canonical_book(rules: dict[str, Any], out: dict[str, Any]) -> str | None:
    """Overnight book, or None when the strategy stays on the next-open path.

    Missing and null both mean next-open, so older rules stay canonical.
    `consec_down_n` is legal only on this book, and this book is legal only
    as a single long `consec_down_n` with empty flat and short and no trail.
    That keeps the close→next-open fill off every other predicate.
    """
    raw = rules.get("book", None)
    if isinstance(raw, str):
        key = raw.strip().lower()
    else:
        key = None if raw is None else raw
    if key in (None, ""):
        if _uses_consec_down(out):
            raise ValueError(
                "consec_down_n is the overnight book (buy the close, sell the next open, "
                "SPY and QQQ). It does not fill on the next-open path"
            )
        return None
    if key != OVERNIGHT_BOOK:
        raise ValueError("book must be overnight")
    if "trail_pct" in out:
        raise ValueError("overnight book does not take a trail")
    if "time_exit_n" in out:
        raise ValueError("overnight book does not take a time exit")
    long = out["long"]["conditions"]
    if (
        out["long"]["logic"] != "AND"
        or len(long) != 1
        or long[0]["type"] != "consec_down_n"
    ):
        raise ValueError("overnight book is long consec_down_n only")
    if out["flat"]["conditions"] or out["short"]["conditions"]:
        raise ValueError(
            "overnight book exits at the next open, not a flat or short rule"
        )
    return OVERNIGHT_BOOK


def _uses_consec_down(rules: dict[str, Any]) -> bool:
    for side in _SIDES:
        for cond in rules.get(side, {}).get("conditions", []):
            if cond.get("type") == "consec_down_n":
                return True
    return False


def overnight_consec_down_rules(n: int = CONSEC_DOWN_N_DEFAULT) -> dict[str, Any]:
    """Public overnight book before canonicalisation. N=3 is the locked preset."""
    return {
        "book": OVERNIGHT_BOOK,
        "long": {
            "logic": "AND",
            "conditions": [{"type": "consec_down_n", "n": n}],
        },
        "flat": {"logic": "AND", "conditions": []},
        "short": {"logic": "AND", "conditions": []},
    }


def windows_used(rules: dict[str, Any]) -> list[int]:
    """Price-SMA windows. Volume, Donchian, close-extreme, RSI-slope, Williams %R, narrow-range, Keltner, and Bollinger %B lengths are not."""
    found: set[int] = set()
    for side in _SIDES:
        for cond in rules.get(side, {}).get("conditions", []):
            ctype = cond.get("type")
            if ctype in _WINDOWED and "window" in cond:
                found.add(int(cond["window"]))
            if ctype == "ma_stack":
                for w in cond.get("windows") or []:
                    found.add(int(w))
    return sorted(found)


def signal_requirements(rules: dict[str, Any]) -> dict[str, Any]:
    """Series the backtest must build before evaluating `rules`."""
    rsi: set[int] = set()
    rsi_falling: set[tuple[int, int]] = set()
    rsi_rising: set[tuple[int, int]] = set()
    willr: set[int] = set()
    nr: set[int] = set()
    volume: set[int] = set()
    high: set[int] = set()
    low: set[int] = set()
    close_low: set[int] = set()
    close_high: set[int] = set()
    roc: set[int] = set()
    ema: set[int] = set()
    keltner: set[tuple[int, float]] = set()
    pct_b: set[tuple[int, float]] = set()
    pct_b_below: set[tuple[int, float, float, int]] = set()
    cci: set[int] = set()
    consec_down: set[int] = set()
    needs_spike = False
    for side in _SIDES:
        for cond in rules.get(side, {}).get("conditions", []):
            ctype = cond.get("type")
            if ctype in {"rsi_lte", "rsi_gte"}:
                rsi.add(int(cond["period"]))
            elif ctype == "rsi_falling_n":
                rsi_falling.add((int(cond["period"]), int(cond["n"])))
            elif ctype == "rsi_rising_n":
                rsi_rising.add((int(cond["period"]), int(cond["n"])))
            elif ctype in {"willr_lte", "willr_gte"}:
                willr.add(int(cond["period"]))
            elif ctype == "nr_n":
                nr.add(int(cond["window"]))
            elif ctype == "rel_volume":
                volume.add(int(cond["window"]))
            elif ctype == "donchian_high":
                high.add(int(cond["window"]))
            elif ctype == "donchian_low":
                low.add(int(cond["window"]))
            elif ctype == "close_lowest":
                close_low.add(int(cond["window"]))
            elif ctype == "close_highest":
                close_high.add(int(cond["window"]))
            elif ctype in {"roc_gte", "roc_lte"}:
                roc.add(int(cond["period"]))
            elif ctype in {"ema_gt_ema", "ema_lt_ema"}:
                ema.add(int(cond["fast"]))
                ema.add(int(cond["slow"]))
            elif ctype in {"keltner_below", "keltner_above"}:
                keltner.add((int(cond["keltner_len"]), float(cond["atr_mult"])))
            elif ctype == "pct_b_below_n":
                pct_b_below.add(
                    (
                        int(cond["window"]),
                        float(cond["num_std"]),
                        float(cond["threshold"]),
                        int(cond["n"]),
                    )
                )
            elif ctype == "pct_b_above":
                pct_b.add((int(cond["window"]), float(cond["num_std"])))
            elif ctype == "cci_lt":
                cci.add(int(cond["period"]))
            elif ctype == "consec_down_n":
                consec_down.add(int(cond["n"]))
            elif ctype == "top50_spike":
                needs_spike = True
    return {
        "rsi_periods": sorted(rsi),
        "rsi_falling": [[period, n] for period, n in sorted(rsi_falling)],
        "rsi_rising": [[period, n] for period, n in sorted(rsi_rising)],
        "willr_periods": sorted(willr),
        "nr_windows": sorted(nr),
        "volume_windows": sorted(volume),
        "donchian_high_windows": sorted(high),
        "donchian_low_windows": sorted(low),
        "close_low_windows": sorted(close_low),
        "close_high_windows": sorted(close_high),
        "roc_periods": sorted(roc),
        "ema_spans": sorted(ema),
        "keltner": [[length, mult] for length, mult in sorted(keltner)],
        "pct_b": [[window, num_std] for window, num_std in sorted(pct_b)],
        "pct_b_below": [
            [window, num_std, threshold, n]
            for window, num_std, threshold, n in sorted(pct_b_below)
        ],
        "cci_periods": sorted(cci),
        "consec_down": sorted(consec_down),
        "needs_spike": needs_spike,
    }


@dataclass
class SignalView:
    """One bar of inputs for the rule tree. Missing series values are None."""

    close: float
    mas: dict[int, float | None]
    mas_prev: dict[int, float | None]
    spike: bool = False
    volume: float | None = None
    vol_sma: dict[int, float | None] = field(default_factory=dict)
    rsi: dict[int, float | None] = field(default_factory=dict)
    # (period, n) → 1.0 when that Wilder RSI completed an n-step slope run.
    rsi_falling: dict[tuple[int, int], float | None] = field(default_factory=dict)
    rsi_rising: dict[tuple[int, int], float | None] = field(default_factory=dict)
    # period → Williams %R. Missing warm-up and a zero range are None.
    willr: dict[int, float | None] = field(default_factory=dict)
    # Today's high−low. None when the bar has no range (missing, or high < low).
    # Zero is present. `nr_n` rejects it.
    bar_range: float | None = None
    # window → min high−low of the last `window` bars, including today.
    range_min: dict[int, float | None] = field(default_factory=dict)
    prior_high: dict[int, float | None] = field(default_factory=dict)
    prior_low: dict[int, float | None] = field(default_factory=dict)
    close_min: dict[int, float | None] = field(default_factory=dict)
    close_max: dict[int, float | None] = field(default_factory=dict)
    roc: dict[int, float | None] = field(default_factory=dict)
    emas: dict[int, float | None] = field(default_factory=dict)
    # (keltner_len, atr_mult) → lower band, and the EMA of typical price.
    keltner_lower: dict[tuple[int, float], float | None] = field(default_factory=dict)
    keltner_mid: dict[tuple[int, float], float | None] = field(default_factory=dict)
    # (window, num_std) → Bollinger %B. None on warm-up and on a zero width.
    pct_b: dict[tuple[int, float], float | None] = field(default_factory=dict)
    # (window, num_std, threshold, n) → 1.0 when each of the last n %B
    # readings was strictly below threshold. Not a BandWidth flag.
    pct_b_below: dict[tuple[int, float, float, int], float | None] = field(default_factory=dict)
    # period → Lambert CCI. Missing warm-up and a zero mean deviation are None.
    cci: dict[int, float | None] = field(default_factory=dict)
    # n → 1.0 when each of the last n closes was strictly below the prior close.
    consec_down: dict[int, float | None] = field(default_factory=dict)


def condition_true(cond: dict[str, Any], view: SignalView) -> bool:
    ctype = cond["type"]
    if ctype == "top50_spike":
        return bool(view.spike)
    if ctype == "price_gt_ma":
        ma = view.mas.get(cond["window"])
        return ma is not None and view.close > ma
    if ctype == "price_lt_ma":
        ma = view.mas.get(cond["window"])
        return ma is not None and view.close < ma
    if ctype == "ma_slope_gt_0":
        cur = view.mas.get(cond["window"])
        prev = view.mas_prev.get(cond["window"])
        return cur is not None and prev is not None and cur > prev
    if ctype == "ma_slope_lt_0":
        cur = view.mas.get(cond["window"])
        prev = view.mas_prev.get(cond["window"])
        return cur is not None and prev is not None and cur < prev
    if ctype == "ma_stack":
        vals = [view.mas.get(w) for w in cond["windows"]]
        if any(v is None for v in vals):
            return False
        if cond.get("direction", "up") == "down":
            return all(vals[i] < vals[i + 1] for i in range(len(vals) - 1))  # type: ignore[operator]
        return all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))  # type: ignore[operator]
    if ctype == "rel_volume":
        vol = view.volume
        avg = view.vol_sma.get(cond["window"])
        if vol is None or avg is None or avg <= 0:
            return False
        # 1e-6 share absorbs binary dust when k * mean lands on the volume.
        return vol >= float(cond["k"]) * avg - 1e-6
    if ctype in {"rsi_lte", "rsi_gte"}:
        value = view.rsi.get(int(cond["period"]))
        if value is None:
            return False
        if ctype == "rsi_lte":
            return value <= float(cond["threshold"])
        return value >= float(cond["threshold"])
    if ctype in {"rsi_falling_n", "rsi_rising_n"}:
        key = (int(cond["period"]), int(cond["n"]))
        slot = view.rsi_falling if ctype == "rsi_falling_n" else view.rsi_rising
        flag = slot.get(key)
        return flag is not None and flag == 1.0
    if ctype in {"willr_lte", "willr_gte"}:
        value = view.willr.get(int(cond["period"]))
        if value is None:
            return False
        if ctype == "willr_lte":
            return value <= float(cond["threshold"])
        return value >= float(cond["threshold"])
    if ctype == "nr_n":
        return _is_narrow_range(view.bar_range, int(cond["window"]), view.range_min)
    if ctype == "donchian_high":
        level = view.prior_high.get(cond["window"])
        return level is not None and view.close > level
    if ctype == "donchian_low":
        level = view.prior_low.get(cond["window"])
        return level is not None and view.close < level
    if ctype == "close_lowest":
        return _at_extreme(view.close, view.close_min.get(cond["window"]))
    if ctype == "close_highest":
        return _at_extreme(view.close, view.close_max.get(cond["window"]))
    if ctype in {"roc_gte", "roc_lte"}:
        value = view.roc.get(int(cond["period"]))
        if value is None:
            return False
        if ctype == "roc_gte":
            return value >= float(cond["threshold"])
        return value <= float(cond["threshold"])
    if ctype in {"ema_gt_ema", "ema_lt_ema"}:
        fast = view.emas.get(int(cond["fast"]))
        slow = view.emas.get(int(cond["slow"]))
        if fast is None or slow is None:
            return False
        if ctype == "ema_gt_ema":
            return fast > slow
        return fast < slow
    if ctype in {"keltner_below", "keltner_above"}:
        key = (int(cond["keltner_len"]), float(cond["atr_mult"]))
        if ctype == "keltner_below":
            level = view.keltner_lower.get(key)
            # Strict. A close that lands on the lower band is not a break.
            return (
                level is not None
                and _finite(view.close)
                and _finite(level)
                and float(view.close) < float(level)
            )
        level = view.keltner_mid.get(key)
        # Above the mid, not the upper band. Equality holds the open side.
        return (
            level is not None
            and _finite(view.close)
            and _finite(level)
            and float(view.close) > float(level)
        )
    if ctype == "pct_b_below_n":
        key = (
            int(cond["window"]),
            float(cond["num_std"]),
            float(cond["threshold"]),
            int(cond["n"]),
        )
        flag = view.pct_b_below.get(key)
        return flag is not None and flag == 1.0
    if ctype == "pct_b_above":
        value = view.pct_b.get((int(cond["window"]), float(cond["num_std"])))
        if value is None or not _finite(value):
            return False
        # Strict. A %B that lands on the line does not exit.
        return float(value) > float(cond["threshold"])
    if ctype == "cci_lt":
        value = view.cci.get(int(cond["period"]))
        if value is None or not _finite(value):
            return False
        # Strict. A reading equal to the line is false, unlike rsi_lte / willr_lte.
        return float(value) < float(cond["threshold"])
    if ctype == "consec_down_n":
        flag = view.consec_down.get(int(cond["n"]))
        return flag is not None and flag == 1.0
    return False


def updated_extreme(side: str, extreme: float, high: float, low: float) -> float:
    """Peak high (long) or trough low (short), ignoring non-finite prints."""
    if side == "long":
        if _finite(high) and high > extreme:
            return float(high)
        return float(extreme)
    if _finite(low) and low < extreme:
        return float(low)
    return float(extreme)


def trail_triggered(side: str, extreme: float, close: float, trail_pct: float) -> bool:
    """True when `close` has retraced `trail_pct` percent from `extreme`.

    `trail_pct` is percent points (5 means 5%). Longs trigger at or below
    peak × (1 − pct/100). Shorts trigger at or above trough × (1 + pct/100).
    A one-ulp dust band keeps a close that lands on the limit from missing it.
    """
    if not _finite(extreme) or not _finite(close) or extreme <= 0 or trail_pct <= 0:
        return False
    dist = float(trail_pct) / 100.0
    band = 1e-9 * max(1.0, abs(extreme))
    if side == "long":
        return close <= extreme * (1.0 - dist) + band
    if side == "short":
        return close >= extreme * (1.0 + dist) - band
    return False


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and value == value and abs(value) != float("inf")


def _is_narrow_range(
    rng: float | None, window: int, mins: dict[int, float | None]
) -> bool:
    """True when `rng` equals the minimum high−low of the last N bars.

    The level includes today, so a tie counts, the same test as
    `close_lowest`. A zero range is false even when it is that minimum.
    A missing range or a hole in the window is false. High−low, not true
    range.
    """
    if not _finite(rng) or float(rng) <= 0:
        return False
    return _at_extreme(float(rng), mins.get(window))


def _at_extreme(close: float, level: float | None) -> bool:
    """True when `close` is the inclusive window extreme. Ties count.

    The level is the min or max of a window that contains this close, so an
    exact match is the definition. A missing warm-up level is false.
    """
    if level is None or not _finite(close) or not _finite(level):
        return False
    return float(close) == float(level)


def _group_true(group: dict[str, Any], view: SignalView) -> bool:
    conds = group.get("conditions") or []
    if not conds:
        return False
    flags = [condition_true(c, view) for c in conds]
    if group.get("logic") == "OR":
        return any(flags)
    return all(flags)


def target_side(rules: dict[str, Any], view: SignalView, current: str) -> str:
    """Desired side after this bar's close. `current` is held when nothing fires."""
    long_on = _group_true(rules["long"], view)
    short_on = _group_true(rules["short"], view)
    flat_on = _group_true(rules["flat"], view)
    if long_on and short_on:
        return "flat"
    if long_on:
        return "long"
    if short_on:
        return "short"
    if flat_on:
        return "flat"
    return current
