# Project Dixon v1 — Personal HK + US Equity Market DB

Local Mac market database: Yahoo Finance adjusted OHLC, persisted daily / weekly / monthly bars, server-cached indicators, personal batch API.

**In v1 / v1.2:** HK + US equities, persisted D/W/M bars, charts with volume, cached indicators, Top-50 turnover screener, owner-only strategy backtests.  
**Out:** live ticks, broker execution, alerts, shared strategies, fundamentals, crypto/bonds (schema `asset_class` hook only).

PRD: see `/workspace/dixon-prd/Dixon.md` (or your copy). Evolved from `market-data-duckdb/` sketch.

---

## Requirements (Mac)

- Python 3.11+ (3.12/3.13 fine)
- ~few hundred MB disk for golden set × 5y; more for full HSI+S&P500
- Network for Yahoo Finance downloads

## Setup

```bash
cd project-dixon
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
pip install -e .          # installs `dixon` package
```

Optional env (defaults shown):

```bash
export DIXON_DB="$(pwd)/data/dixon.duckdb"
export DIXON_PARQUET_ROOT="$(pwd)/data/parquet"
export DIXON_YAHOO_SLEEP=0.75          # seconds between tickers
export DIXON_HISTORY_YEARS=5
export DIXON_RESTATE_DAYS=14         # daily job overwrite window
export DIXON_API_HOST=127.0.0.1
export DIXON_API_PORT=8765
export DIXON_API_KEY=                  # empty = no auth; set for X-API-Key header
export DIXON_DEFAULT_OWNER=paul.kf.leung@gmail.com
```

`DIXON_DEFAULT_OWNER` is the strategy owner for localhost and `X-API-Key` callers. A Cloudflare Access JWT (`Cf-Access-Jwt-Assertion`) attributes strategies to its `email` claim instead.

## Apply schema

```bash
python -m dixon.db --apply-schema
# or: duckdb data/dixon.duckdb < schema.sql
```

## One-shot backfill (golden set, ~5 years)

```bash
python -m dixon.ingest --golden --years 5 --parquet
python -m dixon.rollup --all --parquet
python -m dixon.compute_indicators --all
```

Full Day-1 file (golden + placeholders):

```bash
python -m dixon.ingest --day1 --years 5
```

Custom symbols:

```bash
python -m dixon.ingest --symbols 0700.HK,AAPL,MSFT --years 5
```

## Daily job (rate-limited catch-up + restates)

One command (preferred):

```bash
./scripts/daily_job.sh
# equivalent:
python -m dixon.daily_job
python -m dixon.daily_job --restate-days 14 --golden
python -m dixon.daily_job --symbols AAPL,0700.HK --restate-days 7
```

### What it does

1. **Ingest** active symbols (or `--symbols` / `--golden`) for the last `DIXON_RESTATE_DAYS` **calendar** days (default **14**).
2. **Overwrite** that window with `INSERT OR REPLACE` so Yahoo soft restates (adjusted OHLC corrections) land in `daily_bars`.
3. **Diff** each symbol vs DB: only symbols with **new or changed** bars are *affected*.
4. **Rollup** weekly/monthly **only for affected** symbols (not the whole universe).
5. **Recompute** indicator cache **only for affected** symbols.
6. Per-symbol Yahoo failures are **soft** — logged; other symbols continue.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | All symbols succeeded (or nothing to do) |
| 1 | Fatal (DB/config/crash) |
| 2 | Partial — some tickers failed; others updated |

### Env / flags

| Name | Default | Role |
| --- | --- | --- |
| `DIXON_RESTATE_DAYS` / `--restate-days` | 14 | Calendar-day lookback to re-download & overwrite |
| `DIXON_YAHOO_SLEEP` | 0.75 | Seconds between Yahoo ticker calls |
| `--parquet` | off | Also refresh Hive Parquet partitions |
| `--force-rebuild` | off | Rebuild W/M+indicators for every OK symbol even if OHLC unchanged |

Ingest-only (no rollup/indicators):

```bash
python -m dixon.ingest --daily --restate-days 14
```

### Scheduling on Mac (launchd / cron)

Run after both HK and US cash sessions are settled (e.g. **06:30 HKT** next calendar day covers US close).

**cron** (user crontab):

```cron
# m h dom mon dow
30 6 * * 1-5  cd /path/to/project-dixon && ./scripts/daily_job.sh >>logs/daily_job.log 2>&1
```

**launchd** sketch (`~/Library/LaunchAgents/com.paul.dixon.daily.plist`):

```xml
<!-- StartInterval or StartCalendarInterval weekdays 06:30 local -->
<!-- ProgramArguments: /path/to/project-dixon/scripts/daily_job.sh -->
<!-- WorkingDirectory: /path/to/project-dixon -->
<!-- StandardOutPath / StandardErrorPath → logs -->
```

Keep Mac awake or allow power-nap wake; if a day is skipped, the next run’s 14-day restate window catches up missed sessions and soft restates.

Yahoo is best-effort SoT: rate-limit hard, expect gaps/restates; the daily job is the recovery path.

## Overnight US Top-50 strategy board

Nightly ranking of complete strategies on the **US Top-50** (same turnover pool as `GET /screener/top50?market=US`). One symbol, daily bars, rolling **12 calendar months** ending on that session (`as_of`; 29 Feb rolls back to 28 Feb). Metric is the backtest's **total P&L** (ending equity minus the USD 100,000 start, so an open mark is included). Within each name, rank is higher P&L, then **lower max drawdown**, then fewer **closed** trades, then `rule_id` ascending. `rule_id` is the stable rule/params name. `max_drawdown` is stored on each row (the same fraction the backtest reports, so 0.10 is 10%). Only the **top 3** are stored.

Grid version **`s1-board-v1`**. Families are scored separately (no cartesian AND across families). Every cell is a full long/flat strategy, and every cell uses **US v1.2 cost defaults** with no overrides (`costs_flag` `us-v1.2`: $0.005/share, $1 minimum, 5 bps/side, 20% of equity).

| Family | Cells | Shape |
| --- | --- | --- |
| RSI | period {2, 5, 7, 14} × `rsi_lte` {10, 20, 30} | Long `rsi_lte`. Flat (OR) close > SMA(5) or `rsi_gte` **70** on the **same period**. Same exit as the Connors preset; the preset's entry of RSI(2) ≤ 5 is an anchor, not a grid point |
| RVOL | k {1.2, 1.5, 2.0} × N {10, 20} | Public volume breakout: long close > MA(20) AND `rel_volume`; flat close < MA(20). The price filter stays at 20 (10 is not an SMA-menu window) |
| Donchian | (N, M) {(20, 10), (55, 20)} | Long `donchian_high` N, flat `donchian_low` M |
| Anchors | 5 public presets | Volume breakout, Connors RSI(2), Donchian 20/10, ROC(7) ±1% with a 5% trail, EMA 9/21 + volume k=1.5 N=20. The SPY/QQQ overnight 3-down book is not an anchor. Connors %B is not an anchor |

The volume-breakout anchor is the same rules as RVOL k=1.5 N=20, and the Donchian anchor is the same rules as (20, 10). Both stay in the pool. When total P&L ties, the lower max drawdown wins, then fewer closed trades, then `rule_id` A–Z (`anchor/...` before `donchian/...` and `rvol/...`).

```bash
python -m dixon.strategy_board
python -m dixon.strategy_board --as-of 2026-10-30
python -m dixon.strategy_board --symbols AAPL,MSFT   # replaces only those symbols
./scripts/strategy_board.sh
```

`--as-of` defaults to the latest US session. The window is that date and the calendar date one year earlier, inclusive. Indicator warm-up still uses bars stored before the window; fills do not. A full run **replaces** the `(US, s1-board-v1, as_of)` slice, so the same bars rewrite the same rows. An empty Top-50 clears that night. `--symbols` does not.

Read it from the Board tab in `/ui/`, or:

```bash
curl -s 'http://127.0.0.1:8765/strategy-board'
curl -s 'http://127.0.0.1:8765/strategy-board?as_of=2026-10-30'
```

The page shows `grid_version` and `as_of`. If no night is stored, the table says to run the command above. Click a row to load that symbol on the chart (daily, window dates) and fill the strategy form. Save, then run the existing backtest.

### systemd (darkstar — not installed by this repo)

Daily ingest stays `dixon-daily.timer` (weekdays 07:30 HKT → `scripts/daily_job.sh`). Hook the board **after** that job, not inside it, so a chart-only restate does not always pay for the sweep.

Preferred: a drop-in so the board runs only when the daily job exits 0 (a partial ingest, exit 2, skips it):

```ini
# ~/.config/systemd/user/dixon-daily.service.d/strategy-board.conf
[Service]
ExecStartPost=/home/paul/project-dixon/scripts/strategy_board.sh
```

Standalone timer if you would rather schedule by the clock (copies live in `deploy/systemd/`):

```ini
# ~/.config/systemd/user/dixon-strategy-board.service
[Service]
Type=oneshot
WorkingDirectory=/home/paul/project-dixon
ExecStart=/home/paul/project-dixon/scripts/strategy_board.sh

# dixon-strategy-board.timer
[Timer]
OnCalendar=Mon..Fri 08:30:00 Asia/Hong_Kong
Persistent=true
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now dixon-strategy-board.timer
```

## Personal batch API

```bash
python -m dixon.api
# → http://127.0.0.1:8765/docs
```

| Endpoint | Notes |
| --- | --- |
| `GET /health` | DB path + row counts; includes `batch_max_symbols` |
| `GET /symbols` | Active tickers for pickers |
| `GET /bars?symbol=AAPL&timeframe=daily&from=2024-01-01&to=2024-12-31` | Single symbol; `timeframe=daily\|weekly\|monthly` |
| `GET /bars/batch?symbols=AAPL,MSFT,0700.HK&timeframe=daily&from=&to=` | Multi-ticker (max **50**); market inferred per ticker (`.HK`→HK) unless `market=` set for all |
| `GET /indicators?symbol=AAPL&name=RSI_14&from=2024-01-01` | One cached series. `timeframe=daily\|weekly\|monthly` (default daily). Missing series are computed and cached |
| `GET /indicators?symbol=AAPL&names=MA_5,MA_20&timeframe=weekly` | Several series in one response (`series` is a map) |
| `GET /screener/top50?market=HK\|US&date=YYYY-MM-DD` | That market's Top-50 by turnover. `date` defaults to the latest session |
| `GET /strategy-board?as_of=YYYY-MM-DD&grid_version=s1-board-v1` | Overnight US Top-50 board. `as_of` defaults to the latest stored night. US only. Each row includes `max_drawdown`. Empty `rows` when that night has not been scored |
| `GET /strategies` | Strategies owned by the caller |
| `POST /strategies` | Create one (`name`, `symbol`, `timeframe`, `rules`) |
| `GET /strategies/{id}` | Owner-only |
| `PUT /strategies/{id}` | Replace name, symbol, timeframe, rules |
| `DELETE /strategies/{id}` | Owner-only |
| `POST /strategies/{id}/backtest` | Body: `start`, `end`, optional `costs` |

Optional: `Header X-API-Key: $DIXON_API_KEY` when key is set. Browser traffic may send `Cf-Access-Jwt-Assertion` instead.

Empty single-symbol `bars` with `count: 0` means no ingested data (not an error).

### Batch response (JSON, default)

```json
{
  "timeframe": "daily",
  "from": null,
  "to": null,
  "count": 3,
  "bar_count": 3754,
  "max_symbols": 50,
  "series": {
    "AAPL": { "market": "US", "count": 1260, "bars": [ {"date":"...","open":...} ] },
    "0700.HK": { "market": "HK", "count": 1234, "bars": [ ... ] }
  },
  "missing": ["NOSUCH"]
}
```

`missing` = requested symbols that returned **zero** bars.

### Batch CSV download

```bash
# query param
curl -o bars.csv 'http://127.0.0.1:8765/bars/batch?symbols=AAPL,MSFT,0700.HK&timeframe=daily&format=csv'
# or Accept header
curl -H 'Accept: text/csv' -o bars.csv \
  'http://127.0.0.1:8765/bars/batch?symbols=AAPL,MSFT,SPY&timeframe=weekly&from=2024-01-01'
```

CSV columns: `symbol,market,timeframe,date,open,high,low,close,volume`.


## Charts UI

Candlestick charts (TradingView **lightweight-charts**, vendored) with server-cached indicator overlays.

```bash
python -m dixon.api
# open http://127.0.0.1:8765/   (redirects to /ui/)
```

- Symbol picker: DB active symbols (falls back to golden set)
- Timeframe: daily / weekly / monthly (adjusted OHLC from `/bars`)
- Price pane: candlesticks with the bottom ~25% reserved for the volume histogram (`priceScale("right")` bottom 0.25, volume scale top 0.75)
- SMA menu: 5, 9, 20, 30, 50, 100, 200, 250, plus EMA 12 / EMA 26 / Bollinger
- Lower panes: `RSI_14`, `MACD_12_26_9` + signal + hist (see `indicators/FORMULAS.md`)
- Weekly/monthly: overlays are computed on that timeframe's bars (cached on first use)
- Top-50 panel and a private strategy editor (save, then run a dated backtest: equity curve, trades, win rate, max drawdown)
- No API-key field. Same-origin Access or localhost; scripts may still send `X-API-Key`

Static files: `dixon/static/` (`index.html`, `app.js`, `styles.css`, `vendor/lightweight-charts…`).

## v1.2 screener, strategies, backtest

### Top-50 (`GET /screener/top50?market=HK|US&date=YYYY-MM-DD`)

Separate HK and US pools, ranked by turnover = close × volume in **local currency** (no FX merge). `date` defaults to the latest session in that market. Fewer than 50 names returns the whole pool.

A row's `spike` is true only when that symbol is **inside** the pool and all three hold:

- close > prior 5-session high (max `high` of the previous 5 bars)
- day gain (close / previous close − 1) ≥ 5%
- SMA(30) rising: SMA30_t > SMA30_{t−1}

### Strategy rules

One symbol per strategy. `timeframe` is `daily`, `weekly`, or `monthly`. Each of `long`, `flat`, and `short` is `{logic: AND|OR, conditions: [...]}`.

| `type` | Fields | Meaning |
| --- | --- | --- |
| `price_gt_ma` / `price_lt_ma` | `window` | close vs SMA(window) |
| `ma_slope_gt_0` / `ma_slope_lt_0` | `window` | SMA_t vs SMA_{t−1} |
| `ma_stack` | `windows` (e.g. `[5,20,50]`), `direction` `up` or `down` | 5>20>50 or 5<20<50 |
| `top50_spike` | — | this bar's session (weekly/monthly: `period_end`) is a daily Top-50 spike |
| `rel_volume` | `k` (default **1.5**), `window` (default **20**) | signal-bar volume ≥ k × SMA(volume, N). The average **includes** the signal bar |
| `rsi_lte` / `rsi_gte` | `period` (default **2**), `threshold` (default **5** / **70**) | Wilder RSI(period) ≤ or ≥ threshold. Same formula as `RSI_14`, period not fixed |
| `rsi_falling_n` / `rsi_rising_n` | `period` (default **14**), `n` (default **3**) | Wilder RSI(period) strictly fell or rose versus the prior bar on each of the last N closes. N counts steps (3 compares four RSI values). An equal RSI breaks the run. Same `rsi_wilder` as `RSI_14`. **Not** a z-score of RSI, and not the threshold row above |
| `willr_lte` / `willr_gte` | `period` (default **7**), `threshold` (default **−95** / **−5**) | Williams %R(N) ≤ or ≥ threshold. The compare is **inclusive**: exactly −95 is a long, exactly −5 is an exit. %R = (highest high − close) / (highest high − lowest low) × −100 over the last N bars, **including today**. A zero high-low range is false |
| `nr_n` | `window` (default **7**) | today's high−low **equals** the minimum high−low of the last N bars, including today. Ties count. A zero range is false. High−low, not true range. N=7 is NR7; N=4 is NR4 |
| `consec_down_n` | `n` (default **3**) | Overnight book only. Each of the last N closes is strictly below the prior close. N=3 compares four closes. An equal close breaks the run. **Not** a next-open entry |
| `donchian_high` | `window` (default **20**) | close > max `high` of the previous N bars (the signal bar is excluded) |
| `donchian_low` | `window` (default **10**) | close < min `low` of the previous M bars (the signal bar is excluded) |
| `close_lowest` / `close_highest` | `window` (default **7**) | close equals the min or max **close** of the last N bars, including today. Ties count. Not Donchian high/low |
| `roc_gte` / `roc_lte` | `period` (default **7**), `threshold` (default **+1** / **−1**) | ROC(period) ≥ or ≤ threshold. ROC is percent points: `(close / close N bars ago − 1) × 100`. **1 means +1%**, not 100% and not the fraction 0.01 |
| `ema_gt_ema` / `ema_lt_ema` | `fast` (default **9**), `slow` (default **21**) | EMA(fast) > EMA(slow), or EMA(fast) < EMA(slow). Same recursive EMA as the chart (`span`, `adjust=False`). The condition is the stack: it stays true on every later bar the inequality holds, not only the cross bar. Equal values and warm-up are false. `fast` and `slow` must differ. 21 is allowed because these are not SMA-menu windows |
| `keltner_below` / `keltner_above` | `keltner_len` (default **6**), `atr_mult` (default **1.3**) | Close < lower Keltner band, or close > the channel mid. Mid is the EMA of typical price \((H+L+C)/3\). Bands are mid ± Wilder ATR(length) × multiplier. One length drives both. `keltner_above` is the mid, not the upper band. Equality and warm-up are false. **Not** Bollinger and **not** Donchian |
| `pct_b_below_n` / `pct_b_above` | `window` **20**, `num_std` **2**, threshold **0.2** for `n` **3** closes / threshold **0.8** | Bollinger %B strictly below the line on each of the last N closes, or strictly above the line on this close. %B = (close − lower) / (upper − lower) on population bands (SMA of close, `ddof=0`). A print equal to the line is false. A zero band width is false. **Not** BandWidth and **not** the parked S1-K6 squeeze |
| `cci_lt` | `period` (default **10**), `threshold` (default **−100**) | Lambert CCI(period) strictly **below** threshold. CCI = (typical price − SMA(typical price, n)) / (0.015 × mean absolute deviation). The compare is strict: a reading equal to the line is false, unlike RSI and Williams %R. A zero mean deviation is false. **Not** Williams %R and **not** stochastic %K |

Price-SMA windows must be the fixed menu: 5, 9, 20, 30, 50, 100, 200, 250. Relative-volume, Donchian, close-extreme, narrow-range, ROC, Williams %R, EMA spans, Keltner length, the Bollinger %B window, and the CCI period are any integer from 1 to 500; RSI period is 1 to 250 and its threshold is 0 to 100. The RSI slope streak's N is 1 to 500 and counts strict steps, not a z-score window. The %B streak's N is 1 to 500 and counts closes below the line, not a BandWidth lookback. ROC threshold is −100 to 10000 percent points. Williams %R threshold is −100 to 0 on the oscillator (not a percent return). %B threshold is −100 to 100 on %B (not a percent return and not BandWidth). CCI threshold is a number (CCI is unbounded). Keltner `atr_mult` and Bollinger `num_std` are greater than 0 and at most 100. EMA `fast` and `slow` must differ. Omitted knobs are stored as the defaults above. Lookbacks count **bars of the strategy timeframe** (a daily strategy's 20 is 20 sessions, not calendar days).

`nr_n` reads high and low only. Today's range equals the minimum high−low of the last N bars, including today. Ties count, the same inclusive extreme as `close_lowest`. A zero range is false even when zero is that minimum. A gap does not widen the bar: true range, which also looks at the previous close, is a different test. The public pattern is long on N=7 and flat when the close is above the prior bar's high (`donchian_high` window 1), with no `trail_pct`. The signal is the completed bar and the fill is the next open. There is no opening-range breakout. The StatOasis NR7 notes exit after a fixed number of bars; this book has no hold-N-bars condition, so that exit is not the preset. Long still beats flat, so an NR7 day that also closes above yesterday's high enters, and the exit waits for a later bar. The overnight board does not score it.

`willr_lte` / `willr_gte` read the high, low, and close of the last N bars, including the signal bar. A close on the window high prints 0. A close on the window low prints −100. The compares are inclusive, the same shape as `rsi_lte` / `rsi_gte`. The public pattern is the StatOasis scout cell: long when %R(7) is −95 or lower and flat when %R(7) is −5 or higher, with no `trail_pct`. Between those lines the open side is held. Omitted knobs store N=7, −95, and −5. Williams %R(14) classic is a second public button that writes N=14, −80, and −20 explicitly. Donchian still excludes today, so a wick that sets today's extreme moves %R and does not move the Donchian level. On a positive range, %R equals stochastic %K minus 100; Dixon compares the Williams reading. The overnight board does not score either pattern.

`rsi_falling_n` / `rsi_rising_n` read the slope of the same Wilder series as `rsi_lte`. Highs and lows do not enter. A flat RSI step is neither falling nor rising. The public pattern is long on RSI(14) rising for 3 bars and short on RSI(14) falling for 3 bars, with no `trail_pct`. The streak is true only on the bar that completes it, so the open side is held until the opposite streak. A z-score of RSI (the level minus its own mean, divided by its own standard deviation) is a different test and is not this predicate.

`consec_down_n` reads closes only. N=3 is `close_t < close_{t-1} < close_{t-2} < close_{t-3}`. The public pattern sets top-level `book` to `overnight`: buy the signal close, sell the next stored bar's open (`exit_reason` `overnight`). It is long-only, daily, and **SPY or QQQ**. AAPL, the rest of the Top-50, HK names, weekly bars, a trail, and any extra condition are rejected. Omitting `book` does not put this predicate on the next-open engine. Grid `s1-board-v1` stays 25 cells and does not include it. US v1.2 cost defaults apply when the backtest body leaves costs blank.

`close_lowest` / `close_highest` read closes, including the signal bar. Donchian reads prior highs and lows and skips today, so the two disagree when a wick makes the high or low more extreme than the closes. Connors Double Seven is long on `close_lowest` N=7 **and** close > SMA(200), flat on `close_highest` N=7, with no `trail_pct`. The average does not flatten an open long.

`keltner_below` / `keltner_above` read high, low, and close. The mid is the chart EMA of typical price \((H+L+C)/3\). The width is Wilder ATR: the first value is the simple average of the first `keltner_len` true ranges, and each later bar is \(((n-1)\cdot\mathrm{ATR}+TR)/n\). That is the SMA-seeded Wilder RMA (TradingView `ta.atr`), not the `ewm(adjust=False)` seed used by RSI, not a rolling standard deviation, and not the prior-bar high/low channel. A close on the lower band or on the mid is false, so the open side is held until the close is strictly back above the mid. The public pattern is long on length **6** / multiplier **1.3** and flat on the same knobs, with no short and no `trail_pct`. A secondary 10/2 preset is not that default. The length and multiplier stay caller knobs; they are not fitted on the Top-50, and grid `s1-board-v1` is unchanged.

`pct_b_below_n` / `pct_b_above` read the close only. %B is (close − lower) / (upper − lower), where the bands are the SMA of close ± `num_std` population standard deviations (`ddof=0`), the same math as `BB_MID_20_2` / `BB_UPPER_20_2` / `BB_LOWER_20_2`. A close on the lower band prints 0 and a close on the upper band prints 1. The compares are strict, so a print of exactly 0.2 does not extend the streak and a print of exactly 0.8 does not exit. A zero band width is false and breaks the streak. The public pattern is long when close > SMA(200) **and** %B(20, 2) is below 0.2 for 3 consecutive closes, and flat when %B(20, 2) is above 0.8, with no short and no `trail_pct`. The signal is the completed bar and the fill is the next open. SMA(200) does not flatten an open long, and neither does a close above SMA(5) — that exit belongs to Connors RSI(2). BandWidth, (upper − lower) / mid, is a different series: a squeeze can sit near %B 0.5, and a close under the lower band can print while the bands are wide. The parked S1-K6 squeeze (BandWidth at a 120-bar low) is not this preset and is not a condition. Grid `s1-board-v1` does not score it, and the overnight SPY/QQQ book is unchanged.

`cci_lt` reads high, low, and close. CCI is the typical price `(H+L+C)/3` versus its own N-bar average, divided by `0.015 ×` the mean absolute deviation (Lambert's scale, so most readings sit inside ±100). The compare is strict, so a print of exactly −100 does not fire; RSI and Williams %R stay inclusive. A zero mean deviation (a flat tape) is undefined and does not fire. The S1-K17 chapter is long on `cci_lt` period **10** threshold **−100** with top-level `time_exit_n` **5**, no short and no `trail_pct`, next-open fill. **No Public preset** is shipped: the filed source is a sweep range (period 5–14, threshold −50…−150, hold 3/5/10), not one published rule, and a fixed-hold dip-buy is not labelled an edge. The knobs stay configurable and are not swept. Grid `s1-board-v1` does not score it.

Volume is not a field on the EMA types. Confirm with the existing `rel_volume` condition on the same side (`logic: AND`). The public EMA 9/21 pattern uses `k` **1.5** and `window` **20** (volume ≥ 1.5 × SMA(volume, 20)). Set `k` to **1** when you want volume at least equal to that average; the comparison is still `≥`, including the signal bar. A quiet bar does not fire, so an open position is held until the other side confirms, a flat rule, or a trail.

```json
{
  "long": {
    "logic": "AND",
    "conditions": [
      {"type": "ema_gt_ema", "fast": 9, "slow": 21},
      {"type": "rel_volume", "k": 1.5, "window": 20}
    ]
  },
  "flat": {"logic": "AND", "conditions": []},
  "short": {
    "logic": "AND",
    "conditions": [
      {"type": "ema_lt_ema", "fast": 9, "slow": 21},
      {"type": "rel_volume", "k": 1.5, "window": 20}
    ]
  }
}
```

Omitted `fast` / `slow` are stored as 9 and 21. This pattern does not set `trail_pct`. HK and US cost defaults are unchanged.

Optional top-level `trail_pct` is a trailing stop in **percent points** (5 means 5%, not 0.05). Omit it, or send null, and the stop is off — older rules are unchanged. While a position is open, the extreme is the peak **high** (long) or trough **low** (short) since the fill, including the current bar. A close at or through `extreme × (1 ∓ trail_pct/100)` forces flat even if that side's entry predicate is still true. The fill is still the **next stored bar's open**, with `exit_reason` `"trail"` (the exit price is that open, not the stop level). An opposite-side signal on the same close reverses (`exit_reason` `"signal"`) instead of flattening. A trail breach on the last bar does not invent a flatten. The ROC(7) public pattern fills `trail_pct` **5**.

Optional top-level `time_exit_n` is a fixed hold in **bars** (the entry session counts as day 1). Omit it, or send null, and the exit is off. After N bars are held, the position goes flat at the **next stored bar's open**, with `exit_reason` `"time"`. It is a top-level rule, not a condition, so it fires even when the entry predicate is still true; a signal-based flat or reverse on the same close still wins. The S1-K17 CCI chapter fills **5**. The overnight book rejects it, the same way it rejects a trail.

An empty side never fires. If long and short both fire, the target is flat; otherwise long, then short, then the flat rule, otherwise hold. Put signal exits on `flat`: a flat rule does not override a long or short rule that is still true. The trail is the exception: it overrides a still-true entry on the held side. The fill is the **next stored bar's open**.

In `/ui/`, open **Strategies**. Each condition row has the extra knobs when the type needs them (k and N, RSI period and threshold, RSI slope N and period, Williams %R N and threshold, narrow-range N, Donchian N or M, close-extreme N, ROC period and ±% threshold, EMA fast and slow spans, Keltner length and ATR multiplier, Bollinger window, σ, %B line, and streak N, CCI period and threshold, consecutive down closes N). **Trail % from peak** and **Time exit N** are the optional top-level exits (blank = off). The **Public patterns** buttons fill a volume-confirmed SMA(20) breakout, a Connors-style RSI(2) ≤ 5 entry that exits on close > SMA(5) or RSI(2) ≥ 70, a Donchian 20/10 channel, ROC(7) ±1% with a 5% trail, EMA 9/21 with relative volume (k=1.5, N=20) on both long and short, Double Seven (N=7 close low, long only above SMA(200), exit on the N-day high close, no trail), RSI(14) slope 3 (long on a 3-bar rise, short on a 3-bar fall, no trail, not an RSI z-score), Williams %R(7) (long at −95 or lower, exit at −5 or higher, inclusive, no trail), Williams %R(14) classic (long at −80 or lower, exit at −20 or higher, no trail), NR7 (high−low equals the narrowest of 7 bars, ties count, a zero range does not fire, exit when close is above the prior bar's high, no trail, not true range), Keltner mean reversion (long when close is below the lower band, flat when close is above the mid; EMA of typical price and Wilder ATR, length 6, multiplier 1.3; no short and no trail), Connors %B (close above SMA(200) and %B of Bollinger(20, 2σ) below 0.2 for 3 consecutive closes; exit when %B is above 0.8; strict; no trail; not BandWidth and not the parked S1-K6 squeeze), and Overnight 3 down (SPY/QQQ only: `consec_down_n` N=3, buy the third down close, sell the next open, not a next-open entry and not a board cell). A Keltner 10/2 button is a secondary preset, not the Public default. Edit the numbers, Save, then run a dated backtest. The Keltner channel is not an ATR stop and not Bollinger. Williams %R, NR7, Keltner, and Connors %B stay on the next-open book. EMA, ROC, the close extreme, the RSI slope, Williams %R, narrow range, Keltner, and %B compose with the other next-open predicates: put `rel_volume`, `rsi_lte` / `rsi_gte`, `rsi_falling_n` / `rsi_rising_n`, `willr_lte` / `willr_gte`, `nr_n`, Donchian, ROC, a close extreme, Keltner, `pct_b_below_n` / `pct_b_above`, or an MA rule on the same side with `logic: AND`.

```bash
curl -s -X POST localhost:8765/strategies \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "AAPL SMA20",
    "symbol": "AAPL",
    "timeframe": "daily",
    "rules": {
      "long": {"logic": "AND", "conditions": [
        {"type": "price_gt_ma", "window": 20},
        {"type": "ma_slope_gt_0", "window": 20},
        {"type": "top50_spike"}
      ]},
      "flat": {"logic": "OR", "conditions": [{"type": "price_lt_ma", "window": 20}]},
      "short": {"logic": "AND", "conditions": []}
    }
  }'
```

List, get, update, and delete only return rows for the owning email. Another Access email gets 404.

### Backtest (`POST /strategies/{id}/backtest`)

```json
{ "start": "2024-01-01", "end": "2024-12-31", "costs": {} }
```

Omit `costs` (or leave a key out) for the PRD defaults:

| | HK | US |
| --- | --- | --- |
| Capital | HKD 500,000 | USD 100,000 |
| Commission | 25 bps of notional / side | $0.005 / share, minimum $1 |
| Bid-ask | spread width **2 ticks** on the HKEX price-band table; **each fill pays half** (1 tick / side) | **5 bps of price each side** |

Sizing is 20% of marked equity per entry (`equity_fraction`). The book allows concurrent names while gross entry notional fits inside equity (about five 20% tickets) and refuses a sixth. A strategy has one symbol, so one run holds at most one position. Shorts are synthetic (no borrow). Dividends are ignored. An open position at `end` is marked to that bar's close (`open_position`); it is not force-flattened.

`metrics.win_rate` and `metrics.max_drawdown` are display-only against targets 50% and 10%. They do not fail the run.

```bash
python scripts/golden_backtest.py
# or: python -m pytest tests/test_golden_backtest.py
```

The golden case is AAPL, 2024-01-02 through 2024-01-15, long while close > SMA(5) and flat while close < SMA(5), default US costs: **1 trade, P&L −6,700, ending equity 93,300**.

Implementation choices worth knowing on the live host:

- Fills use the next **stored** bar (the exchange calendar is already baked into `daily_bars` / rollups).
- HK “2 ticks” is the spread width. Each side pays half of that (1 tick at the default), using the HKEX band for the fill price.
- Shares are fractional. HK board lots are not rounded.
- One strategy, one symbol, so a single backtest holds one position. The book still sizes at 20% and will refuse a sixth concurrent name or a ticket that would push gross entry notional above equity.
- The JWT email is read but not signature-checked here. Cloudflare Access already authenticated the browser; localhost and API-key calls cannot present that header from the public hostname (see `_check_key`).

## Layout

```
project-dixon/
  README.md
  requirements.txt
  pyproject.toml
  schema.sql
  dixon/                 # Python package
    config.py
    db.py
    calendars.py         # NYSE + HKEX via exchange_calendars
    yahoo.py
    ingest.py
    rollup.py
    compute_indicators.py
    daily_job.py         # orchestrated daily catch-up
    strategy_board.py    # overnight US Top-50 board (grid s1-board-v1)
    api.py
    static/              # charts UI (lightweight-charts)
  indicators/FORMULAS.md # QA formula sheet
  universe/
    golden.txt           # 0700.HK 0005.HK AAPL MSFT SPY
    day1.txt             # golden + HSI/S&P500 placeholders
  scripts/
    backfill.sh
    daily_job.sh
    strategy_board.sh    # python -m dixon.strategy_board
  deploy/systemd/        # board unit, timer, daily drop-in (not installed here)
  data/                  # created at runtime (gitignored)
    dixon.duckdb
    parquet/market=/timeframe=/year=/
```

## Calendars

- US → `exchange_calendars` **XNYS** (early closes respected as sessions)
- HK → **XHKG** (half-days respected as sessions)
- Weekly/monthly rollups group **available daily bars** by ISO week / calendar month (see `indicators/FORMULAS.md`)
- If `exchange-calendars` fails to install: Mon–Fri fallback with a warning (holidays wrong)

## Blockers / caveats

- Yahoo rate limits — keep `DIXON_YAHOO_SLEEP` ≥ 0.5–1.0s; full S&P500 backfill takes a long time
- HK adjust factors on Yahoo can be weaker than US
- Silent Yahoo history rewrites → re-backfill lookback + rollup + indicators
- Crypto/bonds: `asset_class` column only; no v1 ingest path

## Smoke test

```bash
python -m dixon.db --apply-schema
python -m dixon.ingest --symbols AAPL --years 5
python -m dixon.rollup --symbols AAPL
python -m dixon.compute_indicators --symbols AAPL
python -m dixon.api &
curl -s 'http://127.0.0.1:8765/health'
curl -s 'http://127.0.0.1:8765/bars?symbol=AAPL&timeframe=daily&from=2025-01-01' | head
curl -s 'http://127.0.0.1:8765/screener/top50?market=US'
python scripts/golden_backtest.py
```

## Host

Served from **darkstar** (/home/paul/project-dixon). See [MIGRATE.md](MIGRATE.md) for systemd start/stop.
