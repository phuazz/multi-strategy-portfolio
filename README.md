# Multi-Strategy Portfolio — Model Portfolio Monitor

The model retains the five-month US breadth overlay at its existing size to pursue higher return with additional equity risk. The first comparison is the Breadth ETF core plus Crowd Sentiment without breadth. The steady addition at matched average equity tests the separate value of timing. The Allocation tab shows marked combined equity above the weekly core target breakdown. The core includes defensive holdings and allocates approximately 100% of core capital.

The main backtest equity curve plots every closing NAV from a common start of 100. Shading marks the five US breadth positions from entry to exit. The accompanying table compares each period’s after-cost portfolio return with the core plus Crowd Sentiment and zero replacement equity. Beneath the equity curves, the cumulative percentage lead is 100 times the ratio of combined NAV to core-plus-Crowd-Sentiment NAV minus 100. The optional fixed-equity line adds a standing S&P 500 request to the core in place of both overlays, sized to match the combined model’s average equity exposure over the study.

The [Model backtest](https://phuazz.github.io/multi-strategy-portfolio/#backtest) defines the Breadth ETF core, Crowd Sentiment and mid-term US breadth. It shows each strategy’s contribution to compounded annual return, cumulative overlay profits and the daily drawdown difference against the core with Crowd Sentiment and a fixed equity addition. The fixed addition matches average equity over the study. The dated exhibit reads aggregate results from `docs/data/combined-backtest.json`. The forward combined ledger has a separate inception.

The landing view reports the combined model equity target, marked equity and net contributions from the Breadth ETF core, Crowd Sentiment and mid-term US breadth. Its exposure chart shows each strategy and their total as a percentage of closing combined NAV, including equity futures. Select the historical simulation or the forward model to inspect closes near the 145% target ceiling and breaches above 150%. The private post-close process reconciles the forward history to the ledger and publishes the aggregate series in `docs/data/combined-model.json`. The last verified close stays visible with a historical label if the next close has passed or the core and combined dates differ. The core tabs retain their standalone history, holdings and attribution.

The landing page compares the forward combined NAV after costs with SPY adjusted closes on the same start and end dates. The post-close publisher includes a period once the ledger covers its starting close. Since inception shares a row with an identical named period. If SPY lacks either close, the benchmark and excess cells show a dash. Dates include the weekday of the market close.


> **Paper model.** This is a research and monitoring tool for a hypothetical model
> portfolio. It is not investment advice, an offer, or a record of actual trading.
> See the Methodology tab and the disclaimer footer.

**Live dashboard:** https://phuazz.github.io/multi-strategy-portfolio/

## What it monitors

The deployed model is the `blend_35_35_10_20_gated_eem_tilted` strategy produced daily by
the upstream [breadth-thrust-etf](https://github.com/phuazz/breadth-thrust-etf) engine:

| Sleeve | Target | Mechanism |
|--------|-------:|-----------|
| A — US Sector Breadth | 35% | US sector top-K breadth rotation (K=7) |
| B — Cross-Asset Trend | 35% | Trend rotation across broad-market / regional / commodity sleeves (200-day MA) |
| C — Thematic Momentum | 10% | Cyber, clean energy, solar, battery, China-semis momentum |
| D — Europe Sector Breadth | 20% | Stoxx 600 sector breadth rotation |
| Overlay — De-risk gate | — | Below 20% S&P 500 breadth, shift 50% of NAV to SHY; re-engage above 50% |
| Overlay — EM tilt | +10% | EEM/SPY golden cross tilts 10% NAV to EEM, funded from sleeve B (weak evidence) |

Headline statistics live on the dashboard's KPI strip — recomputed on every build and
reconciled against the engine's published figures, with the Sharpe convention and error
bar named on the tile. This file deliberately does not restate them: three engine
restatements in one week of August 2026 (WS10 holiday cadence, WS11 survivorship, WS16
cross-panel closure) each left a hardcoded copy stale on arrival. Backtest window since
8 Nov 2018; the de-risk gate roughly halves max drawdown versus the ungated blend.

## Architecture

The Risk & Regime tab includes a shadow portfolio construction view for the
public paper book. It shows scenario P&L, reconciled contributions, overnight
gap ceilings and historical NAV tail risk. The [audit and methodology](RISK_REVIEW.md)
document the policy, coverage gaps, reproducible replay and review sequence.

This repo is a **thin, robust consumer**. It never re-runs the strategy; each day it
fetches the engine's published outputs, normalises them into its own data contract,
recomputes presentation-grade analytics, validates freshness, and bakes the dashboard.

```
breadth-thrust-etf (engine)            multi-strategy-portfolio (this repo)
  data/live_track.json        ──┐        scripts/sources.py   fetch raw @main + commit SHA
  data/multi_strategy.json    ──┼──▶      scripts/adapter.py   normalise → data contract
  data/risk_overlay.json      ──┤        scripts/metrics.py   stats / attribution / monthly
  data/holdings_prices_1y.json──┤        scripts/benchmarks.py S&P = engine export + yf extension; others via yfinance
  data/benchmark_spy.json     ──┘        scripts/prices.py    holdings price panel (+yf supplement)
                                          scripts/validate.py  fail-loud freshness / consistency
                                          scripts/pipeline.py  orchestrate → docs/

  docs/data/portfolio-multi-strategy-portfolio.json   ← the client fetches this
  docs/index.html                                     ← baked from template.html
```

Source data is fetched from the engine's `main` branch via `raw.githubusercontent.com`
(the engine is public; it does not publish its `data/*.json` to Pages directly).

**Calendar-aware benchmark valuations.** STI uses the SGX (`XSES`) calendar.
On a closed SGX date, its USD valuation may use the immediately preceding
required SGX close, but only with an observed SGD/USD quote on that valuation
date. The native-close date, FX date and valuation date travel separately in
the output and Data Health. A missing trading-session close or same-date FX
quote remains null; a subsequently served or withdrawn bar cannot change the
validity of an earlier holiday valuation. Missing benchmarks each receive a
health row. A daily constant-mix benchmark stops at an unobserved leg return
rather than inventing a zero return or resuming an unknowable path.

For an interior gap in the STI comparator's SGD/USD series, the monitor can
use the reciprocal of the Federal Reserve H.10 New York noon rate (DEXSIUS).
It requires a valid native ETF valuation and an ECB reference cross on the
same date within 10 basis points. The published dataset records both fixings,
their sources and the difference. Subsequent builds reuse the archived
observations and give a restored primary quote precedence. The current close
still requires a primary FX observation.

**The S&P 500 benchmark is the engine's series (2026-09-06).** `data/benchmark_spy.json` —
the engine's committed export of adjusted SPY closes, the series behind its weekly email and
factsheet — is the base of this page's S&P curve; yfinance only chains daily returns after
the export's last date (the export refreshes with the engine's local Tue/Wed/Sat/Sun runs,
so mid-week the extension is one to three sessions). Both surfaces therefore carry one S&P
figure by construction, and the page reconciles to the email, never the reverse. No
benchmark is forward-filled across a missing trading-day close: on 2026-09-05 the 01:22 UTC
fetch received no Friday SPY bar, the old alignment carried Thursday's close onto Friday's
date, and the page printed S&P YTD +13.1% against the model's Friday mark while the email
said +12.7%. A benchmark carries the last valid emitted valuation date as `asOf`, and Data
Health scores every configured benchmark in NYSE sessions behind the NAV (one behind = WARN, with the date caveat
beside every S&P-relative figure). Ending the curve honestly removed the wrong number but
not the mixed comparison, so since 2026-09-09 the build also WAITS for the vendor tail: the
cron clears the engine's publish tail but lands inside the market-data vendor's, and on
2026-09-08 yfinance posted the session's bar between 01:30 and 02:03 UTC — after the build,
which published a 2026-09-08 NAV against a 2026-09-04 benchmark and warned by email. The
fetch now retries while the benchmark trails the NAV, four times at six minutes
(`MSP_BENCH_TAIL_ATTEMPTS` / `MSP_BENCH_TAIL_SLEEP_S`, `--no-benchmark-wait` for an ad-hoc
run). It is fail-open: attempts exhausted, the page publishes with the warn as before. The
model side was never the problem — its series was
byte-identical to the engine's — but the engine restates the deployed history in its
weekend run, so the Sunday build below keeps the page on the same vintage as the email.

### Multi-portfolio by design

Each portfolio is one registry file under `portfolios/<id>.json` (config, sleeve
allocations, benchmarks, freshness budgets, ETF metadata). Adding a second strategy is a
new registry file (and an adapter if its source shape differs) — not a restructure.
`scripts/config.py:ACTIVE_PORTFOLIO_IDS` lists what is built.

## Dashboard tabs

Above the tabs, a **headline synthesis line** states in one sentence what the KPI strip's
eight facts add up to: the model's YTD return, how far ahead of or behind each house
comparator it stands, and the computed risk state (gate, EM tilt, drawdown, cash) beneath.
Both comparators — the S&P 500 and a global 60/40 — are differenced against figures from the
same `metrics.period_returns` call over the same window, so the "pp ahead" arithmetic is
like-for-like; per-figure tooltips carry the basis and the as-at date. A US-equity-only anchor
is deliberately not used alone, as it would flatter or punish a global multi-asset rotation on
asset mix. No currency figure appears in the line: this is a paper model with no capital.

**Live session tiles.** The P&L strip opens with **US session** and **Europe session** rather than
one blended intraday figure. The book is ~78% US-listed and ~20% Xetra, so the two venues barely
overlap: a single number was part-stale during European hours, and gating it on half of total NAV
made it dark for the whole European session instead, since Xetra can never reach that share. Each
tile is the **NAV contribution** of its own venue — weight times return, so the two are additive —
and each is judged live only when at least half of *its own* sleeve is quoting inside 30 minutes.
Holdings that are not trading contribute nothing rather than contributing their last completed
session, the SPY comparator appears only when SPY itself is live (scaled to the sleeve's weight so
the comparison is like-for-like), and any holding on a third calendar is reported as a residual
rather than dropped. When a venue is closed its tile says so; the 1-Day tile carries the last
completed session for the whole book.

**Execution convention.** The current engine reads the preceding session's signal (normally
Friday) and assumes a Monday-close fill, with genuine venue holidays rolled forward. New
weights first earn the following close-to-close return. Historical rows retain the schedule
then in force. The digest derives each row's weekday from its actual date and describes
model weight changes, never actual trades.

Overview also carries a **What changed** digest, windowed on the last rebalance rather than
the last day — the model rebalances weekly, so a daily window would be empty most days. When
that rebalance falls in the quietest decile the card says so and shows the last substantive
one (at or above the median) beneath it, so it is never dead and never inflates a quiet week.
Both cut-offs are percentiles recomputed from the full history at run time. Overlay switches
are rare and material, so one firing at or after the previous rebalance is flagged rather than
listed. Turnover counts every move while the rows count only moves ≥0.5pp (the blotter's
threshold), so the row count is labelled with that threshold — the two measures differ and the
Trades tab reports the unfiltered count for the same date. The digest and the Trades tab share
`blotterAll()` / `latestRebalance()`, so they cannot drift apart on what "latest" means.

**Overview** · **Allocation** · **Performance** · **Attribution** · **Risk & Regime** ·
**Signals** · **Data Health** · **Methodology** — built so a performance analyst, a CIO,
and a quant PM each find what they look for: benchmark-relative performance and capture;
exposures, concentration and the regime state; historical 1D/1M strategy and named-ETF
attribution, risk-contribution decomposition, correlation and signal transparency; and first-class
data-integrity surfacing. Allocation rows are tap-to-expand, revealing a per-holding price
chart (close + 50/200-day MA) and trend signals. Short-horizon P&L (1-day / 1-week / 1-month
vs benchmarks) is calendar-weekday anchored, so an uneven multi-market calendar reads correctly.

Historical attribution uses raw model fill histories, retains exited ETFs and links
daily contributions to the official 1D and trailing 1M NAV returns. Missing prices
and unexplained residuals remain visible. The dashboard, email and complete PDF
share this version-2 dataset; [ATTRIBUTION.md](ATTRIBUTION.md) defines the method,
price basis and verification guards.

The Overview and Performance tabs also show 1D/1M returns in prior volatility
units, with matched benchmark excess scaled by tracking error. The email and PDF
use the same method. [RETURN_CONTEXT.md](RETURN_CONTEXT.md) defines the lagged
252-observation estimate, gap exclusions and interpretation limits.
The Attribution tab adds each ETF's 1D/1M USD return relative to its own prior
volatility, with current-holdings and exited-position views. Historical portfolio
impact remains separately labelled in bp. The email highlights current holdings
with the largest absolute volatility-unit moves; the PDF carries the full table.

## Build & develop

```bash
pip install -r requirements.txt

python scripts/pipeline.py                 # fetch from engine @main, full build
python scripts/pipeline.py --local ../breadth-thrust-etf   # read engine data off disk
python scripts/pipeline.py --no-benchmarks # skip yfinance (fast offline build)

python -m pytest tests/ -q                 # adapter, metrics, date-boundary, staleness gates

npx serve docs                             # preview the built dashboard
```

`template.html` is the editable source (fetch-based, works standalone for dev). The build
copies it to `docs/index.html` and writes the dataset to `docs/data/`. Never edit
`docs/index.html` directly.

## Automation

The daily monitor builds at 07:30 Singapore time Tuesday–Saturday and 15:00
on Sunday. Additional probes run at 08:30 and every half-hour from 09:00
through 14:00, alongside the hourly probe at minute 17. Each compares the
consumed Git blob identities against `meta.source_blobs`. A changed input or
a due missing benchmark mark triggers a rebuild. Probes never start a chain
of follow-up monitors. See [delivery rules](MORNING_REPORT.md) for timing,
private feed dependencies and the hosted read-only check.

Each build resolves the engine commit first, fetches all inputs at that immutable SHA,
and verifies each Git blob hash before parsing. A failed API lookup or a failed download
of a published history file fails the run; it cannot read as "unchanged" or silently
fall back to a different trade-history basis.

The daily monitor retries temporary GitHub API, download, Git transport and Pages failures
after 5, 15 and 45 seconds per operation. A numeric Retry-After can extend a wait to
120 seconds. Longer waits exhaust the budget. Only a final failure reaches the failure
email step. Authentication errors, missing files, invalid data and failed tests stop
immediately. Capture warnings remain independent.

No upstream changes, cross-repository write credential or additional secret are required.

The engine's daily price update can precede its local post-fill refresh. A recent price
date therefore does not establish that the latest portfolio has been imported. The new
Executed portfolio feed checks the earlier of `live_track.anchor_date` and
`multi_strategy.common_end` against the latest completed Monday core fill, rolling NYSE
holidays to the next session. A missing fill is STALE even when prices are current. This
checks publication coverage, not whether each sleeve changed holdings: a valid HOLD can
retain its selection inside a freshly published engine book.

**Ops alerting (2026-07-03)**: the daily workflow emails the operator (GMAIL_USER) on any
failure, and on a capture warning (baked live as-of behind the NYSE calendar, or baked
health not `ok`) while still publishing — staleness is surfaced, never hidden. Outside-in,
`.github/workflows/sentinel.yml` (daily 05:05 UTC = 13:05 SGT, sized to GitHub's
cron-delay tail) fetches the DEPLOYED dataset and emails `[SENTINEL]` on session lag,
missing executed-book coverage, stale health, or consumed engine files not imported within
120 minutes. That grace runs from the changed file's publication commit, so an unrelated
engine commit cannot reset it. The sentinel resolves the current engine independently of
the build and fails if verification is unavailable. The existing fleet-watch output and
run rows cover this same workflow (`multi-strategy monitor` / `multi-strategy build`).
Requires the `GMAIL_USER` / `GMAIL_APP_PASSWORD` repository
secrets. `VERIFY_DASHBOARD.md` holds the manual deep-audit prompt.

## Data integrity

The monitor surfaces, rather than hides, the failure modes that matter — the direct lesson
of an upstream incident where a confident regime state was published on an 11-week-stale
breadth panel. Every build:

- checks each feed's business-day lag against a budget (STALE banner + red Data Health on breach);
- asserts the regime since-date equals the latest switch event (the incident's signature);
- reconciles its recomputed Sharpe/CAGR/max-DD against the engine's own figures;
- renders the live mark-to-market extension as a distinct dashed segment — never silently spliced;
- stamps the immutable engine SHA, verified source blob manifest, book coverage and every
  feed's `computed_at` for provenance.

## Related

The private [X briefing companion](X_BRIEFING_CONTRACT.md) supplies date-matched
market commentary to the email and PDF only. Actual research stays outside the
public repository, dashboard and Actions artifacts; missing context does not
block a fresh quantitative report.

GitHub can value the last verified paper book between private signal updates.
The hosted valuation carries no new target and stops at the first unverified
decision, fill or price. Reconnection checks both daily and cumulative NAV.

The [morning email](MORNING_REPORT.md) is delivered by GitHub after both model closes,
benchmarks and portfolio coverage pass freshness checks. It targets 09:00 Singapore
time Tuesday-Saturday, sends one delay notice per recipient from 14:00 if needed, and attaches a
complete A4 review once fresh data is ready. GitHub scheduling delays can shift
delivery. The local Codex email schedule is paused to prevent duplicate delivery.

- [breadth-thrust-etf](https://github.com/phuazz/breadth-thrust-etf) — the strategy engine (upstream source).
- [DESIGN.md](DESIGN.md) — target architecture for the monitor as a multi-strategy valuation layer (engines generate, the monitor values), and the contract each engine must publish. Proposal; the thin-renderer path above remains production until it lands.


The capture check keeps a dashboard-only historical price or FX gap visible in
Data Health. The workflow emails each newly missing observation and records it in
`ops/capture_warnings.json` after the mail step succeeds. Resolved observations
leave the receipt so a recurrence warns again. During scheduled morning recovery, an isolated one-session NAV lag with
verified holdings, benchmarks and reconciliation remains visible in Data Health
and the run log. The 14:00 delivery check notifies both recipients if pending.
Other capture failures and new historical gaps retain their alert paths. The initial receipt records
the Singapore FX observation already reported by monitor run 45777620938.
