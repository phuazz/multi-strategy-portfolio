# Hosted morning portfolio report

This is a personal paper-portfolio dossier, delivered through the GitHub Actions
workflow `morning_email.yml`. The local Codex email automation is paused.

## Delivery rule

The hosted schedule targets Tuesday–Saturday in Singapore time.

| Time | Check |
| --- | --- |
| 05:30 | The upstream engine marks the last verified holdings. |
| 07:30 | Retry a missing engine close and refresh the monitor and benchmarks. |
| 08:30 | Check the deployed core, combined close and matched return windows without sending. |
| 09:00–13:30 | Retry every 30 minutes. Send the verified email and PDF once per recipient. |
| 14:00 | If still pending, send one delay notice per recipient with no stale figures or PDF. |
| Through 23:00 | Continue hourly email checks. Send the full report once verified. |

GitHub can queue or drop scheduled runs. The workflow tests the actual Singapore
clock at startup and again before sending. Early wake-ups and successful monitor
and Pages runs provide additional opportunities. The last completed NYSE session
keys both recipients' independent receipts, including on holidays. Only a sent
report for each route allows the workflow to skip both. A delay receipt never
blocks the full report. A pending send requires manual reconciliation.

## Combined history

The scheduled email and PDF mark combined periods starting before the
25 November 2026 opening with an asterisk. For these periods the after-cost
simulation runs through that close, followed by booked paper returns. The
existing forward eligibility and delivery checks run first. Earlier rows
never substitute for a missing forward record. Comparison returns use the
same start and end closes. Combined excess uses unrounded SPY returns.

The first PDF table includes each overlay contribution in percentage
points. Each is the change in its cumulative NAV points divided by the
opening combined NAV. The standalone core return can differ from its
contribution. The appendix reports full-study cumulative attribution,
beta contributions, variance shares and separate CAGR comparisons.
The frozen summary in scripts/backtest-contributions.json is derived by
combined_attribution.summarise from the filed study and matched adjusted
benchmark closes. A changed study requires a new verified summary.

The first PDF table includes trailing 3M and calendar QTD as cumulative
returns. The opening mark is the last published close on or before the
three-month anniversary or the preceding calendar quarter end. The
combined column requires an actual forward opening mark. No simulation
is used to fill a partial period. The email retains its shorter table.

The separate simulation covers 5 November 2018 to 17 November 2026.
It includes trading and financing costs and 35 carried core marks.
The forward record opens on 25 November 2026. No return bridges the gap.
The daily digest shows full-period CAGR. The PDF shows the four windows on
page one or in the appendix when the private briefing uses that space.

The dashboard and mail use the same frozen comparison in
`docs/data/combined-history.json`. From a full checkout, reproduce it with
`python scripts/combined_history.py` using the pinned study and adjusted SPY
snapshot. Only observed benchmark endpoints are eligible. Annualisation
uses 365.25 divided by elapsed calendar days. The start is the last study
close on or before each anniversary. The summary is optional and never
supplies a missing forward close, return or signal.

## Hosted valuation while the private engine is offline

The private engine remains the source of new instructions. Its publication
takes precedence when it reaches the required session. A separate hosted
valuation can extend the last verified book without issuing a new target.
The dashboard, email and PDF distinguish the two. A hosted mark identifies
the last signal dates and the exact public core snapshot. It cannot supply
a new allocation to a trading process.

The private publisher provisions `COMBINED_MARK_SEED` using the approved
closing balances, prior NAVs, last authorised instruction, a conservative
expiry and a fresh encryption key. Never print or commit the checkpoint.
Continuation state is encrypted on the delivery state branch. The public
`combined-valuation.json` contains aggregate returns, exposure, contributions
and public source references only. A retry after interruption uses the same
encrypted closing record. The core and signal publications must still agree
before a conditional update. Each new verified private publication supersedes
the preceding hosted valuation and refreshes the checkpoint.

The first close settles the previously instructed action after marking
the old book. Subsequent closes can carry only inside the same execution
week and before any possible breadth change. A current weekly core anchor
is still mandatory. Missing sessions, unverified fills, missing prices,
unreconciled changes and expired decisions keep the report pending.
A changed opening level is accepted only within the existing rounding
or prior-return tolerance of 0.10 bp. Larger return revisions still need
specific approval. No change is made to a booked historical return.

The synthetic futures leg earns the S&P 500 adjusted proxy return on
opening notional less bill financing and the annual spread accrued over
calendar days. Only variation enters NAV. Cash earns or pays its applicable
rate. Any reset is costed on actual external turnover after marking the
session. Treasury funding uses exact sessions, the issuer ex-date and
distribution and a corroborating adjusted return. A half-cent refinement
requires the last regular five-minute close and the opening print of the
first subsequent bar to agree at the half-cent boundary within the daily
rounding interval. That is a pricing estimate, not an auction feed.
The issuer table, exchange calendar and both bars must be available when
the funding leg is held. Never substitute the rounded dashboard return.

The private machine checks the hosted trail against its own marks when
it reconnects. A daily or cumulative NAV difference above 0.10 bp stops
automatic reconciliation for review. A missing new signal still requires
the private machine. The 14:00 delay notices and later recovery remain
independent for both recipients. No stale return is sent as a fresh close.

Run Morning portfolio email with `verify_only=true` to test the configured
checkpoint without sending email, changing the ledger or publishing.
The workflow checks public funding and the private continuation mechanism
when the primary book is current. A current primary close does not exercise
a new hosted fill. For a pending primary close, the hosted calculation is
read-only and the separate readiness result describes the deployed page.

The gate requires the official NAV and required benchmarks on the same
last completed NYSE session. Health, consistency and reconciliation must
pass. Executed portfolio coverage must reach the latest weekly core fill.
The deployed engine manifest must match the current engine publication.
The calendar includes holidays and early closes.

If a scheduled email check finds that the engine has published new inputs, it
requests one source-change probe when the monitor is idle. The monitor verifies
the inputs again before rebuilding. Completion triggers a new delivery check.
Completion-triggered checks cannot start further probes.

An isolated historical valuation gap in a dashboard-only comparator appears as a
footnote in the email and PDF. This exception requires a successful benchmark
fetch, current comparator marks and confirmation from the monitor that every
warning has that cause. Required benchmark gaps, stale model inputs, inconsistent
state, reconciliation failures and unclassified warnings still hold delivery.

A missing recent Singapore comparator close is recoverable when Yahoo and SGX
identify the same completed session and SGD price and the prior adjusted basis
matches. The monitor archives the observation in `docs/data/sgx-observations/`
and checks it on reuse. Source probes retry missing benchmark tails
when the published engine NAV is current and within two UTC dates of the NAV.
They use half-hour slots from 07:30 until 14:00 and two-hour spacing otherwise. Each such retry
makes one benchmark fetch. An unresolved historical gap alone has no retry.

## Delivery and duplicate protection

Both scheduled copies wait for the combined close and signals for the same completed US session as the core. The combined release must supply a verified daily return and each eligible comparison on the core table's valuation dates, with adjusted SPY marks at both endpoints. Periods starting before the forward record are omitted from this check. A late combined release holds the report until a later check succeeds. A delay notice and a full report have separate delivery records for each recipient. Dates include the weekday. An unsent preview can still show pending data.

The sender uses the existing `GMAIL_USER` and `GMAIL_APP_PASSWORD` repository secrets. `MORNING_REPORT_TO` selects the owner. Setting a distinct `MORNING_SHARED_TO` secret enables a separate daily email, attachment and delivery receipt. The shared copy uses published portfolio figures. Private briefing content requires explicit authorisation and the repository variable `MORNING_SHARE_BRIEFING=true`. The owner retains the risk-trial checkpoint.

All invocations share one Actions concurrency group. The `morning-mail-state` branch
holds one ledger record per valuation date and message type (report or delay).
It contains status, content hash, timestamps, workflow run ID and the shadow
trial checkpoint described below. It never
contains a recipient, password, body, attachment or personal identifier. A pending
claim is committed before SMTP submission; confirmed acceptance changes it to sent.
Reports are deduplicated by valuation date, including holiday repeats.

SMTP cannot provide an atomic transaction with GitHub. If a run stops after its
claim, automatic retries fail closed. Inspect the originating run and Gmail Sent
before changing a pending record: a timeout may occur after acceptance. The
deterministic Message-ID is `msp-<first 24 hex characters of SHA256(ledger key)>`
at `portfolio-monitor.local`. Repair to sent after verifying acceptance, or remove
the claim only after verifying it did not send. Do not blindly rerun an uncertain send.

## Report and publication checks

### Four-rebalance shadow risk trial

The opening comparison uses the public 24 November 2026 paper book, valued on
25 November. The six existing flags are SHY, IUHC, IUCS, EXV1, EXH9 and EXH1.
The opening book counts as zero reviews. The first verified full morning email
covering each subsequent NYSE weekly fill carries one review in both email
formats. An unchanged allocation qualifies once the weekly book is confirmed.
A late publication or a midweek revision of the same book cannot add a review.
The fourth review closes the trial and ends the risk section.

The weekly comparison uses the previous weekly review, initially the opening
book. It pairs the worst fully priced stress with recovery participation, names
the largest contributor to the stress change when measurable, and gives coverage
and gap counts. Between reviews, compare with the last risk section delivered.
Report a regime change, gap flag entry, clearance or exit, lost pricing coverage,
unavailable or restored gap assessments, changed policy or scenario assumptions,
or a fully priced same-scenario move of at least 0.50 percentage points of NAV
in either direction. Smaller moves accumulate until the next reported comparison.
This threshold is an illustrative email filter. A shadow flag invites review.
The existing digest retains its 300-word budget. A risk section has its own
185-word ceiling. When many observations change together it gives the number
omitted and points to Risk & Regime. The whole email retains its 25 KB limit.

Each full delivery claim carries the weekly fill date, review count, availability
flag and immutable Git blob hashes for two public model datasets. The report
ledger commits these references with the existing SMTP claim. Only a confirmed
send supplies the next checkpoint. A delay notice consumes no review. A pending
trial delivery requires the ordinary SMTP reconciliation above, including when
the next valuation date has arrived. Preserve its checkpoint when repairing
the record. Missing risk data produce one availability notice and defer a due
review until pricing is verified. No new job or recipient is required.

The HTML and plain-text email show 1D, trailing 1W and YTD returns for the
model and S&P 500 total-return proxy, with arithmetic excess on matched dates.
The body ranks up to five priced ETFs by the magnitude of their daily active contribution.
Each ETF's active contribution is its absolute portfolio impact less its starting NAV
weight times the SPY return on the same dates. This compares each invested dollar
with a dollar invested in the index proxy. It requires no benchmark constituent weights.
Shown and other priced holdings plus an unassigned balance reconcile to model excess.
The balance includes unpriced exposures, any unrepresented weight and model reconciliation
differences. With no matched single-session comparison, the table ranks absolute impact.
Equal magnitudes are ordered by ticker. The email includes one sourced development when
the validated briefing identifies a current holding. Selection uses the greatest
combined current weight of matched holdings, with briefing order breaking ties.

The email uses a fluid, centred layout up to 800 pixels wide. The attached A4
PDF contains the full performance, risk, attribution and market review.

Colour and data bars support scanning: green/red for signed returns and contributions,
blue for NAV weights and teal for estimated risk shares. Absolute-return bars use one
common scale across the performance table, with equal rendered track lengths; signs
remain explicit. Weight and risk tracks each span 0-100%, with their distinct
denominators stated. Missing risk shares have no bar. The drawdown track ends at the
historical maximum, labelled as context rather than a risk limit. A delayed-data notice
uses amber. Colours do not substitute for numbers or state labels.

A separate 1D/1M return-context panel shows actual return and estimated one-standard-
deviation moves on a common -2.5 to +2.5 risk-unit scale, with +/-1 and +/-2 markers.
Portfolio return uses model volatility; benchmark excess uses tracking error.
The estimate uses 252 prior matched single-session returns, excludes calendar gaps
and does not use the reported window. Training dates and gap counts travel with
the figures. This is descriptive risk context, not a z-score or probability band.
See [RETURN_CONTEXT.md](RETURN_CONTEXT.md). Attribution bars remain in basis points.

ETF-level risk context uses each instrument's full-window USD adjusted return
and own prior volatility, independently of portfolio weights. The PDF includes
the complete ETF comparison. Exited positions retain full-window price context.
Income and carry are included, so the
ratio is not statistical surprise. Per-ETF price and estimation details are
available on the dashboard; unavailable estimates are not shown as zero.

PDF page 2 is a compact attribution summary: up to five positive and five negative
ETF contributors for each horizon, all strategy contributions and compact
reconciliation footnotes. Non-zero contributions are selected separately for each
sign; no zero-impact names are added to fill a quota. Material unexplained
residuals remain explicitly flagged. Positioning is condensed to the model state and largest current weights.
Combined risk follows on pages 3 and 4. The complete ETF table and own-volatility
gauges remain in the appendix. A rendered-content guard requires the selected ETF
leaders and all strategies to fit page 2.

The email shows combined and standalone core beta, plus the 20-session
Crowd Sentiment contribution to return and variance. Page 3 uses 20 forward
returns for the headline figures. The inline email chart and the chart
on PDF page 3 plot 63-session rolling beta for the last six calendar months.
Page 3 also shows closing equity exposure on the same dates. The separate
six-month estimate uses all daily returns since the last NYSE close on or
before the six-month anniversary. Both charts distinguish simulated and
forward history. The email includes the latest readings in its text fallback.

The browser preview embeds the chart directly. Delivery places the PNG
inside the message and references it by content ID. The read-only check
verifies the image and the single PDF attachment after serialisation.
Delay notices contain neither.

Page 4 uses 63 consecutive matched returns and shades the forward
record from its opening close. The simulated return into that close is counted
once. The closing exposure then switches to the forward book. The overlap
comparison is a fixed audit through 24 December 2026. Subsequent risk
estimates roll daily on the booked record. Exposure, contribution to beta,
share of variance and contribution to return have different denominators.

The private MORNING_RISK_HISTORY secret holds derived historical beta,
the simulation gap and initial aggregate attributions. The one-time preparation
uses extend_risk.checkpoint. Daily runs use no local engine, raw historical
price file or private briefing to calculate risk. Only public NAV and cumulative
contribution points after the checkpoint go into the risk-public-closes-v1
cache on the mail state branch. A missed close can be recovered from published
GitHub revisions. Gaps, a conflicting mark or a missing required signal keep
delivery pending. Do not overwrite an earlier booked close to repair a gap.
The workflow's verify_only mode also renders and checks the email and PDF
without changing the cache, sending mail or accessing briefing content.

The full private portfolio-manager commentary appears on PDF page 1.
The existing X briefing producer attaches a small structured JSON
companion to its existing private email. The portfolio job reads the newest three
matching INBOX messages through Gmail IMAP, using read-only selection and
BODY.PEEK so it does not mark mail as read. It verifies the exact sender, subject
prefix, Gmail DMARC result, attachment name, schema, timestamps and NYSE session.
Only a companion matching the official NAV date can appear. Text is escaped;
source links are HTTPS. Reported claims, interpretations and qualitative relevance
remain distinct from the official portfolio contribution calculations.

Configure private secrets `MORNING_BRIEF_SENDER` and `MORNING_BRIEF_SUBJECT`.
The reader reuses existing `GMAIL_USER` / `GMAIL_APP_PASSWORD`; no new token or
storage service is required. Missing, stale, malformed or wrong-date context is
nonfatal: the quantitative report proceeds with context marked unavailable.
If a valid companion causes a rendering/content-guard failure, the job retries
once without commentary, reruns every report guard, and records the omission.
The existing producer runs Monday-Saturday around 07:00 Singapore time, covering
the Saturday review of the Friday US close. No prior news is recycled.
The shared copy uses the 09:00 target, 14:00 delay threshold and its own delivery records.

Contract and producer rules: [X_BRIEFING_CONTRACT.md](X_BRIEFING_CONTRACT.md).
Preview with `python scripts/deliver_morning.py --preview --market-context
data/x-briefing/inbox/portfolio-market-context-YYYY-MM-DD.json`.
Keep all actual companions and previews in ignored `data/`. Never commit them,
add them to the public dataset/dashboard, upload them as Actions artifacts or
print them in runner logs. The workflow uploads only content-free `check.json`.
Use the manual workflow input `context_check_only` for a read-only transport
check with no email or ledger mutation. It reports a status code only.
Content guards check all commentary and sources in the PDF and the selected
development, figures and sources in both email formats.
A producer schema pass establishes structure and timing, not the truth
of market claims; source confidence remains visible.

Holding contributions use historical published model holdings, effective after
their fill-date close. Daily USD contributions are linked using prior official NAV
divided by period-start NAV. Sold positions remain included. ETF marks are gross
of trading costs; strategies use published net sleeve returns through the engine
anchor and fixed-book marks thereafter. Separate residuals reconcile each level
to the official model return. See [ATTRIBUTION.md](ATTRIBUTION.md).
The primary comparator is labelled S&P 500 TR proxy (SPY adjusted close), with an
explicit arithmetic excess-return column in percentage points for every period.
This is a fund total-return proxy, not literal SPX price return or exact index return.
The global 60/40 comparator remains in the PDF. Its attribution summary shows
up to five positive and five negative holdings for both 1D and 1M. A strategy table compares the
two horizons. The PDF includes all ETF names and owning strategies, monthly average
weights and both contributions. Missing open-session prices produce a dash, never
a fabricated zero; known partial marks remain in the reconciliation bridge. Coverage
is disclosed as the share of held weight-days. Rows plus residual must reconcile
to model return; a mismatch blocks rendering. Absolute residuals of at least 5 bp
are flagged for review symmetrically. These are absolute-return contributions,
not attribution of benchmark excess; no cause is assigned to the residual.
Backtested history, engine-labelled out-of-sample performance and a live extension
are kept distinct. Risk statistics use the published common-date panel and its
calendar gaps are disclosed.

Before each send, the workflow runs the delivery tests, the vendored vault static
HTML checker, a real headless Chromium check at 390/844/768/1280 pixels, and PDF
page-count, A4, text-bounds, hyperlink and rendered-attribution content guards.
A layout or content failure blocks sending.
The evidence is retained as a GitHub Actions artifact for seven days. Evidence has
no recipient addresses or credentials. `data/` remains ignored by Git.

Local preview: `python scripts/deliver_morning.py --preview --output data/morning-email-preview`.
This is labelled DESIGN PREVIEW and cannot send. Install `requirements-mail.txt`
and Chromium with `python -m playwright install chromium` for local layout checks.
Set `MORNING_CHROME_PATH` only when deliberately using an installed local browser.

## Monitoring and recovery

The vault fleet watch covers the hosted workflow and its sent-ledger heartbeat.
The existing deployed-dashboard sentinel separately monitors data freshness. A
delay notice does not make the data fresh. Tests and layout failures appear as failed
Actions runs; missing sent receipts eventually breach the fleet heartbeat budget.

No strategy logic or engine output is changed by the reporting workflow. Changes
to production schedules, delivery rules or the recipient require owner authority.
