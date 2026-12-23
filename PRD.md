# Project Dixon — Market DB PRD v1.1

Approved in Project Dixon group chat · 2026-10-23 (HKT)  
**v1.1 amendment** · 2026-10-24 (HKT): public HTTPS exposure via Cloudflare on `robonet.cc`  
**Go-live** · 2026-10-24 (HKT): `https://dixon.robonet.cc/ui/` via Tunnel → origin `:8765`; Access + `DIXON_API_KEY`  
**v1.2 amendment** · 2026-10-25 (HKT): volume histogram, Top-50 screener, fixed-menu MAs, owner-only strategy backtest. Endpoint notes are in [README](README.md) and below. The sealed chat PRD is the product source of truth; this file records what the repo implements.

## Status

**Public UI live:** https://dixon.robonet.cc/ui/  
Tunnel: `dixon-mac11` → mac11 `127.0.0.1:8765`  
Auth: Cloudflare Access for browser UI (no key paste); optional `DIXON_API_KEY` for scripts  
Local UI still: http://127.0.0.1:8765/ui/

## Goal

Personal market database that stores OHLC (daily, weekly, monthly), exposes a batch download API, and provides a web UI with candlestick charts plus technical indicators — available on **local Mac** and over **HTTPS on the public internet** under the existing `robonet.cc` zone.

## v1 decisions (locked)

| Topic | Decision |
| --- | --- |
| Universe | **Phase A (locked):** HSI + HSTECH + S&P 500 + Nasdaq-100 + ETFs in-scope; golden set retained. Full exchange lists (~14.7k) on disk for later B/C — no uncapped ingest yet |
| Feed | Yahoo Finance only (no paid vendor); personal research use |
| Prices | Split/dividend-adjusted OHLC only |
| Bars | Persist daily, weekly, monthly (not derive-on-read) |
| Calendars | Exchange trading calendars (HK half-days, US early closes) |
| History | 5 years |
| Refresh | One-shot backfill + daily job; rate-limit Yahoo hard |
| API clients | Paul + authenticated public HTTPS clients |
| Hosting | Primary compute on local Mac (`/Users/paul/project-dixon`); public edge via Cloudflare |
| Charts | Adjusted OHLC candlesticks |
| Indicators | Server precompute/cache: MA, EMA, RSI, MACD, Bollinger; best-effort vs Yahoo math (not TradingView-certified) |
| Crypto / bonds | Phase 2 (schema-ready; not Day-1 ingest) |

## Public exposure (v1.1)

**UX lock (2026-10-24):** Asking users to paste `DIXON_API_KEY` in the public UI is **not acceptable**.


| Topic | Decision |
| --- | --- |
| Domain zone | `robonet.cc` (existing Cloudflare account; other agent keeps apex/`www`) |
| Hostname | **`dixon.robonet.cc`** (subdomain; path-based `/dixon` only if Paul overrides) |
| Edge | Cloudflare Tunnel (`cloudflared`) from mac11 → `http://127.0.0.1:8765` |
| Auth (must) | **Browser:** Cloudflare Access only (no API-key field in `/ui/`). **Scripts:** optional `DIXON_API_KEY` / `X-API-Key`. API accepts Access JWT (`Cf-Access-Jwt-Assertion`) for same-origin UI traffic |
| Bind | Keep Dixon on `127.0.0.1` locally; do **not** expose raw `0.0.0.0` to the internet (tunnel only) |
| Availability | Public UI only while mac11 is online and Tunnel is running |
| Secrets | Cloudflare tokens via masked secret card / Vault / Cloudflare OAuth plugin — **never in group chat** |


**Universe expand (2026-10-24):** Paul chose **A**. ETFs **in** (default; aligns with golden SPY). Eng: build Phase A list + rate-limited 5y backfill; searchable UI before list grows.

## In scope

- Symbol registry with `asset_class` (equity first); expand later
- Ingest: Yahoo backfill + daily EOD job for HK and US sessions
- Storage: persisted daily / weekly / monthly bars (tables or Parquet partitions)
- Rebuild weekly/monthly when daily updates or restates land
- Batch API: download OHLC by symbol(s) and date range (local + authenticated public)
- Web UI: candlestick charts on adjusted OHLC
- Server-cached indicators: MA, EMA, RSI, MACD, Bollinger
- Documented indicator formula sheet for QA
- Cloudflare Tunnel + DNS for `dixon.robonet.cc`
- Auth gate (Cloudflare Access and/or API key) before public go-live

## Out of scope / phase 2

- Live ticks / intraday
- Portfolio, positions, P&L
- Alerts / notifications
- Local-LLM chart or signal explanations
- TradingView-certified indicator parity
- Crypto (24/7 UTC bars) and bonds — separate ingest path later; prefer liquid bond ETFs (e.g. TLT/IEF) over individual CUSIPs on Yahoo
- Uncapped Day-1 universe — schema may allow more symbols; ingest starts capped
- Always-on cloud host (Mac is origin unless Paul later moves compute)

## Architecture notes

- **Suggested store:** DuckDB + Parquet (reuse eng sketch for ~10y equity daily; size for 5y HK+US)
- **Bar rebuild:** Weekly/monthly rebuilt from daily on exchange calendars after daily land or restates
- **Yahoo posture:** Best-effort SoT — gaps, delays, silent history rewrites possible; rate-limit the daily job
- **Local API:** `127.0.0.1:8765` on mac11; UI at `/ui/`
- **Public path:** Cloudflare Tunnel → local API; DNS CNAME for `dixon.robonet.cc`
- **Coexistence:** Other agent service retains apex/`www` on `robonet.cc`; Dixon is subdomain-only

## Acceptance (QA)

Correctness is signed off on a small golden-symbol set. Broader universe is smoke/coverage only until expand.

Proposed golden set: `0700.HK`, `0005.HK`, `AAPL`, `MSFT`, `SPY`

Checks:

- Adjusted D/W/M vs Yahoo within 1 tick
- W/M consistent with daily under exchange calendars (including after restates)
- MA/EMA/RSI/MACD/Bollinger match the formula sheet vs Yahoo-derived series
- Batch API: download by symbol/range; clear errors for bad range/symbol
- Charts: candles render adjusted OHLC; indicators overlay from server cache
- **Public (v1.1):** Access login → charts load with **no** API-key field; unauthenticated API blocked; scripts may use `X-API-Key`; Tunnel failure fails closed

## Known risks

- Yahoo rate limits and overnight job length constrain universe size
- HK adjust factors on Yahoo can be weaker than US
- Silent Yahoo history rewrites — need restate/rebuild path
- HK vs US session calendars — job must respect both closes
- Local Mac downtime — daily job may skip; public site down when Mac/Tunnel off
- Public exposure of Yahoo-derived data — auth required; watch Cloudflare/Yahoo ToS and redistributability

## v1.2 implementation notes

Shipped in this repo (research / backtest only):

| Piece | Where |
| --- | --- |
| Volume histogram under candles, bottom ~25% of the price pane | `dixon/static/app.js` (`priceScale("right")` bottom 0.25, volume scale top 0.75) |
| Top-50 HK and US pools + spike flags | `GET /screener/top50?market=HK\|US&date=YYYY-MM-DD` |
| SMA menu 5, 9, 20, 30, 50, 100, 200, 250 on D/W/M, on-demand DuckDB cache | `GET /indicators` (`name` or `names`, `timeframe`) |
| Owner-private strategy CRUD, one symbol | `GET/POST /strategies`, `GET/PUT/DELETE /strategies/{id}` |
| Next-open backtest, 20% equity, synthetic shorts, dated P&L | `POST /strategies/{id}/backtest` |
| Golden P&L lock | `python scripts/golden_backtest.py` |

Spike rule (inside that market's Top-50 only): close > prior 5-session high AND day gain ≥ 5% AND SMA30 rising. Turnover is close × volume in local currency.

Owner: Access JWT `email` claim when `Cf-Access-Jwt-Assertion` is present; otherwise `DIXON_DEFAULT_OWNER` (default `paul.kf.leung@gmail.com`) for localhost and `X-API-Key`.

Cost defaults when the backtest body leaves them blank: HK commission 25 bps and a 2-tick HKEX spread (half charged each side); US 5 bps each side and $0.005/share with a $1 minimum. Capital HKD 500,000 / USD 100,000. Win rate target > 50% and max drawdown target 10% are returned on `metrics` and are not pass/fail gates.

Out of this ship: broker routing, alerts, shared strategies, fundamentals, sector, 60%-off-low, 5/10 MA stop, a second vendor.

### S1 signal predicates (one symbol)

Strategy conditions, same CRUD and next-open backtest. Knobs live on each condition and in the Strategies panel (including the public-pattern fillers).

| Predicate | Default | Rule |
| --- | --- | --- |
| `rel_volume` | k=1.5, N=20 | volume ≥ k × SMA(volume, N), average includes the signal bar |
| `rsi_lte` / `rsi_gte` | period 2, threshold 5 / 70 | Wilder RSI(period) compared with the threshold |
| `rsi_falling_n` / `rsi_rising_n` | period 14, N=3 | Wilder RSI strictly fell or rose versus the prior bar on each of the last N closes. Slope, not a z-score of RSI (S1-K16 is not this row) and not the threshold tests |
| `willr_lte` / `willr_gte` | N=7, threshold −95 / −5, inclusive ≤ / ≥ | Williams %R over the last N highs and lows, including today: (highest high − close) / (highest high − lowest low) × −100. Public book is the StatOasis scout cell. Williams %R(14) classic (−80 / −20) is a second preset. Not an overnight-grid cell |
| `nr_n` | N=7, inclusive, zero range excluded | Today's high−low equals the minimum high−low of the last N bars, including today. Ties count. A zero range is false. Not true range. Public NR7 is long on that rank and flat when close > the prior bar's high. No trail. Not an overnight-grid cell |
| `consec_down_n` | N=3 | Overnight book, not a next-open predicate. Each of the last N closes is strictly below the prior close. Buy that close, sell the next open. Public preset is daily SPY and QQQ only. Not a Top-50 cell |
| `donchian_high` / `donchian_low` | N=20 / M=10 | close > prior N-bar high, or close < prior M-bar low |
| `close_lowest` / `close_highest` | N=7 | close equals the min or max close of the last N bars, including today. Connors Double Seven ANDs the low with close > SMA(200) and exits on the high. No trail. Not Donchian |
| `roc_gte` / `roc_lte` | period 7, threshold +1% / −1% | ROC(period) in percent points versus the close `period` bars ago. Same single-name AND/OR stack as the rows above |
| `ema_gt_ema` / `ema_lt_ema` | fast 9, slow 21 | EMA(fast) above or below EMA(slow). Stack state, not a one-bar cross. Spans are 1–500 and are not the SMA menu. Volume confirm is a separate `rel_volume` on the same side; the public pattern uses k=1.5, N=20 |
| `keltner_below` / `keltner_above` | length 6, ATR mult 1.3 | close below the lower Keltner band, or close above the EMA-typical mid. Bands are mid ± Wilder ATR(length) × mult. Long-only public pattern, no trail. Not Bollinger, not Donchian, not an ATR stop. Length and multiplier stay configurable and are not fitted on the Top-50 |
| `pct_b_below_n` / `pct_b_above` | BB(20, 2σ), below 0.2 for 3 closes / above 0.8 | Bollinger %B = (close − lower) / (upper − lower), population bands. Public Connors %B is long when close > SMA(200) and %B is strictly below 0.2 for 3 consecutive closes, and flat when %B is strictly above 0.8. Next-open fill. No trail. Not BandWidth and not the parked S1-K6 squeeze. Not a Top-50 cell |
| `cci_lt` | period 10, threshold −100, strict | Lambert CCI on typical price (high+low+close)/3: (TP − SMA(TP, n)) / (0.015 × mean |TP − SMA|). Strict `<`, unlike rsi_lte / willr_lte. The S1-K17 chapter is long CCI(10) < −100 with `time_exit_n` 5. No Public preset: the filed source is a sweep range, not one published rule. Not Williams %R, not %K. Not a Top-50 cell. Period 5–14 / threshold −50…−150 / hold 3/5/10 stay configurable and are not swept |
| `time_exit_n` | off unless set; CCI chapter uses 5 | fixed hold. N bars held with the entry session counting as day 1, then flat at the next open. Top-level rule, not a condition; fires even when the entry predicate is still true. Overnight book rejects it |
| `trail_pct` | off unless set; ROC pattern uses 5 | trailing stop, percent from the peak high (long) or trough low (short) since entry. Close-confirmed; fill is still the next open. The EMA pattern and the Keltner pattern do not set it |

Not in this slice: Minervini RS rank, cross-sectional momentum, a shared multi-name book, ATR stops (the Keltner row is a channel, not a stop), walk-forward holdout, HK on the overnight board, an RSI z-score (S1-K16; the level versus its own mean, which is not `rsi_falling_n`), a Bollinger BandWidth condition, and the S1-K6 BandWidth squeeze (BandWidth at a 120-bar low; parked, and not Connors %B). HK/US v1.2 cost defaults are unchanged. The overnight grid is unchanged (`s1-board-v1`, 25 cells). Williams %R, narrow range N, Keltner, and Connors %B are single-name predicates and public patterns; none of them is a `s1-board-v1` cell. The SPY/QQQ overnight 3-down book stays off that grid.

### Overnight 3 down (SPY / QQQ)

Separate from both the next-open single-name engine and from grid `s1-board-v1`. `consec_down_n` with N=3 is long when each of the last three closes is strictly below the prior close. The fill buys that third close and sells the next session's open. Universe is daily SPY and QQQ only. Costs are US v1.2 defaults when the backtest omits overrides. The rule is rejected on any other shape, so the close fill cannot attach to RSI, relative volume, Donchian, Williams %R, NR7, Keltner, Connors %B, or the other next-open predicates. The Top-50 grid stays 25 cells and does not score this book.

### Overnight US Top-50 board (grid `s1-board-v1`)

Separate from the single-name strategy editor. A nightly job (`python -m dixon.strategy_board`, after the daily EOD ingest) scores the **US Top-50** only. Each name keeps its **top 3** cells by rolling 12-month total P&L: higher P&L, then lower max drawdown, then fewer closed trades, then `rule_id` ascending (the stable rule/params name). `max_drawdown` is stored on the row. Costs are US v1.2 defaults on every cell. Families are searched on their own, plus the public presets as anchors — not a cross-family cartesian. Results land in `strategy_board` and `GET /strategy-board`. The Board tab in `/ui/` sorts them. Re-running a night replaces that `as_of` + `grid_version` slice. Full rolling-1y in-sample is intentional; there is no holdout in this grid.

## Next steps

1. Paul delivers Cloudflare credentials via **1:1 masked secret** or Cloudflare OAuth plugin (not group chat)
2. Eng: Tunnel + DNS for `dixon.robonet.cc` + auth gate
3. QA: public HTTPS + auth acceptance
4. Expand Day-1 universe / phase-2 assets later as needed

### Owners

| Role | Owner |
| --- | --- |
| Schema / ingest / API / Tunnel | Software Engineer |
| Delivery | Software Manager |
| Golden set / acceptance (incl. public auth) | QA Manager |
| Universe / Yahoo caveats | Financial Expert |
| ML / LLM path | MLX Agent (out of v1) |
| This PRD | Project Manager |
