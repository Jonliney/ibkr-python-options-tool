# Trade dashboard and position analysis

The desktop opens on **Dashboard**. **Positions** opens the existing workbench;
each position has **Management** and **Analysis** views. A dashboard trade's
**View** button opens that specific entry, including a trade closed before this
app session. Multiple entries into the same contract have a trade selector.
Historical prices and rows never provide an execution-eligible broker snapshot.

```sh
.venv/bin/ibkr-options-manager-gui --demo-data
```

The standard dummy system seeds 13 deterministic examples in an isolated,
temporary SQLite database: eight matched closed trades, four existing demo
holdings, and one holding without reconstructable entry evidence. The examples
include losses, recoveries after a stop-level breach, a same-minute ambiguity,
missing history and several illustrative final-session bids. All data is labelled
test/illustrative. Restarting demo mode starts the same fixture afresh; it never
connects to TWS or writes into the brokerage-history database. Named execution
rehearsal scenarios and explicit `--con-id` launches still open Management.

## Dashboard

- Win rate counts positive and negative **gross matched closed-trade results**.
  Flat trades are shown separately and excluded from the percentage denominator.
  Open/partially closed, unknown and unreconciled results are not wins or losses.
- Gross realised P&L and the cumulative curve use only those closed-trade fills.
  The curve covers 30 UTC calendar days including today. Each point shows
  gross realised P&L for that day and the cumulative total within the window.
  Days without closes, including weekends and holidays, contribute zero and
  carry the cumulative total forward. Trades need a known close date to
  contribute to the curve.
- Realised R:R compares the average losing trade's absolute loss with the
  average winning trade's gain: `1 : (average win / average loss)`. A £200 average
  loss and £200 average win gives 1:1. It is unavailable without both wins and
  losses. Flat/open/unknown trades are excluded; currencies remain separate.
  This achieved payoff ratio is distinct from planned stop risk, which is not
  recorded in historical fills.
- Daily points show a tooltip with day/month, day P&L and cumulative P&L.
  Pointer movement, click/touch, keyboard arrows and Home/End inspect points.
  “View trades” filters the history to trades closed on that date in that
  curve's currency; “All dates” resets it. This local filter leaves summary
  statistics unchanged. The interactive tooltip is keyboard reachable and
  dismissible with Escape. The SVG fills available width and height beside
  the active positions overview and rescales on resize. Tooltip values are right-aligned in a
  separate column, signed and coloured green for gains and rose for losses.
  “View trades” uses an underlined StarUI link-style action.
- Active positions uses the same broker portfolio inventory and selection as the
  Positions sidebar. Each row shows contract identity and held quantity and opens
  Management. It updates through the existing inventory subscription. Unsupported
  positions remain disabled. No portfolio-wide unrealised P&L is invented from
  the selected contract's quote.
- Closed trades contains only fully closed fill episodes with a known close date
  and reconciled gross result. Open, partially closed, unknown-entry and
  unreconciled trades are excluded from this table and realised metrics/curves.
  A position disappearing from the portfolio is not evidence of a closing fill.
- Win rate, gross realised P&L, realised R:R, average biggest dip and average
  peak gain remain above the chart. Dip and peak averages use all trades with
  known entries and complete observed prices, including open trades and prices
  after selling; missing entries and known history gaps are excluded.
  Monetary totals and curves stay separate by currency.
- Faint, non-interactive background sparklines show twelve UTC weekly samples,
  including the current partial week. The headline numbers retain their
  all-history scope. Gross P&L accumulates closes inside the twelve-week window;
  win rate and R:R use the most recent four calendar weeks at each sample.
  Dip and peak averages use entries in those four weeks and only prices observed
  before that sample's cutoff, including observations after selling.
- Rolling samples require at least two eligible trades; R:R additionally needs
  both a win and a loss. Missing samples remain gaps, with no interpolated data
  or isolated dots. Cumulative P&L begins at the first recorded close in the
  window. Monetary and R:R series use separate labelled lanes per currency.
  Empty leading and trailing weeks are trimmed so available history fills each
  tile width; internal gaps remain unconnected.
  Each sparkline scales independently and is decorative, so magnitudes should
  not be compared between tiles. There are no hover, click or keyboard controls.

Dashboard controls use bundled StarUI buttons. Semantic layout and tables are
StarHTML, with custom CSS/SVG charts.

## Position analysis

The selected entry shows entry price, actual closed gross P&L, the mean of minute
closes, worst/best observed return and dollar equivalents, price path, order of
extremes, stop/target sequence, matched fill events and durable position changes.
The chart uses elapsed UTC time and breaks its range/close paths across missing
minutes or session gaps. It never draws an observed price through an absent
interval. The entry reference is dashed; an observed exit marker is dotted.

A hypothetical gross value at bid `P` is:

`(P - weighted average entry premium) × total bought contracts × multiplier`

Return divides that amount by the total entry premium cost. All figures exclude
fees, FX, execution slippage, exercise and assignment. Actual results remain
separate from the counterfactual path, which continues after a sale through the
last captured observation. Do not interpret an observed bid as a guaranteed fill
for the full quantity.

The entry minute is excluded because it can contain prices before the fill. For
scale-ins, the full-size hypothetical path begins after the final buy minute and
is labelled accordingly. Actual cash P&L still uses all matched buy/sell fills.
Re-entries are separate flat-to-flat episodes; the contract's saved prices are
shared. Corrections replace their earlier execution revisions for analysis while
the database retains raw evidence. Leading sells, oversells and simultaneous
opposite-side fills lack an unambiguous supported long-trade history and are
withheld. A saved quantity that disagrees with reconstructed fills withholds the
trade result rather than inventing a closing execution.

A final-session bid is explicitly an estimate, not official settlement or proof
of an exercise outcome. `final_marks` holds such values with their source kind;
currently the demo provides examples. The live collector does not yet certify a
final trading-session boundary or populate these final marks automatically.
Absent evidence, hold-to-expiration remains unavailable rather than using an
arbitrary last quote. Expired IBKR option data is not guaranteed recoverable.

## Durable position history

Schema version 2 extends the collector database in place. Existing version-1
price bars, contracts, fills and observations are preserved. The latest existing
position observation is migrated into the saved position register.

- `portfolio_state` retains account/contract quantity, raw average cost, first
  and last observations and any observed transition to flat.
- `position_observations` records quantity/cost changes, including a zero quantity
  when a **complete verified** inventory no longer contains a previous holding.
- `portfolio_captures` records the timestamp of the last complete inventory.
  Partial, stale and disconnected observations cannot close saved positions.
- Contracts, executions, UTC execution times, prices and collection diagnostics
  remain in the same SQLite file. `final_marks` separates terminal-price evidence
  from ordinary bars.

A disappeared position establishes only an observed flat state. It does not
establish a sell price, fill, realised P&L or win. Unknown entries remain visible
in the journal. Data is isolated by account; reusing a contract ID across accounts
does not merge their trade results.

The desktop writes complete verified inventory observations and fills recovered
when a position is selected. Enable **Collect price history** in Settings for
continuous fill discovery and minute-price backfill. The same
[collector](TRADE_HISTORY_COLLECTOR.md) can run from the command line with
`--execution-timezone` when TWS times omit the login timezone. Collection and
broker-history limits remain visible in the analysis.

All historical observation/analysis data now belongs to this database. The
existing order-submission safety journal retains its established format and
independent fail-closed recovery behavior. No order authority or durable safety
state is migrated as a side effect of adding the dashboard.

## Verification

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m mypy
.venv/bin/python -m ruff check src tests
```

`tests/test_trade_analysis.py` verifies grouping, quantities, corrections,
scale-ins and sequencing. `tests/test_journal_dashboard.py` verifies migration,
closed-position persistence, account isolation, metrics, filters and navigation.
`tests/test_journal_browser.py` renders all three views at 1500px and the 1120px
minimum desktop width. GUI tests need Qt/WebEngine and loopback socket access.
The existing order-management and source-safety suites remain required.

## Future calculator

The separate capital and position-sizing Calculator tab is recorded in the
[position sizing calculator note](POSITION_SIZING_CALCULATOR_NOTE.md). It is a
future feature, not part of this dashboard change.

## Analysis what-if levels

The Analysis chart always shows hypothetical stop and target levels derived
from the selected trade's quantity-weighted average entry price. Drag a level
or edit its percentage inline; Enter commits an edit and Escape restores it.
Up/Down on a level handle moves its price. These controls are local to the
current page, do not persist, and neither submit nor modify broker orders,
management drafts, or Dashboard settings.

Threshold prices use the unrounded percentage-derived values and are displayed
at currency precision. No crossing sequence or execution result is inferred
by this chart. Missing minutes remain unconnected. Low/high markers identify
observed extrema, not guaranteed executable prices. Capped vertical whiskers show the
full observed minute range at extrema and first threshold touches, with a small
mark on the closing line. Events sharing a minute use one whisker; these update
with threshold edits and resizing and do not intercept hover or dragging.
Price tooltips appear only
within 10 screen pixels of a close-price point or a connected segment, with
priority given to the stop/target drag surfaces. The corridor does not bridge
missing observations. Keyboard inspection remains available.

Stop/target dots identify each level's first observed minute independently,
using minute lows for the stop and minute highs for the target. A dot is plotted
on the hypothetical level at that minute; no sub-minute time or fill price is
interpolated. The two dots do not simulate a paired exit or assume that both
orders execute. Hover/focus identifies same-minute ordering uncertainty and
incomplete history. Dots disappear when a level was not observed and update
while editing or dragging. Exact touches tolerate machine-precision numeric
representation differences.
