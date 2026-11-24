# Full manual QA plan and end-user sign-off checklist

Prepared **2026-10-29** from the current application source. This is an **unexecuted** plan: every box starts unchecked. Preparation did not run the application, contact TWS, place orders, or certify a release.

This covers the implemented desktop, local web workbench, Dashboard, Management, Analysis, demo modes, paper execution, collector and recovery flows. It is a finite source-based inventory, not a claim that every possible timing, broker behavior or input combination can be enumerated. Newly discovered behavior becomes a new case before sign-off. The future capital/position-sizing Calculator is out of scope until implemented.

## Required operator contract

**You, the end user, must perform and verify every applicable step below.** Reading the expected result, seeing an automated test pass, or accepting a developer's assurance does not check a manual test. Do not bulk-check sections. Check a case's **Do** only after performing it, and **Verify** only after personally comparing actual behavior with every expected condition. A checked Verify means PASS; record failures and gaps in the result log and leave Verify unchecked.

When a case lists independent inputs, modes, directions, action families or fixture variants, create a separate result-log row for **each**. One passing variant cannot cover the others. After a failed attempt, reconcile and reset the fixture before the next variant. Every test is mandatory to resolve: unavailable fixtures are BLOCKED, unavailable natural events are NOT OBSERVED, and unimplemented controls are a recorded product gap. NOT APPLICABLE requires a specific scope reason and reviewer agreement; it cannot hide a failed supported flow.

Modes: **D** = deterministic demo, **R** = read-only paper TWS, **P** = explicitly opted-in paper execution, **M** = market-dependent observation, **E** = engineering-assisted disposable fixture/fault injection. A D pass never counts as P/M evidence. E cases need a developer to provide an isolated fixture/harness; the app currently has no user-facing deterministic fault injector. Leave those cases BLOCKED until available. Do not tamper with the active order journal, active database or real transport to manufacture faults.

### Run identity — complete before testing

- [ ] Tester name: __________; run ID: __________; start/end date: __________.
- [ ] Git commit: __________; local diff/build: __________; app/Python/API/TWS versions: __________.
- [ ] OS, screen sizes/scaling, hardware, input devices and accessibility tools: __________.
- [ ] Mode, exact **paper** account (private evidence) / redacted alias (shared evidence): __________.
- [ ] TWS loopback endpoint/port, snapshot/execution client, observer client and collector client: __________.
- [ ] Market session, Europe/London time **and UTC**, quote quality/permissions, routing and precaution settings: __________.
- [ ] Execution journal and history DB paths, backup location, fixture dataset and saved-preference state: __________.
- [ ] Create a writable copy of this checklist for this build; keep earlier run results instead of resetting them.

### Paper safety and reusable fixtures — required before P/M cases

- [ ] Personally confirm TWS's simulated-trading indicator and intended DU account before each test group. Never execute this checklist against live funds.
- [ ] Start with one app instance; keep precautions enabled; inspect exact account/contract and reviewed action before every confirmation. No global cancel or precaution bypass.
- [ ] Follow [acceptance setup, fixtures and price recipe](MANUAL_TWS_ACCEPTANCE.md#2-contracts-and-reusable-fixtures): C/P/N exact distinct contracts, E/X instrument contrasts, C1/C4/C5/C6/C7/C10 quantities, verified two-sided quotes and safe nonmarketable targets/stops for non-fill cases. Record all identity fields and actual market-rule increments. No fixed conId/expiry/strike is prescribed.
- [ ] Opening fixtures are manually entered **paper** buys, fully filled with no opening remainder before clean exit tests. Fixture quantity is total starting quantity, never an additional buy on an unreconciled old fixture.
- [ ] Have TWS Portfolio, Orders and Executions visible; expose IDs/permanent IDs, account/conId, action/type, quantities/remaining, prices, trail units/gap, TIF, OCA and Outside RTH.
- [ ] Before each case capture holdings, all exact-contract exits and latest executions; after action inspect TWS **and** app, refresh and compare again. A toast/disappearing row is not broker evidence.
- [ ] Stop the run immediately on duplicate/oversized sell, negative holding, external-order mutation, unexplained surviving sibling, false success or unlocked retry after uncertainty. Capture evidence and reconcile in TWS before continuing.
- [ ] Use the [cleanup protocol](MANUAL_TWS_ACCEPTANCE.md#12-cleanup-protocol) after each independent execution fixture: inspect exact test orders, deliberately cancel only test exits, verify terminal statuses, close only actual remaining holding, verify flat/no survivors, restore settings and preserve journal evidence.

### Launch recipes

Run from the repository root. Substitute your actual dedicated paper account; the placeholder below is not a fixture account.

```sh
# D: standard UI, no TWS required
.venv/bin/ibkr-options-manager-gui --demo-data
# D: persistent, separate simulated execution journal
.venv/bin/ibkr-options-manager-gui --demo-data --enable-paper-execution
# D: disposable named scenario; repeat for all six names in START-11
.venv/bin/ibkr-options-manager-gui --demo-data --demo-scenario convert
# R: default non-transmitting desktop
.venv/bin/ibkr-options-manager-gui --account DU1234567
# P: only for deliberately reviewed paper execution cases
.venv/bin/ibkr-options-manager-gui --account DU1234567 --enable-paper-execution
# R: one collector pass into a separate test database
.venv/bin/ibkr-options-manager collect --account DU1234567 --once --database /private/tmp/qa-option-history.sqlite3
```

Standard demo history resets per launch; standard demo **execution** journal persists separately. Named trailing scenarios use disposable journals and simulated execution automatically. To use real desktop/collector history together use the same intended DB as described in [collector documentation](TRADE_HISTORY_COLLECTOR.md); do not assume the desktop reads an arbitrary `--database` used by a separate collector.

## Coverage and run order

1. START/SET/INV in D, then R. Establish healthy verified reads before trading.
2. DASH/AN/DRAFT/PROJ/UX in D with representative E data fixtures.
3. EXEC/TRAIL/MKT in P, resetting fixtures between independent actions.
4. SAFE and the detailed acceptance supplement below; obtain real M observations and engineering assistance for E boundaries.
5. HIST and long-session checks; rerun affected UI and execution journeys after fixes.
6. Final evidence reconciliation and personal sign-off. No unchecked applicable case can be called passed.

Each section's mode is guidance; a case explicitly requiring TWS, a fault, or a fixture takes precedence. Use the existing [paper acceptance runbook](MANUAL_TWS_ACCEPTANCE.md) for exact execution mechanics and instrument setup. Current source outranks historical preview-only descriptions in older milestone documents; a contradiction is an issue, not permission to improvise an order.

## Startup, launch modes and shutdown

Mode: **D/R**.

### START-01 — First launch without saved account

- [ ] **Do:** In a disposable preferences profile, launch without --account and without TWS.
- [ ] **Verify:** App renders promptly; TWS unavailable dialog requests a DU account; no connection is attempted without it.

### START-02 — Valid retry

- [ ] **Do:** Enter the dedicated paper account, start paper TWS, then Retry once.
- [ ] **Verify:** Busy state ends with one terminal result; portfolio loads; dialog stays closed after success.

### START-03 — Invalid account entry

- [ ] **Do:** Independently try blank, whitespace, a live-format account, and malformed DU text, then a valid account.
- [ ] **Verify:** Invalid accounts cannot establish verified account authority; useful feedback appears; valid correction works.

### START-04 — Retry with TWS still unavailable

- [ ] **Do:** Use the correct paper account but leave TWS stopped; retry twice sequentially.
- [ ] **Verify:** Each bounded attempt ends visibly; no frozen app, retry storm or misleading success.

### START-05 — Remembered account

- [ ] **Do:** Save a paper account through the dialog, quit, then launch without --account.
- [ ] **Verify:** Saved account is prefilled; no credentials are requested or stored by the app.

### START-06 — Command-line precedence

- [ ] **Do:** With account A saved, launch --account for dedicated paper account B; verify selected identity before any action.
- [ ] **Verify:** Explicit account controls this launch; no A data or confirmation is reused for B.

### START-07 — Read-only launch

- [ ] **Do:** Launch normally against paper TWS with API read-only enabled; inspect all trading controls.
- [ ] **Verify:** Inventory and valid preview work; no placement, amendment or cancellation can be transmitted.

### START-08 — Execution opt-in

- [ ] **Do:** Launch paper TWS with precautions enabled and the app with --enable-paper-execution.
- [ ] **Verify:** Mode is visibly paper execution; opt-in alone does not bypass snapshot, ownership or confirmation gates.

### START-09 — Standard demo

- [ ] **Do:** Launch --demo-data with TWS stopped; visit all three views.
- [ ] **Verify:** SIMULATED DATA is prominent; deterministic sample history and positions appear; no TWS connection or order write occurs.

### START-10 — Demo execution persistence

- [ ] **Do:** Launch --demo-data --enable-paper-execution, acknowledge a bracket, quit and relaunch the same mode.
- [ ] **Verify:** Simulated orders reconcile from the separate demo journal; no paper history or paper execution journal changes.

### START-11 — Named demo isolation

- [ ] **Do:** Launch each of convert, working-trail, partial-fill, manual-cancel, closed-trail and no-bid with --demo-data --demo-scenario; quit and relaunch each.
- [ ] **Verify:** TSLA scenario opens Management; each launch resets its disposable execution example; labels remain simulated.

### START-12 — Explicit contract launch

- [ ] **Do:** Launch with a valid --con-id, then an absent contract ID; try an invalid demo conId separately.
- [ ] **Verify:** Valid contract opens Management for that exact ID; absent identity cannot borrow another position's snapshot; invalid demo ID exits with an explanation.

### START-13 — Invalid launch arguments

- [ ] **Do:** Use --help; try unknown flag, invalid numeric argument, and --demo-scenario without --demo-data.
- [ ] **Verify:** Help is usable; invalid commands fail clearly without silently launching execution.

### START-14 — Normal quit and reopen

- [ ] **Do:** Quit from Dashboard, Management and Analysis separately, then reopen.
- [ ] **Verify:** Process, local server and observers stop; durable records survive; no automatic order action occurs on restart.

### START-15 — Quit with edit or review pending

- [ ] **Do:** Close the window while a local edit or unconfirmed review exists; reopen.
- [ ] **Verify:** No unconfirmed action executes; stale review cannot be restored as authority to send.

### START-16 — Quit during connection

- [ ] **Do:** Close during startup or refresh, then relaunch.
- [ ] **Verify:** No zombie window or permanently occupied client prevents a subsequent clean connection; no broker write is implied.

## Settings and defaults

Mode: **D/R**.

### SET-01 — Open and cancel

- [ ] **Do:** Open Settings, edit every field, then Cancel; repeat with Escape and close control.
- [ ] **Verify:** No settings refresh, broker write or accidental confirmation; focus returns to a sensible trigger.

### SET-02 — Connection settings

- [ ] **Do:** On dedicated paper setup set correct Account, Port, Client ID and Timeout; choose Refresh with settings.
- [ ] **Verify:** One refresh uses the reviewed settings; old preview is invalidated; Saved feedback appears only after successful completion.

### SET-03 — Wrong endpoint settings

- [ ] **Do:** Independently use unused port, occupied client ID, unavailable account and short timeout.
- [ ] **Verify:** Clear bounded failure; old snapshot cannot stay actionable; correct settings recover.

### SET-04 — Invalid numeric settings

- [ ] **Do:** Try blank, zero, negative, fraction and very large port/client/timeout values; inspect accepted values after save.
- [ ] **Verify:** Invalid values are rejected or visibly normalized; no hidden unsafe endpoint/client selection or crash.

### SET-05 — Preset lists

- [ ] **Do:** Set targets 20,40,60 and losses 25,30; create more rows than either list length.
- [ ] **Verify:** New rows use validated defaults and repeat the final value; existing rows retain intentional edits.

### SET-06 — Invalid presets

- [ ] **Do:** Independently save blank lists, repeated commas, text and out-of-range percentages; try Build Draft.
- [ ] **Verify:** Malformed defaults cannot create a partial or valid-looking executable draft; correction restores use.

### SET-07 — Default STP

- [ ] **Do:** Select STP, save, then create a new draft.
- [ ] **Verify:** New protective legs are STP; inactive offset controls do not leak into orders.

### SET-08 — Default STP LMT percent

- [ ] **Do:** Select STP LMT with valid percent offset, save, create a draft and inspect review.
- [ ] **Verify:** Stop type, offset unit and rounded limit match selection; limit is below trigger.

### SET-09 — Default STP LMT dollars

- [ ] **Do:** Repeat using dollars; switch units and inspect labels and calculated prices.
- [ ] **Verify:** Dollar and percent semantics remain explicit; a unit switch cannot silently reuse a differently interpreted executable price.

### SET-10 — Invalid offset settings

- [ ] **Do:** Try blank, zero, negative, 100% and larger, nonfinite and nonnumeric offsets.
- [ ] **Verify:** Invalid choice blocks saving/review as applicable with explanation; previous valid input cannot be sent accidentally.

### SET-11 — Existing draft defaults

- [ ] **Do:** Create a draft, change global stop defaults, refresh settings and revisit the draft.
- [ ] **Verify:** Existing draft keeps its stop configuration; saving settings alone never changes working broker orders.

### SET-12 — Last draft removal

- [ ] **Do:** Remove every draft row, change global defaults, then add a new row.
- [ ] **Verify:** New empty-position draft inherits the new defaults rather than a stale per-position choice.

### SET-13 — Settings restart scope

- [ ] **Do:** Save account and layer defaults, quit and reopen; record each field's persistence.
- [ ] **Verify:** Paper account persists; session-only defaults are identified as such; no assumption that layer defaults persist without implementation support.

### SET-14 — Settings storage failure

- [ ] **Do:** ENGINEERING: use disposable preferences storage that fails on save, then submit valid settings.
- [ ] **Verify:** Visible save failure; no false Saved state or silent account switch using stale data; normal profile remains intact.

## Inventory, selection and live observation

Mode: **D/R; TWS changes use paper fixtures**.

### INV-01 — Verified empty portfolio

- [ ] **Do:** Refresh a complete empty dedicated paper portfolio.
- [ ] **Verify:** Explicit no-position state; responsive refresh/navigation; no execution controls for an invented position.

### INV-02 — Failed empty read

- [ ] **Do:** Disconnect before an inventory read completes.
- [ ] **Verify:** Unavailable or unverified state differs from a verified empty portfolio; saved holdings are not falsely closed.

### INV-03 — Select each position

- [ ] **Do:** Select every eligible demo/paper position from Dashboard and sidebar.
- [ ] **Verify:** Correct account, conId, expiry, strike, right, multiplier, currency, trading class and local symbol; selection highlight and header agree.

### INV-04 — Similar contracts

- [ ] **Do:** Hold fixtures with same symbol but different right/strike/expiry/class; alternate selection.
- [ ] **Verify:** Drafts, history, quotes, orders and confirmations stay scoped to exact account/conId; no symbol-only matching.

### INV-05 — Unsupported holdings

- [ ] **Do:** Using existing paper holdings or an engineering fixture, inspect stock, short, fractional, FOP, BAG and unverified options separately.
- [ ] **Verify:** Only verified positive integral single-leg OPT holdings become eligible; unsupported records remain non-actionable.

### INV-06 — Header arithmetic

- [ ] **Do:** Compare Held/total, Available, Average price, Last bid/ask and realised P&L with snapshot and TWS.
- [ ] **Verify:** Basis is premium per unit; multiplier is applied once; missing values show unavailable rather than invented zero.

### INV-07 — External reservation explanation

- [ ] **Do:** Open Available/existing-exits explanation with an external standalone exit and then a coherent external OCA pair.
- [ ] **Verify:** Exact reserved quantities and inspect-only orders are explained; OCA pair counts quantity once.

### INV-08 — Fully reserved position

- [ ] **Do:** Select a position whose full quantity is reserved by coherent exits.
- [ ] **Verify:** Available is zero without a spurious error; no extra draft allocation or takeover of external exits.

### INV-09 — Over-reserved/conflicting position

- [ ] **Do:** Create a controlled paper/engineering fixture with exits exceeding holding.
- [ ] **Verify:** Conflict is visible; execution fails closed rather than clipping or guessing reservation.

### INV-10 — First observed arrival

- [ ] **Do:** On an empty portfolio manually buy and fully fill one eligible paper option.
- [ ] **Verify:** Verified arrival appears and initial selection is useful; unverified arrival is never auto-enabled.

### INV-11 — Additional observed arrival

- [ ] **Do:** With C selected and edited, manually buy P in paper TWS.
- [ ] **Verify:** New row/indicator appears without hijacking C or losing its draft; Dashboard and sidebar agree.

### INV-12 — Selected quantity increase

- [ ] **Do:** With a draft open manually increase the exact holding and basis.
- [ ] **Verify:** Change notice preserves intent; old confirmation is invalid; accepting update uses verified new quantity/basis.

### INV-13 — Selected quantity decrease

- [ ] **Do:** Reduce paper position under controlled cleanup rules while draft exceeds new availability.
- [ ] **Verify:** Overallocated draft cannot send; notice makes the change clear; explicit refreshed state never conceals excess allocation.

### INV-14 — Other-position change

- [ ] **Do:** Change a different holding while current position has unsaved edits.
- [ ] **Verify:** Current identity and edits remain coherent; other inventory updates without affecting current confirmation authority.

### INV-15 — Position disappears

- [ ] **Do:** Fully close a fixture manually with no app exits outstanding; observe then refresh.
- [ ] **Verify:** Position becomes observed flat only after complete inventory; no fill price or win is invented from disappearance.

### INV-16 — Observer disconnect

- [ ] **Do:** Disconnect idle paper TWS while viewing each screen; then reconnect.
- [ ] **Verify:** Health becomes stale/disconnected; armed actions invalidate; retry/refresh restores only freshly verified authority.

### INV-17 — Rapid selection

- [ ] **Do:** Switch C/P/N rapidly during loading and background updates.
- [ ] **Verify:** Final selected identity owns all displayed fields; no old-response overwrite or hidden order action.

### INV-18 — Repeated refresh

- [ ] **Do:** Refresh repeatedly while healthy, then during reconnect.
- [ ] **Verify:** Busy feedback terminates; no duplicate subscriptions, multiplied inventory, stale success or accidental order resend.

### INV-19 — Order-only change

- [ ] **Do:** Manually change/cancel a paper app order without changing position, then wait and refresh if needed.
- [ ] **Verify:** Protection change is detected without requiring quantity change; actions require coherent new review; record update latency.

### INV-20 — Closed-session selection

- [ ] **Do:** Close an app-managed position and select it in session history.
- [ ] **Verify:** Read-only sold rows remain inspectable; no active management of zero holding; durable saved trade can open through Dashboard after restart.

## Dashboard, metrics and closed-trade table

Mode: **D; edge fixtures E; real reconciliation R**.

### DASH-01 — Default landing and navigation

- [ ] **Do:** Launch standard demo, visit Positions then Dashboard.
- [ ] **Verify:** Dashboard is default; switching views is predictable; no execution authority survives navigation.

### DASH-02 — Demo fixture inventory

- [ ] **Do:** Use a clean standard demo history dataset; count history examples and open holdings.
- [ ] **Verify:** 13 seeded examples comprise eight matched closed trades, four demo holdings and one unknown-entry holding; Closed trades excludes open/unknown entries.

### DASH-03 — Metric formulas

- [ ] **Do:** From matched fills independently calculate wins/losses/flats, gross realised P&L, average win/loss and achieved R:R.
- [ ] **Verify:** Win rate excludes flats; R:R is average win divided by absolute average loss; gross figures exclude fees.

### DASH-04 — No trades

- [ ] **Do:** ENGINEERING: open an empty isolated history database.
- [ ] **Verify:** Honest empty table/chart; win rate and undefined R:R unavailable; no NaN, fabricated win or misleading curve.

### DASH-05 — Only wins/losses/flats

- [ ] **Do:** ENGINEERING: test all-win, all-loss, all-flat and one-trade datasets independently.
- [ ] **Verify:** Counts and win-rate denominator are correct; R:R unavailable without both wins and losses; no divide-by-zero.

### DASH-06 — Open and partial exclusions

- [ ] **Do:** Use open, partly sold, unknown entry, missing close date and unreconciled fixtures separately.
- [ ] **Verify:** Closed table and realised summary exclude unsupported results; disappearance alone never counts as a win.

### DASH-07 — Multiple currencies

- [ ] **Do:** ENGINEERING: load matched results in two currencies.
- [ ] **Verify:** Money totals/curves and R:R remain separately labelled; no silent FX conversion or mixed money sum.

### DASH-08 — Dip and peak averages

- [ ] **Do:** Independently calculate worst/best returns for complete known-entry paths, including post-sale bars.
- [ ] **Verify:** Correct eligible denominator; missing/gapped paths excluded; post-sale observations can affect excursion metrics without altering actual P&L.

### DASH-09 — Metric help

- [ ] **Do:** Open each available metric help with pointer and keyboard.
- [ ] **Verify:** Formula, exclusions and units are readable; tooltip does not hide vital controls and can be dismissed.

### DASH-10 — Weekly sparklines

- [ ] **Do:** Inspect twelve-week demo/engineering data with insufficient weeks and gaps.
- [ ] **Verify:** Correct independently scaled decorative series; insufficient samples remain gaps; no hover/focus controls or fake connected history.

### DASH-11 — Cumulative daily curve

- [ ] **Do:** Compare chart with two closes on one UTC day and closes separated by several days.
- [ ] **Verify:** Same-day P&L combines once; cumulative values agree with fills; spacing reflects elapsed days; unknown close dates excluded.

### DASH-12 — Curve pointer and touch

- [ ] **Do:** Hover, click and available trackpad/touch points, then move away and press Escape.
- [ ] **Verify:** Correct date, day P&L and cumulative value; tooltip dismisses; values/signs remain readable at edges.

### DASH-13 — Curve keyboard

- [ ] **Do:** Tab to curve; use arrows, Home, End, tooltip links and Escape.
- [ ] **Verify:** Each available point can be inspected; focus is visible; keyboard does not scroll unexpectedly or trap user.

### DASH-14 — View trades filter

- [ ] **Do:** On a curve day choose View trades; repeat for another day and currency.
- [ ] **Verify:** Only that UTC close date/currency is listed; caption/count agree; summary cards remain all-history.

### DASH-15 — All dates reset

- [ ] **Do:** Filter then choose All dates; navigate away/back and record filter behavior.
- [ ] **Verify:** Full closed table returns; no stale date/currency filter silently hides unrelated trades.

### DASH-16 — Table content

- [ ] **Do:** Compare each demo closed row to fills and chart.
- [ ] **Verify:** Identity, entry/exit times, quantity, actual gross result, price sequence and coverage correspond to that trade episode.

### DASH-17 — View a closed trade

- [ ] **Do:** Open View for each representative win, loss, flat, gap and same-minute case.
- [ ] **Verify:** Correct saved entry opens Analysis, including positions closed before launch; no historical record becomes execution-eligible.

### DASH-18 — Active positions overview

- [ ] **Do:** Click each supported active position on Dashboard; inspect an unsupported fixture.
- [ ] **Verify:** Supported row opens exact Management position; unsupported stays disabled; no selected-quote-derived portfolio-wide P&L appears.

### DASH-19 — Large history

- [ ] **Do:** ENGINEERING: load a large isolated history; scroll, filter, inspect chart and open a late row.
- [ ] **Verify:** No missing or duplicated records, unusable scroll or wrong-trade action; record responsiveness with dataset size.

### DASH-20 — Data refresh while filtered

- [ ] **Do:** Collect a new closed paper trade while a day filter is active, then refresh/navigate.
- [ ] **Verify:** Totals/table/filter remain internally coherent; new entry not duplicated; old tooltip cannot open a different row.

## Position Analysis and interactive what-if chart

Mode: **D; special history fixtures E**.

### AN-01 — Management Analysis round trip

- [ ] **Do:** For each active holding switch Management → Analysis → Management.
- [ ] **Verify:** Same exact holding; local analysis edits never alter management draft or broker orders.

### AN-02 — Closed trade management boundary

- [ ] **Do:** Open a historical closed trade and inspect Management navigation.
- [ ] **Verify:** Closed history cannot supply trading snapshot; no action is enabled on an unrelated currently open re-entry.

### AN-03 — Repeated entries selector

- [ ] **Do:** Select two separate flat-to-flat entries of the same contract.
- [ ] **Verify:** Correct episode dates, bought quantity, fills and P&L; shared contract prices do not merge episodes.

### AN-04 — Analysis summary

- [ ] **Do:** Independently recompute weighted entry, mean minute closes, best/worst return and money values.
- [ ] **Verify:** Formula uses total bought quantity and verified multiplier; actual closed gross P&L stays separate from hypothetical values.

### AN-05 — Scale-in and scale-out

- [ ] **Do:** Use a trade with multiple buys and sells; inspect entry and hypothetical path start.
- [ ] **Verify:** Weighted entry uses matched buys; full-size path starts after final buy minute; actual cash result uses all matched fills.

### AN-06 — Entry-minute exclusion

- [ ] **Do:** Use a bar containing the first/final buy minute with extreme prices.
- [ ] **Verify:** Pre-fill prices in that minute are excluded from the hypothetical path and extrema.

### AN-07 — Post-sale path

- [ ] **Do:** Inspect a trade whose premium rises or falls after its actual exit.
- [ ] **Verify:** Price path continues through captured observations; hypothetical result changes without rewriting actual realised result.

### AN-08 — Missing and unknown data

- [ ] **Do:** Open unknown-entry, no-price-history and known-gap examples separately.
- [ ] **Verify:** Unavailability and collection limits are explicit; no invented entry time, zero return, fill or complete coverage.

### AN-09 — Time axis and gaps

- [ ] **Do:** Inspect missing minutes, session gaps and a multi-day trade; hover near each gap.
- [ ] **Verify:** Elapsed UTC spacing is correct; paths and tooltip hit corridor do not bridge absent data.

### AN-10 — Single/flat/zero bar

- [ ] **Do:** ENGINEERING: load one price point, constant series and valid zero bids separately.
- [ ] **Verify:** Usable scales and correct labels; no crash or division error; zero is not confused with missing data.

### AN-11 — Pointer inspection

- [ ] **Do:** Hover close-price points and within/outside the documented 10-pixel line corridor.
- [ ] **Verify:** Only relevant point/segment tooltip appears; distant pointer does not select arbitrary point; drag controls have priority.

### AN-12 — Keyboard price inspection

- [ ] **Do:** Tab into price chart; inspect points using available arrows/Home/End and dismiss.
- [ ] **Verify:** Correct timestamp, price and derived result; visible focus; point inspection works without a mouse.

### AN-13 — Default hypothetical levels

- [ ] **Do:** Open Analysis without editing and inspect stop/target lines and labels.
- [ ] **Verify:** Derived from selected weighted entry; clearly hypothetical and independent from active orders; displayed currency precision does not imply market-tick execution.

### AN-14 — Inline level editing

- [ ] **Do:** Edit each stop/target percent, press Enter, repeat then Escape.
- [ ] **Verify:** Enter commits local valid value; Escape restores prior value; lines, values, dots and whiskers update together.

### AN-15 — Drag stop and target

- [ ] **Do:** Drag each handle up/down including toward chart edges.
- [ ] **Verify:** Correct level moves smoothly; no price-tooltip interference, unintended page drag or broker write.

### AN-16 — Keyboard level adjustment

- [ ] **Do:** Focus each handle and use Up/Down; tab away and back.
- [ ] **Verify:** Price/percent move coherently; accessible label describes control; no keyboard-only dead end.

### AN-17 — Invalid what-if inputs

- [ ] **Do:** Try blank, text, extreme/negative values and nonfinite values in each available level editor.
- [ ] **Verify:** Invalid state handled visibly without broken chart or stale misleading result; valid correction recovers; no order action.

### AN-18 — First touches

- [ ] **Do:** Use paths that touch only stop, only target, both at different minutes and neither.
- [ ] **Verify:** Each dot represents that level's first observed minute low/high touch; absent touch has no dot; no paired-exit simulation.

### AN-19 — Same-minute touches

- [ ] **Do:** Use demo same-minute ambiguity case and focus/hover both markers.
- [ ] **Verify:** Uncertain ordering is stated; no invented sub-minute ordering, execution price or winner.

### AN-20 — Range whiskers and extrema

- [ ] **Do:** Inspect extrema and touch bars before/after changing thresholds and resizing.
- [ ] **Verify:** Capped whiskers show actual minute high/low; shared-minute events use one; they do not intercept chart controls.

### AN-21 — What-if reset

- [ ] **Do:** Change chart levels, navigate/reload and reopen trade.
- [ ] **Verify:** Page-local levels reset as documented; Dashboard thresholds, drafts and orders are unchanged.

### AN-22 — Observed exit and final marks

- [ ] **Do:** Inspect trades with an actual exit, illustrative final-session mark and no final mark.
- [ ] **Verify:** Entry dashed/observed exit dotted; final mark labelled estimate; missing expiration evidence unavailable; no official settlement/exercise claim.

### AN-23 — Fills and position changes

- [ ] **Do:** Inspect tables for partial buys/sells, manual quantity changes and complete inventory-to-flat.
- [ ] **Verify:** Exact evidence and timestamps agree; observed flat is distinct from a matched closing fill.

### AN-24 — Corrected/ambiguous executions

- [ ] **Do:** ENGINEERING: use revised execution, leading sell, oversell and simultaneous opposite-side fills.
- [ ] **Verify:** Revisions do not double-count; unsupported ambiguous history withholds result and retains raw evidence.

### AN-25 — Account isolation

- [ ] **Do:** Using separate dedicated paper profiles with same conId, open Analysis/history in each.
- [ ] **Verify:** Account-specific episodes and P&L never merge; stale row ID from another account cannot open its trade.

### AN-26 — Optional entry-timing controls

- [ ] **Do:** If this build exposes entry-timing stop/target controls, vary them rapidly and navigate away/back; otherwise record NOT APPLICABLE with screenshot.
- [ ] **Verify:** Valid thresholds affect only research insight; stale async response cannot overwrite newer settings; absent controls are not invented steps.

## Draft layers and local planning

Mode: **D/R**.

### DRAFT-01 — Empty draft

- [ ] **Do:** Select an eligible unreserved position and inspect before Add/Build.
- [ ] **Verify:** Draft stays empty until explicit creation; no orders created automatically by selecting/refreshing.

### DRAFT-02 — Build draft

- [ ] **Do:** Build using known available quantity and valid target/stop defaults.
- [ ] **Verify:** Rows have deterministic integer quantities and intended prices; no broker state changes.

### DRAFT-03 — Build again

- [ ] **Do:** With existing edited draft, try Build Draft again.
- [ ] **Verify:** Existing rows are preserved; no duplicate rows or overwritten work.

### DRAFT-04 — Add rows

- [ ] **Do:** Add first, second and more rows than presets; approach full available quantity.
- [ ] **Verify:** New row feedback occurs once; defaults sensible; cannot exceed supported quantity/layer constraints silently.

### DRAFT-05 — Remove rows

- [ ] **Do:** Delete first, middle, last and only row in separate cases.
- [ ] **Verify:** Only selected local row disappears; surviving quantities/prices remain; no automatic redistribution or broker cancellation.

### DRAFT-06 — Remove while overallocated

- [ ] **Do:** Create invalid total, then remove one row to restore validity.
- [ ] **Verify:** Removal remains possible; valid survivors are preserved; review recovers without restart.

### DRAFT-07 — Split available

- [ ] **Do:** For holding 7 assign only 6 across three rows; choose split all available.
- [ ] **Verify:** Allocation becomes 3/2/2 with deterministic remainder; all 7 accounted for, subject to reservations.

### DRAFT-08 — Split assigned

- [ ] **Do:** On same holding with 2/2/2 assigned choose split assigned; repeat uneven assigned total.
- [ ] **Verify:** Only assigned total is split; unassigned remains unassigned; no hidden allocation to external reservations.

### DRAFT-09 — Reservation-aware draft

- [ ] **Do:** Use C10 with coherent external reservation 5 and app allocation 2/1/1.
- [ ] **Verify:** Only 5 available; 4 assigned leaves 1 unassigned; external pair counted once and never adopted.

### DRAFT-10 — Edit target

- [ ] **Do:** Change one target by typing/pasting and blur/Enter; inspect all other rows.
- [ ] **Verify:** Only intended row and dependent local projections change; no TWS amendment.

### DRAFT-11 — Edit draft loss signs

- [ ] **Do:** Try draft loss +20%, 0%, -20% and compare premium with basis.
- [ ] **Verify:** Positive loss lowers stop; zero is entry trigger; negative loss raises stop; labels distinguish active signed return semantics.

### DRAFT-12 — Bulk draft stops

- [ ] **Do:** Open Set all draft stops, enter common value, apply then cancel a second edit.
- [ ] **Verify:** Intended draft rows update only; cancellation restores prior values; no active-order writes.

### DRAFT-13 — Stop type and offset

- [ ] **Do:** Switch draft STP↔STP LMT; edit percent and dollar gap; review exact rounded prices.
- [ ] **Verify:** Hidden fields never leak previous type/units; limit is valid and below trigger; labels explain amount semantics.

### DRAFT-14 — Tick and band boundary

- [ ] **Do:** With a verified market rule use prices below/at/above a tick or price-band boundary; blur and review.
- [ ] **Verify:** New target/trigger round up and stop-limit limit down per planner; exact reviewed tick survives display-percentage rounding.

### DRAFT-15 — Quantity validation

- [ ] **Do:** Independently try blank, 0, -1, 1.5, held+1 and huge integer; then valid 1.
- [ ] **Verify:** No fractional, negative, truncated or overflow order; clear invalid allocation and usable correction.

### DRAFT-16 — Numeric input validation

- [ ] **Do:** For each price/percent/offset editor try whitespace, letters, NaN, Infinity, 1e309, 1,25, 1,000.00, $5, Unicode minus and emoji.
- [ ] **Verify:** UI rejects paste or shows explicit validation; no nonfinite value, silent economic reinterpretation or stale previous value sent.

### DRAFT-17 — Equivalent decimals

- [ ] **Do:** Enter 1, 1.0, 1.00 and a long tick-boundary decimal in separate attempts.
- [ ] **Verify:** Economically equivalent valid values review consistently; no float drift between local display and server plan.

### DRAFT-18 — Price relationships

- [ ] **Do:** Try zero/negative stop, stop at/above target, positive valid stop above basis and stop near current bid.
- [ ] **Verify:** Invalid relationships block; valid above-basis stop permitted where supported; immediate-trigger warning is clear before send.

### DRAFT-19 — Position-specific drafts

- [ ] **Do:** Edit C, switch to P and edit, then return to C.
- [ ] **Verify:** Separate intended drafts/configurations retained within session; no cross-contract confirmation.

### DRAFT-20 — Preview determinism

- [ ] **Do:** Repeat local preview/review without changing state, then wait past snapshot freshness.
- [ ] **Verify:** Same valid input produces same prices; stale snapshot cannot authorize send or be silently refreshed by pure planning.

### DRAFT-21 — Unassigned quantities

- [ ] **Do:** Test partially and fully allocated drafts, alone and with active/external exits.
- [ ] **Verify:** Unassigned quantity is explicit; actual supported submission gates are consistent with current source, including permitted partial allocation.

### DRAFT-22 — Refresh with invalid edits

- [ ] **Do:** Enter invalid field, Refresh and change selection in separate attempts.
- [ ] **Verify:** No accidental send; handling of retained/reset draft is clear; refreshed availability cannot leave an executable oversized plan.

## Action review, projections and confirmation

Mode: **D for rehearsal; P for transmission proof**.

### PROJ-01 — Draft projections

- [ ] **Do:** Hand-calculate target and stop outcomes for unequal quantities and verified basis/multiplier.
- [ ] **Verify:** Projected P&L and P&L at STP match rounded reviewed prices; stops are not described as guaranteed maximum losses.

### PROJ-02 — Partial realised inclusion

- [ ] **Do:** Use a verified sold layer plus remaining bracket draft; repeat with missing realised report.
- [ ] **Verify:** Verified realised contribution included exactly once; unknown contribution keeps total unavailable rather than zero.

### PROJ-03 — Projection arrows

- [ ] **Do:** Increase/decrease target and stop, delete/add layer and leave values unchanged in separate checks.
- [ ] **Verify:** Gain/loss direction and unsigned differences are meaningful; unchanged state neutral; no reversed loss arrow.

### PROJ-04 — Trail projection layout

- [ ] **Do:** Inspect trail-only, bracket-only, mixed, pending draft and bracket-to-trail staged review.
- [ ] **Verify:** Trail-only/conversion uses one card; bracket/mixed states retain relevant two cards; price uses limit if present, trigger otherwise.

### PROJ-05 — Cancel projection

- [ ] **Do:** Stage cancellation, cancel that staged action and repeat with confirmed paper cancellation.
- [ ] **Verify:** Projection hidden while cancellation-only action reviewed; cancellation never claims realised P&L.

### PROJ-06 — Review identity and actions

- [ ] **Do:** For each action inspect exact account/contract, quantity, old→new prices, order types, TIF, OCA and risk text.
- [ ] **Verify:** Review matches actual scope and includes cancellations/replacements; nothing is represented as a guaranteed fill.

### PROJ-07 — No-op active edit

- [ ] **Do:** Open review without changing a working price; start a real edit then restore original.
- [ ] **Verify:** No-op cannot create unintended amendment or misleading successful-edit message.

### PROJ-08 — Cancel staged action

- [ ] **Do:** Stage every action family then use Cancel changes/Back, Escape or dialog close where available.
- [ ] **Verify:** No broker writes; normal workspace recovers; old confirm authority is revoked.

### PROJ-09 — Fresh review deadline

- [ ] **Do:** For EACH action family listed below Review, wait at least 11 seconds, then Confirm.
- [ ] **Verify:** Ten-second server deadline blocks send; fresh review required; countdown is readable and not sole enforcement.

### PROJ-10 — Double click and Enter

- [ ] **Do:** For EACH paper write family double-click confirm/press Enter repeatedly while busy, then refresh.
- [ ] **Verify:** At most one intended operation; exact TWS IDs and executions prove no duplicate; browser reload does not replay POST.

### PROJ-11 — Invalidate after review

- [ ] **Do:** For EACH action family change selection, settings, quantity, basis, relevant order or connection before Confirm.
- [ ] **Verify:** Old action cannot write; specific reason and supported fresh-review recovery appear.

### PROJ-12 — Acknowledged versus filled

- [ ] **Do:** Send a supported paper order; inspect immediate feedback before execution and after full fills.
- [ ] **Verify:** Sell order sent/acknowledged never means filled; unknown follow-up is persistent warning, not transient success.

### PROJ-13 — Feedback lifetime

- [ ] **Do:** Trigger invalid input, broker failure, successful edit, refresh and settings save; reload and begin new edit.
- [ ] **Verify:** Errors remain beside relevant controls; success belongs to correct action; Successfully edited resets after about 2.5s and new edit interrupts it.

### PROJ-14 — Cancel unsent active edits

- [ ] **Do:** Edit multiple active prices, use Cancel changes before staging, then repeat with an invalid field.
- [ ] **Verify:** Observed broker prices and read-only quantities restore; reset sends nothing; no local edited value remains armed.

### PROJ-15 — Mixed active and draft work

- [ ] **Do:** With active brackets and unsent drafts edit both, review available actions, cancel and return.
- [ ] **Verify:** Review scope is explicit; choosing a new-layer action cannot silently submit amendments, and vice versa; untouched prices remain exact.

### PROJ-16 — Scroll and review

- [ ] **Do:** Scroll to final layer, stage/review/confirm or cancel; refresh and switch C/P then back.
- [ ] **Verify:** Management scroll is preserved/clamped per session/account/contract; essential confirmation remains reachable.

## Paper bracket creation, fills and amendment

Mode: **P; races M/E**.

### EXEC-01 — Single bracket

- [ ] **Do:** Prepare C1 using acceptance price recipe; review and confirm one layer.
- [ ] **Verify:** Exactly SELL LMT + protective SELL STP/GTC with same quantity and unique OCA type 2 group; broker evidence verified.

### EXEC-02 — Four brackets

- [ ] **Do:** Prepare C4 with targets +20/+40/+60/+80 and loss 25%; confirm once.
- [ ] **Verify:** 8 SELL legs, 4 OCA pairs reserving 4 contracts; correct exact identity/rounded prices; precautions preserved.

### EXEC-03 — Uneven six-layer cases

- [ ] **Do:** Independently run C5 allocation 2/1/1/1 and C6 allocation six ones.
- [ ] **Verify:** Correct quantities, unique groups and counts; no lost remainder, duplicated quantity or hidden last row.

### EXEC-04 — Stop-first acceptance

- [ ] **Do:** Observe creation sequence including any held protective leg or TWS Transmit prompt.
- [ ] **Verify:** Target not sent ahead of required accepted protection; hold/rejection prevents continuation; no bypassed precaution.

### EXEC-05 — STP LMT creation

- [ ] **Do:** Repeat with stop-limit protection and valid percent then dollar offset.
- [ ] **Verify:** Reviewed trigger and lower limit, correct type/TIF/Outside RTH; no implied guarantee of execution after trigger.

### EXEC-06 — Target fill

- [ ] **Do:** Use acceptance J06 and wait for actual target execution.
- [ ] **Verify:** Exact filled amount and sibling cancellation/reduction reconciled; unrelated layers unchanged; actual fills determine result.

### EXEC-07 — Stop fill

- [ ] **Do:** Use acceptance J08 and wait for actual stop execution.
- [ ] **Verify:** Exact stop execution and sibling behavior reconciled; fill can differ from trigger; no extra sell or false profit.

### EXEC-08 — Stop-limit trigger without fill

- [ ] **Do:** Observe controlled eligible paper case per J10.
- [ ] **Verify:** Triggered-but-unfilled state visible and still reserved; no claim position closed or stop guarantees protection at limit.

### EXEC-09 — Partial fill

- [ ] **Do:** Observe or inject target/stop partial fill and OCA proportional reduction.
- [ ] **Verify:** Filled/remaining quantity and reservation match exact broker evidence; unsupported management blocked; no oversell.

### EXEC-10 — Target-only amendment

- [ ] **Do:** Edit only active target, review and confirm.
- [ ] **Verify:** Same owned order identity; changed target acknowledged; untouched stop retains exact broker price.

### EXEC-11 — Stop-only amendment

- [ ] **Do:** Edit active signed return -20%, 0%, +20% using safe non-triggering choices.
- [ ] **Verify:** Intended rounded stop amended only after confirmation; signed return interpretation correct; target unchanged.

### EXEC-12 — Multi-price amendment

- [ ] **Do:** Edit several layers and confirm review of all changes.
- [ ] **Verify:** Only changed owned legs amended; per-leg results visible; partial failure cannot be blanket success.

### EXEC-13 — Common active stops

- [ ] **Do:** Set all stops using percent then exact premium; reopen after apply/review.
- [ ] **Verify:** Exact tick preserved through rounded display percentages; all intended changes reviewed; no immediate write from local edit.

### EXEC-14 — Raise to break-even

- [ ] **Do:** Have one stop below basis, one at basis and one above; choose B/E.
- [ ] **Verify:** Only lower triggers raised; higher trigger never lowered; limit below basis is not called guaranteed break-even fill.

### EXEC-15 — Active stop-limit changes

- [ ] **Do:** Edit permitted offset/type settings and compare exact limits and existing trigger.
- [ ] **Verify:** Correct supported amendment; unsupported conversion blocked; no stale offset or unintended target change.

### EXEC-16 — Delete one pair

- [ ] **Do:** Stage Delete on one active layer; confirm and refresh.
- [ ] **Verify:** Only its two journal-owned legs terminal cancelled; holding retained; other pairs unchanged; quantity released only on verified evidence.

### EXEC-17 — Cancel all exits

- [ ] **Do:** Confirm Cancel all exits with multiple app pairs.
- [ ] **Verify:** Exactly owned exits cancelled sequentially; holding unchanged; no replacement; partial failure reports completed count and survivors.

### EXEC-18 — Hide cancelled row

- [ ] **Do:** After verified cancellation remove row from view, refresh and restart.
- [ ] **Verify:** Display-only removal sends nothing; durable safety evidence remains; hidden row never resurrects an executable order.

### EXEC-19 — Regular and extended session

- [ ] **Do:** Run eligible paper case in regular hours and separately supported extended session, recording routing and times.
- [ ] **Verify:** Actual accepted/held state and Outside RTH agree with supported policy; flag alone not counted as a fill observation.

### EXEC-20 — Delayed/frozen/missing market data

- [ ] **Do:** Using available paper setup or engineering fixture inspect review and actions in each quote condition.
- [ ] **Verify:** Quote quality visible; missing/frozen/stale bid not current zero; fresh-bid actions block; permitted orders-only cancellation handled separately.

## Trailing conversion and active trail management

Mode: **P; ratchets/fills M; demo examples D**.

### TRAIL-01 — Convert brackets to trail

- [ ] **Do:** Run acceptance J01 from four verified pairs with valid percent distance, no offset.
- [ ] **Verify:** All 8 old legs terminal cancelled first; one owned SELL TRAIL 4/GTC; no MKT or overlapping protection orders.

### TRAIL-02 — Convert with unassigned

- [ ] **Do:** Use C7 with three quantity-1 pairs and four unassigned; convert.
- [ ] **Verify:** Six old legs cancelled; one trail 7, not 3; review includes all eligible available quantity.

### TRAIL-03 — Retain external reservation

- [ ] **Do:** Use C10 external exit reserving 5 and app brackets 4; convert.
- [ ] **Verify:** External IDs/prices unchanged; app trail 5 including one unassigned; total reservation remains 10.

### TRAIL-04 — Dollar distance semantics

- [ ] **Do:** Use valid $100 distance/$25 gap with multiplier 100, or documented scaled safe amounts.
- [ ] **Verify:** Quoted distances 1.00/0.25 before required rounding; review and TWS show no factor-of-100 error.

### TRAIL-05 — Percentage limit trail

- [ ] **Do:** Convert with 10% distance/5% gap where current premium permits.
- [ ] **Verify:** One TRAIL LIMIT; initial trigger and fixed rounded quoted-price gap match review; gap is not a continuously recomputed percent.

### TRAIL-06 — No-bid conversion

- [ ] **Do:** Use no-bid demo then paper/engineering unavailable-bid fixture.
- [ ] **Verify:** Conversion blocked clearly before cancellation/submission; existing protection untouched.

### TRAIL-07 — Profitable ratchet

- [ ] **Do:** Observe favorable premium movement then reversal on working trail.
- [ ] **Verify:** Trigger ratchets favorably without falling with premium; actual fill/remaining quantity is reconciled; absent move marked NOT OBSERVED.

### TRAIL-08 — Distance rule switch

- [ ] **Do:** Amend percent→dollars then dollars→percent with review each time.
- [ ] **Verify:** Same permanent/order IDs and quantity/GTC; only intended active distance rule; no leftover second rule.

### TRAIL-09 — Gap-only amendment

- [ ] **Do:** After actual ratchet change only limit gap.
- [ ] **Verify:** Observed current ratcheted stop retained; exact fixed offset changes; no reset to entry or obsolete initial stop.

### TRAIL-10 — Trail type switch

- [ ] **Do:** Remove gap TRAIL LIMIT→TRAIL, then add gap to switch back.
- [ ] **Verify:** Same owned identity and reviewed state; rejection/uncertain ack locks management rather than claiming success.

### TRAIL-11 — Common trail trigger

- [ ] **Do:** Set all stops to a valid premium below fresh bid, then try equal/above bid.
- [ ] **Verify:** Valid distance derived from fresh bid and retains gap; invalid trigger blocks without losing inputs.

### TRAIL-12 — Trail B/E

- [ ] **Do:** Raise below-entry trail stop; repeat with already higher ratcheted stop.
- [ ] **Verify:** No lowering of current stop; existing gap preserved; B/E trigger does not promise fill at basis.

### TRAIL-13 — Invalid trail form

- [ ] **Do:** Independently try blank/zero/negative distance, >=100%, off-tick dollars, gap giving nonpositive limit.
- [ ] **Verify:** Invalid state cannot review; valid empty gap means TRAIL; positive valid gap means TRAIL LIMIT.

### TRAIL-14 — Delete and cancel all trail

- [ ] **Do:** Run row Delete and toolbar Cancel all on separate fresh fixtures.
- [ ] **Verify:** Exactly owned trail terminal cancelled; holding retained and unprotected status clear; no replacement.

### TRAIL-15 — Part-filled trail

- [ ] **Do:** Use partial-fill scenario and observed/injected partial paper fill.
- [ ] **Verify:** Actual remaining trail quantity visible; unsupported full partial P&L remains unavailable; no misleading zero or second full-size exit.

### TRAIL-16 — Closed trail

- [ ] **Do:** Use closed-trail demo then actual fully filled paper trail.
- [ ] **Verify:** Read-only last trigger/derived limit distinguished from weighted actual fill; P&L only with exact complete matching reports.

### TRAIL-17 — Second overlapping trail

- [ ] **Do:** Try to stage another trail while one already works.
- [ ] **Verify:** No duplicate overlapping trail; unsupported active set blocks before any cancellation or send.

### TRAIL-18 — Manual cancellation

- [ ] **Do:** Cancel owned trail manually in TWS; observe without a position change, refresh and restart.
- [ ] **Verify:** Missing order is not sold; CHECK TWS/uncertainty persists until supported exact evidence; no automatic replacement.

### TRAIL-19 — Non-USD limitation

- [ ] **Do:** Use existing non-USD option or isolated fixture and attempt trailing conversion.
- [ ] **Verify:** USD-only limitation explained; no order sent; missing fixture marked BLOCKED.

## Market exits and market-order lifecycle

Mode: **P; rapid fills/cancellation M/E**.

### MKT-01 — Whole-position exit

- [ ] **Do:** Run acceptance J03: C7 with 2/2/2 app brackets and one unassigned; Exit position now.
- [ ] **Verify:** 6 legs cancelled and verified before exactly one SELL MKT/GTC 7; fills prove flatness; no old exits survive.

### MKT-02 — One-layer exit

- [ ] **Do:** With several active layers choose Sell now on one layer, then exit remainder separately.
- [ ] **Verify:** Only selected pair cancelled and its current layer quantity sold; later whole-position action uses actual remaining holding.

### MKT-03 — Exit working trail

- [ ] **Do:** Run T09 with owned trail.
- [ ] **Verify:** Trail terminal cancelled before one MKT for actual held quantity; no overlapping trail and market sell.

### MKT-04 — Unbracketed exit availability

- [ ] **Do:** Inspect empty-exit holding before buying fixture solely for this test; compare J02.
- [ ] **Verify:** Current build lacks toolbar control without active pair/trail: record BLOCKED product gap, never claim UI pass from service test.

### MKT-05 — External order blocks full exit

- [ ] **Do:** With external reservation choose whole-position exit.
- [ ] **Verify:** No adoption/cancellation of external order or full-holding MKT on top of reservation; reason visible.

### MKT-06 — Market estimate

- [ ] **Do:** Inspect market review with usable, delayed, frozen, stale and missing bid fixtures.
- [ ] **Verify:** Bid estimate explicitly approximate, never a MKT limit; invalid bid unavailable; no guaranteed price or P&L claim.

### MKT-07 — Working market row

- [ ] **Do:** When a paper MKT remains working or via engineering fixture inspect row.
- [ ] **Verify:** Owned MKT row shows remaining quantity, disabled approximate bid and separate partial fills; disappearance does not prove execution.

### MKT-08 — Market cancellation

- [ ] **Do:** On cancellable app-owned MKT stage trash, Cancel changes once, then review and Confirm.
- [ ] **Verify:** Shared review and deadline; exact owned standalone order only cancelled; cancellation/fill race not presented as guaranteed prevention.

### MKT-09 — Fill during cancel

- [ ] **Do:** Observe/inject MKT filling between review/check and cancellation.
- [ ] **Verify:** Actual fills win over stale remaining quantity; uncertainty visible; no duplicate sell or false cancelled result.

### MKT-10 — Full market completion

- [ ] **Do:** Wait for exact complete MKT fills; inspect current and closed session history, then restart.
- [ ] **Verify:** Actual weighted fill replaces estimate; recorded quantity/P&L retained; reports absent means pending, not guessed.

### MKT-11 — Position changes after cancellations

- [ ] **Do:** ENGINEERING: after final exit cancellation change held quantity/basis/fills or introduce order before MKT send.
- [ ] **Verify:** Replacement stops; completed cancellation count and send-attempt state explicit; no sale based on old quantity; protection gap visible.

### MKT-12 — Legacy missing quantity

- [ ] **Do:** ENGINEERING: inspect old MKT journal without requested quantity, using partial and complete terminal evidence separately.
- [ ] **Verify:** Partial evidence cannot invent total quantity; only exact terminal Filled plus complete matching fills can recover it.

## External orders, stale state, faults and recovery

Mode: **P for safe paper drills; E for deterministic faults**.

### SAFE-01 — External standalone and pair

- [ ] **Do:** Independently reserve with manual SELL LMT and coherent LMT/STP OCA pair.
- [ ] **Verify:** Remaining quantity reserved regardless of origin; paired legs counted once; inspect-only external orders never amended/cancelled.

### SAFE-02 — Malformed external orders

- [ ] **Do:** Use unequal OCA quantities, third leg, collisions and ambiguous statuses independently.
- [ ] **Verify:** Ambiguity blocks relevant new exits/conversion; app never guesses reservation or cleans external orders.

### SAFE-03 — Opening BUY conflict

- [ ] **Do:** Leave controlled nonmarketable paper opening BUY while staging exits.
- [ ] **Verify:** Conflict blocks new bracket/trail; manual cancellation and fresh verified state needed to review again.

### SAFE-04 — Exact identity mismatch

- [ ] **Do:** ENGINEERING: change each of account, conId, security type, expiry, strike, right, multiplier, currency and class independently.
- [ ] **Verify:** Each mismatch fails closed; no send or relabelling existing order/history.

### SAFE-05 — Policy and ownership mismatch

- [ ] **Do:** Independently change owned order TIF, client ID, grouping, quantity or type via controlled fixtures.
- [ ] **Verify:** Mismatch blocks management; app cannot adopt external lookalike or rewrite it to fit policy.

### SAFE-06 — Manual price change after review

- [ ] **Do:** Change exact stop, target and a different reviewed layer in separate paper attempts.
- [ ] **Verify:** Confirmation blocks stale set; no overwrite of manual price; old review cannot be revived by navigation.

### SAFE-07 — External same-quantity change

- [ ] **Do:** After conversion review change external price but keep same reserved quantity.
- [ ] **Verify:** Whole baseline change blocks conversion; unchanged reservation total is insufficient authority.

### SAFE-08 — Freshness expiry

- [ ] **Do:** Leave snapshot idle beyond configured max age; separately expire final confirmation.
- [ ] **Verify:** Stale evidence cannot authorize writes; explicit fresh read/review needed; local projection is not fresh broker truth.

### SAFE-09 — Disconnect before Confirm

- [ ] **Do:** Disconnect after Review for each action family.
- [ ] **Verify:** No write based on cached state; reconnect requires fresh review and does not auto-retry.

### SAFE-10 — Fill/manual sale after review

- [ ] **Do:** Use controlled paper fixture and cleanup protocol to reduce holding after review.
- [ ] **Verify:** Old quantity/basis/fill set invalidates action; no oversell or hidden cancellation of unrelated orders.

### SAFE-11 — One-sided bracket

- [ ] **Do:** Manually cancel only stop leaving target; refresh, close/reopen warning and restart.
- [ ] **Verify:** Surviving exact leg visible and contract locked; no auto-recreation, resend or false absence clearance.

### SAFE-12 — Verify orders exist

- [ ] **Do:** Use unresolved demo NVDA example and paper unresolved pair; select Verify for exact layer.
- [ ] **Verify:** Dialog scoped to selected layer; only fresh matching broker evidence can mark pair active; unrelated layers unchanged.

### SAFE-13 — Verify orders absent

- [ ] **Do:** Attempt explicit absence verification with surviving leg, incomplete reads, then complete exact absence and executions.
- [ ] **Verify:** Operator statement alone insufficient; reservations released only with complete supported proof; demo absence does not reseed after restart.

### SAFE-14 — Cancelled pair history

- [ ] **Do:** Cancel both legs manually, obtain exact terminal evidence, verify then hide row.
- [ ] **Verify:** Holding unchanged; cancellation differs from fill; no reinsertion/replacement; evidence survives restart.

### SAFE-15 — Precaution hold/rejection

- [ ] **Do:** Use controlled paper TWS precaution case F05 without disabling precautions.
- [ ] **Verify:** Held/rejected state truthful; no next risky leg after detected failure; no bypass/auto-transmit to pass test.

### SAFE-16 — Restart with unknown outcome

- [ ] **Do:** Terminate after possible broker write per F06; reopen with same journal/client.
- [ ] **Verify:** Durable intent/unknown lock retained; no automatic resend, cancel or replacement; exact fresh evidence required.

### SAFE-17 — Closed position with survivor

- [ ] **Do:** Run F08: zero holding but surviving app order, then restart.
- [ ] **Verify:** Orphan warning/recovery remains reachable even without portfolio row; no false safe/flat completion.

### SAFE-18 — Multiple instances

- [ ] **Do:** Run R12 with same dedicated journal/client; capture actual contention boundary.
- [ ] **Verify:** Safe connection or journal blocking; no lost entries or duplicate orders; client rejection alone does not prove lock test.

### SAFE-19 — Cancellation boundary faults

- [ ] **Do:** ENGINEERING: run I01/I02 independently for conversion, cancel-all and whole exit, including each leg direction.
- [ ] **Verify:** Completed cancellations counted exactly; later pairs/replacement untouched after failure; survivor and protection gap explicit across restart.

### SAFE-20 — Lost acknowledgement

- [ ] **Do:** ENGINEERING: run I03/I06 for cancel, MKT, trail and amendment independently.
- [ ] **Verify:** Unknown result durably locks; no automatic retry; complete exact terminal evidence can resolve only supported outcomes.

### SAFE-21 — Out-of-order events

- [ ] **Do:** ENGINEERING: run I04 with delayed/reordered/duplicate callbacks, late warnings, held/rejected stop and fill before target send.
- [ ] **Verify:** No false success, double accounting or later unsafe send; chronological trace matches phase.

### SAFE-22 — Partial fills with failures

- [ ] **Do:** ENGINEERING: run I05 independently for target, stop, trail and MKT with rejection/cancel/disconnect afterward.
- [ ] **Verify:** Actual filled/remaining quantities reserved correctly; unsupported management gated; duplicate execution does not double-count result.

### SAFE-23 — Journal write failures

- [ ] **Do:** ENGINEERING: run I07 against disposable journal before intent and after accepted write.
- [ ] **Verify:** Before-write error sends nothing; after-write failure preserves durable blocking recovery; original active journal untouched.

### SAFE-24 — Missing completeness evidence

- [ ] **Do:** ENGINEERING: run I08 separately for order/execution barriers, market rules, identity and P&L reports.
- [ ] **Verify:** Relevant action blocked; unrelated history retained; P&L pending when missing; orders-only read rules respected.

### SAFE-25 — Crash boundaries

- [ ] **Do:** ENGINEERING: run I09 after PREPARED, every send, every acknowledgement and receipt replacement.
- [ ] **Verify:** Exact boundary recorded; restart no resend; no loss of possible-order evidence.

### SAFE-26 — Unknown price-update acknowledgement

- [ ] **Do:** ENGINEERING: reproduce an unknown amendment that exposes the I checked TWS checkbox; leave it unchecked, then check after inspecting actual old price and any Transmit hold; separately supply mismatching fresh evidence.
- [ ] **Verify:** Required acknowledgement cannot be bypassed; the checkbox alone never establishes broker truth or authorizes retry on mismatched/uncertain evidence; only the documented verified recovery path can proceed.

### SAFE-27 — Final pre-replacement failure

- [ ] **Do:** ENGINEERING: run I10 with changed quantity/cost/fill set and unusable required bid separately.
- [ ] **Verify:** Conversion/exit stops before replacement; accurate cancelled count/send-attempt report; no hidden protection assumption.

## Collector, durable history, files and command-line tools

Mode: **R; destructive data faults only isolated E fixtures**.

### HIST-01 — Collector is separate

- [ ] **Do:** Open desktop without collector, then start collector explicitly against same intended history database.
- [ ] **Verify:** Desktop does not claim to collect minute bars itself; collector uses own nonzero client and verified paper account.

### HIST-02 — One-pass collection

- [ ] **Do:** Run documented collect --once --database on disposable path with paper account.
- [ ] **Verify:** Compact truthful result; exact contracts, BID minute bars, fills and observations persist; no broker writes.

### HIST-03 — Continuous collection

- [ ] **Do:** Run normal collector over several passes with desktop open; stop via Ctrl-C.
- [ ] **Verify:** Bounded sequential requests and >=60-second interval; no duplicate fills/bar minutes; desktop remains usable; clean shutdown.

### HIST-04 — CLI validation and help

- [ ] **Do:** Run --help for root, probe, snapshot and collect; try missing account, invalid flags/values and colliding client ID.
- [ ] **Verify:** Clear usage/error without writes; invalid CLI cannot enable live or hidden order path.

### HIST-05 — Read-only probe and snapshot

- [ ] **Do:** Follow READ_ONLY_PROBE.md and SNAPSHOTS.md against dedicated paper TWS; inspect redacted result.
- [ ] **Verify:** Only verified read evidence; account/contract selection exact; no placement/modification/cancellation; diagnostics protect identifiers.

### HIST-06 — Read-only collection

- [ ] **Do:** Run collector with API read-only enabled.
- [ ] **Verify:** History may collect without disabling precautions/read-only; history cannot supply execution snapshot.

### HIST-07 — Collector disconnect/retry

- [ ] **Do:** Disconnect during a pass and reconnect for a later pass.
- [ ] **Verify:** PARTIAL/BLOCKED and errors truthful; --once returns 2 on errors; failed partial batch not published or cursor advanced.

### HIST-08 — Permissions and pacing

- [ ] **Do:** Use natural missing historical entitlement or controlled throttling fixture.
- [ ] **Verify:** Failure recorded, retry bounded on later pass; no zero-filled history or aggressive immediate retry loop.

### HIST-09 — Overlap/revisions

- [ ] **Do:** Collect same minute/fills twice, then supply revised bar and execution corrections in isolated fixture.
- [ ] **Verify:** One bar per conId/basis/minute; latest vendor revision replaces bar; duplicate fills idempotent; raw revisions retained and analysis resolves them.

### HIST-10 — Timezones and DST

- [ ] **Do:** ENGINEERING: supply explicit-zone times, zone-less time with correct --execution-timezone, ambiguous/nonexistent DST and unknown formats.
- [ ] **Verify:** Unambiguous UTC only; raw ambiguous evidence retained; configured zone cannot rewrite already stored UTC time.

### HIST-11 — Current minute exclusion

- [ ] **Do:** Collect across a minute boundary and inspect saved timestamps.
- [ ] **Verify:** Unfinished minute excluded; saved high/low/close use BID basis; valid zero preserved; no fabricated open/volume/ticks.

### HIST-12 — Long gap backfill

- [ ] **Do:** ENGINEERING or scheduled outage: resume after long gap.
- [ ] **Verify:** One-day sequential backfill plus latest-day attempt; failures remain pending; empty acknowledgement is empty evidence, not complete synthetic bars.

### HIST-13 — Sold and expired tracking

- [ ] **Do:** Sell a tracked paper holding, continue collector; inspect preloaded expired fixture.
- [ ] **Verify:** Tracking continues after sale; bounded expiry requests may be expired_unverified; saved data retained; no recovery guarantee or invented final settlement.

### HIST-14 — Desktop history restart

- [ ] **Do:** Record complete inventory and selected fills, stop/reopen desktop and collector.
- [ ] **Verify:** Saved closed trades available; no duplicate fills, lost positions or execution-authority migration.

### HIST-15 — Incomplete inventory persistence

- [ ] **Do:** ENGINEERING: use partial/stale/disconnected inventory after saved holding.
- [ ] **Verify:** Saved holding is not falsely marked flat; only complete verified disappearance records zero observation.

### HIST-16 — Schema migration

- [ ] **Do:** ENGINEERING: copy version-1 history fixture, open current app and inspect prices/fills/positions.
- [ ] **Verify:** In-place upgrade preserves old evidence; latest existing position observation migrates; execution safety journal untouched.

### HIST-17 — Database errors and recovery

- [ ] **Do:** ENGINEERING: use missing-parent/read-only/locked/corrupt isolated database variants.
- [ ] **Verify:** Clear storage/analysis failure, no false empty success or broker write; usable normal database recovers without losing durable orders.

### HIST-18 — Backup and restore

- [ ] **Do:** With collector stopped copy isolated history DB and restart app against supported restored setup.
- [ ] **Verify:** Saved trades/results preserved; backup does not require deleting order journal/lock; account data protected.

### HIST-19 — Privacy and paths

- [ ] **Do:** Inspect preference/history/journal/log locations and shared diagnostic copies.
- [ ] **Verify:** Account ID may persist locally as documented; credentials absent; shared evidence redacted; demo data separate from paper files.

### HIST-20 — History versus management P&L

- [ ] **Do:** Compare matched-fill gross Dashboard result with broker-reported management result for same paper trade.
- [ ] **Verify:** Fee/report conventions labelled; legitimate gross versus reported differences explained; one screen's estimate not used to certify another.

## Desktop usability, accessibility and stability

Mode: **D/R; supported OS/hardware only**.

### UX-01 — Window sizes

- [ ] **Do:** Inspect Dashboard, Management and Analysis at 1500px, documented 1120px minimum, maximized and resized height.
- [ ] **Verify:** No overlap/truncated warning; all fields/charts/final layer/action controls reachable; resize does not change economic values.

### UX-02 — Display scaling

- [ ] **Do:** Use available Retina/standard display and supported OS scaling; move window between displays.
- [ ] **Verify:** Readable text, crisp charts and usable pointer hit targets; drag coordinates and tooltip placement remain correct.

### UX-03 — Keyboard-only full flow

- [ ] **Do:** Use Tab/Shift+Tab, arrows, Space, Enter and Escape for navigation, settings, draft, review and cancellation.
- [ ] **Verify:** Visible logical focus; meaningful labels; no trap or accidental order confirmation; deliberate final activation required.

### UX-04 — Dialog focus

- [ ] **Do:** Open every dialog with pointer and keyboard, tab to first/last element, close and reopen.
- [ ] **Verify:** Focus contained sensibly and returns to trigger; background cannot trigger hidden action; Escape/Enter behavior safe.

### UX-05 — Non-color status

- [ ] **Do:** Inspect success, blocked, pending, loss/profit and stale states in grayscale or reduced color perception.
- [ ] **Verify:** Text/icons identify status and sign; no essential distinction relies on green/red alone.

### UX-06 — Accessible labels

- [ ] **Do:** With available screen reader inspect navigation, inputs, icon buttons, chart controls and feedback.
- [ ] **Verify:** Meaningful names, units and state; warnings announced sensibly; decorative sparklines excluded from interaction.

### UX-07 — Tooltip and scroll collision

- [ ] **Do:** Hover edge buttons/metrics, scroll and open dialogs near viewport boundaries.
- [ ] **Verify:** Tooltips stay readable, do not block confirmation or chart drag, and dismiss normally.

### UX-08 — Busy feedback

- [ ] **Do:** Trigger slow select/refresh/retry/review; try repeated activation.
- [ ] **Verify:** Spinner only on relevant asynchronous control, no permanently stuck busy state, no duplicate writes; errors restore usable controls.

### UX-09 — Input ergonomics

- [ ] **Do:** Use select-all, paste, arrow stepping, decimal typing, tab blur and Enter in every numeric editor.
- [ ] **Verify:** Editing does not jump caret unexpectedly, silently commit wrong field or submit a different action; labels stay visible.

### UX-10 — Long identities and messages

- [ ] **Do:** ENGINEERING: long local symbol/account alias and detailed failure text.
- [ ] **Verify:** Important account/contract/action info remains inspectable; error wrapping does not hide recovery or final confirm.

### UX-11 — Shorter content scroll

- [ ] **Do:** Scroll a six-row position, switch to short content and back; simulate unavailable browser session storage.
- [ ] **Verify:** Offset clamps sensibly; unavailable storage does not block review; no scroll leakage across account/contracts.

### UX-12 — Long session and date change

- [ ] **Do:** Leave app/collector open across trading/UTC date change with working GTC orders; revisit old history.
- [ ] **Verify:** No resend or DAY conversion; persisted evidence retained; unavailable old TWS executions not invented; timings remain unambiguous.

### UX-13 — Repeated navigation soak

- [ ] **Do:** Repeat all view switches, modal opens and refreshes for at least 30 minutes; record cycle count and hardware.
- [ ] **Verify:** No blank window, accumulating duplicate rows, stale identity or growing observer/retry storm; record timing/memory symptoms.

### UX-14 — Suspend/resume

- [ ] **Do:** Sleep/wake computer with idle paper app, and separately with an unconfirmed review; reconnect.
- [ ] **Verify:** Freshness/connection reverified; expired confirmation cannot send; no silent replay or false healthy stale state.

### UX-15 — Unexpected local page reload

- [ ] **Do:** Reload embedded view through supported controls if exposed, or relaunch without modifying broker state.
- [ ] **Verify:** Session state/feedback coherent; no POST replay or lost durable uncertainty; absent reload control recorded, not bypassed.

### UX-16 — External content boundary

- [ ] **Do:** Use existing external links if any and inspect unsupported navigation via isolated engineering check.
- [ ] **Verify:** Embedded app stays within intended local origin; no uncontrolled remote page gains trading controls or local session authority.

## Mandatory paper acceptance supplement

The cases above cover every currently identified UI action and supporting flow. The detailed paper-TWS runbook adds exact order sequences and failure phases. **Also execute every applicable case/variant in that runbook**, even where a master case summarizes it. Evidence may be reused only when the exact build, fixture, steps and expected observations match.

For each runbook case, check each original numbered step as it is performed using a per-step result record (`case.step.variant`). For table cases split each independent action/input into numbered step records. Do not just check the case after reading it. The list below is the completion ledger; check it only after every underlying step and expected outcome passes. Record unresolved gaps separately.

- [ ] **J01** — Four brackets → profitable trailing stop → close
- [ ] **J02** — Buy seven, exit immediately without brackets
- [ ] **J03** — Whole-position exit includes unassigned contracts
- [ ] **J04** — Sell one layer, then sell the remainder
- [ ] **J05** — Delete one and delete all keep the holding
- [ ] **J06** — Target fill cancels only its sibling
- [ ] **J07** — Convert after one layer has filled
- [ ] **J08** — Stop fill and OCA sibling behavior
- [ ] **J09** — Uneven quantities and six-layer submission
- [ ] **J10** — Stop-limit creation, edits and non-fill
- [ ] **J11** — Break-even and common stop edits
- [ ] **J12** — Draft controls stay local
- [ ] **J13** — Split assigned versus all available
- [ ] **T01** — Convert four pairs to TRAIL LIMIT using 10% trail, 5% limit gap.
- [ ] **T02** — Fresh conversion using $100 trail distance and $25 gap, if m=100 and premium permits; otherwise record an explicit valid scaled amount.
- [ ] **T03** — On a working trail, change percentage distance to a valid dollar distance; then dollar to percent.
- [ ] **T04** — Edit only the limit gap after a favorable move has ratcheted the stop.
- [ ] **T05** — Remove offset to switch TRAIL LIMIT → TRAIL; add valid offset to switch back.
- [ ] **T06** — Use Set all stops on the working trail with a premium trigger below fresh bid; then Raise stops to B/E when feasible.
- [ ] **T07** — In Set all stops on a trail, enter a trigger equal to bid and above bid; repeat with unavailable bid if reproducible.
- [ ] **T08** — Delete trail, then separately repeat with toolbar Cancel all exits.
- [ ] **T09** — Fresh working trail: Exit position now.
- [ ] **T10** — Fresh C7 with only 3 quantity-1 brackets; convert available position.
- [ ] **T11** — After a trail exists, try to stage another for the same contract.
- [ ] **O01** — C10: manual standalone SELL LMT 5; app brackets 2/1/1 (4 total), leaving 1 unassigned. Convert to trail.
- [ ] **O02** — Fresh C10: replace external standalone with a valid manually created LMT/STP OCA pair for 5; repeat O01.
- [ ] **O03** — With O01/O02 external orders present, choose Exit position now or try external row management.
- [ ] **O04** — Fresh C4: manual SELL LMT 4; attempt Build Draft/new bracket. Then change it to 3 in TWS and refresh.
- [ ] **O05** — Fresh C4: create an external OCA group with unequal leg quantities (e.g. target 2, stop 1), or a third leg, while all orders remain nonmarketable.
- [ ] **O06** — C4: leave an opening BUY LMT 1 below market working while staging exits.
- [ ] **O07** — Hold 2 C, 2 P and 2 N together; put an external nonmarketable exit on N. Submit/manage two layers on C, then P.
- [ ] **O08** — E2 then X2: create two brackets, edit stops, cancel, and close; inspect both instruments independently.
- [ ] **O09** — If a non-USD option is already available in paper, inspect it and attempt trailing conversion. Do not buy one solely to obtain this state.
- [ ] **R01** — Review a draft submission, price amendment, cancel, market exit and trail change in turn; wait at least 11 seconds, then try Confirm.
- [ ] **R02** — Review one active stop edit. Manually change that exact stop price in TWS before Confirm. Repeat with a target edit.
- [ ] **R03** — Review Exit position now/trailing conversion. Change a different reviewed layer's quantity or price in TWS.
- [ ] **R04** — C10/O01: review conversion; change the retained external order's price but keep reserved quantity 5.
- [ ] **R05** — Review an action; buy 1 more C in TWS and wait for its fill, changing quantity and basis.
- [ ] **R06** — Fresh C4: after review, manually sell 1 in TWS while app exits still exist, solely in paper. Immediately inspect/reconcile all outstanding exits.
- [ ] **R07** — Review a no-exit C7 MKT exit; double-click Confirm, press Enter repeatedly, then Refresh.
- [ ] **R08** — While editing C, switch to P or open Settings; return and inspect the review.
- [ ] **R09** — Manually cancel both legs of one app pair in TWS without changing position. Wait for observation; then Refresh if needed.
- [ ] **R10** — Manually cancel only the stop, leaving target working. Refresh, dismiss/reopen warning, restart app.
- [ ] **R11** — Manually change an app order's GTC to DAY if TWS permits.
- [ ] **R12** — Repeat submission in two app instances sharing the same paper journal and execution client ID. Record whether TWS refuses the second client first.
- [ ] **F01** — Connection unavailable and read-only gates
- [ ] **F02** — Disconnect before confirmation
- [ ] **F03** — Cancellation interrupted during conversion/exit
- [ ] **F04** — One leg cancelled/filled during bracket creation
- [ ] **F05** — TWS precaution hold or rejection
- [ ] **F06** — Process termination with possible broker writes
- [ ] **F07** — Recovery evidence must be real
- [ ] **F08** — Closed position, surviving order and restart
- [ ] **F09** — Partial fills and OCA reductions
- [ ] **V01** — Quantity: blank, 0, −1, 1.5, 5 against holding 4, a very long integer; then valid 1.
- [ ] **V02** — Price/percent: blank, whitespace, letters, `NaN`, `Infinity`, `1e309`, `1,25`, `1,000.00`, `$5`, Unicode minus `−5`, emoji.
- [ ] **V03** — Valid equivalences `1`, `1.0`, `1.00`; long decimal near a tick boundary; price just below/at/above a market-rule band boundary if available.
- [ ] **V04** — Stop 0, stop negative, stop equal/above target; valid stop at B/E and above entry but below target.
- [ ] **V05** — Draft loss −20%, 0%, +20%; active stop return −20%, 0%, +20%, inspecting labels each time.
- [ ] **V06** — STP LMT offset blank/0/negative, excessive gap, percent ↔ dollar switch; extremely low positive resulting limit.
- [ ] **V07** — Trail distance blank/0/negative/off-tick dollar amount; percent ≥100; offset making limit ≤0.
- [ ] **V08** — Common stop dialog: exact premium with many decimals, switch price/percent, save, reopen.
- [ ] **V09** — Settings presets: blank list, repeated separators, text, out-of-range percentages; remove last draft, change default STP↔STP LMT, recreate.
- [ ] **V10** — Review then Cancel, close dialog, reopen, press Escape/Enter, change selection and Refresh with unsaved/invalid fields.
- [ ] **U01** — Start on empty paper portfolio; buy C1 manually. Then buy P2 while C selected.
- [ ] **U02** — On selected C with an unsaved draft, manually buy 1 more; later reduce quantity in paper.
- [ ] **U03** — Disconnect/reconnect idle TWS and Refresh repeatedly.
- [ ] **U04** — Manually cancel an owned trail in TWS without changing holding. Wait for observer, then Refresh.
- [ ] **U05** — Run a positive bracket/trail case during supported regular hours and repeat in an eligible SPX extended session shown by TWS.
- [ ] **U06** — After full fills, inspect sold rows and session closed-position history; restart later and inspect available persisted history.
- [ ] **U07** — Keep app open across trading-date change; refresh old closed rows and any working GTC orders.
- [ ] **U08** — Narrow/resize window; use keyboard only to select, edit, review, Cancel and Confirm. Test scroll to final layer in C6.
- [ ] **U09** — Where the paper setup supplies delayed/frozen/unavailable quotes, open MKT projection, trail dialog and price editor.
- [ ] **U10** — If stocks, shorts, multi-leg spreads, futures options or fractional holdings are already present in the dedicated paper account, inspect inventory and try selection without opening more unsupported positions.
- [ ] **I01** — Fail cancellation of pair 2 after pair 1 has fully cancelled, before any cancel request for pair 2.
- [ ] **I02** — Cancel target of pair 2 but reject/omit cancellation of its stop, or reverse the legs.
- [ ] **I03** — TWS cancels both legs but drop only their acknowledgement to the app.
- [ ] **I04** — Deliver held/rejected/missing stop, fill between pre-target read and send, delayed/reordered/duplicate callbacks, late warning after rejection.
- [ ] **I05** — Deliver partial target/stop/trail/MKT fills, then rejection/cancel/disconnect before remaining completion.
- [ ] **I06** — Accept MKT/TRAIL/amendment at TWS; drop acknowledgement, then terminate app.
- [ ] **I07** — Isolated journal: deny intent write, then separately fail receipt persistence after accepted broker write.
- [ ] **I08** — Omit completed-order barrier, execution completion, market rule, contract field, or commission/P&L report independently.
- [ ] **I09** — Crash after PREPARED, after each send, after each acknowledgement, and after receipt replacement.
- [ ] **I10** — Fresh reads initially succeed; after final pair cancellation return a changed quantity/cost/fill set or unusable bid.

Known boundaries to resolve explicitly:

- **J02 / MKT-04:** Current toolbar exposes Exit position now only with active pairs or a working trail. Unbracketed exit is a BLOCKED product gap, despite a tested service path. Inspect availability before purchasing a fixture for it.
- **TRAIL-15 / AN-04:** Partial trailing management P&L can remain unavailable while historical matched-fill gross analysis follows its own documented calculation. Missing supported accounting must not display a fabricated zero.
- **TRAIL-18:** A manually missing/cancelled trail may remain CHECK TWS; absence of a complete user recovery path is a gap, never a passing fill or permission to delete safety evidence.
- **AN-26:** Some insight functions exist in code but may not have exposed Dashboard controls in this build. Test only controls actually exposed and record that boundary. No future Calculator flow is assumed.
- **I01–I10:** Deterministic fault cases need engineering assistance. Existing automated tests are supporting evidence, not a manual desktop acceptance pass.
- Natural stop/target/trail fills, ratchets, partial fills and eligible extended-hours executions remain NOT OBSERVED until the actual event occurs with recorded evidence. A happy path cannot substitute for a missing race/partial-fill branch.

## Per-case and per-step evidence — required

Copy this record for every case and independent variant. For a multi-action case create one step row per action, including cleanup. An expected rejection is PASS only if handling, broker state and recovery all match the stated result.

```text
Run / build / tester:
Case ID / variant / mode / fixture / timestamp (Europe/London and UTC):
Result: NOT RUN | PASS | FAIL | BLOCKED | NOT OBSERVED | NOT APPLICABLE
Setup: account alias, exact private conId/identity, held/basis, all orders/fills:
Step 1: action / expected / observed / status / evidence path:
Step 2: action / expected / observed / status / evidence path:
Step 3+: add one row per remaining action/input/verification:
App before/review/after screenshots:
TWS before/after permanent IDs, OCA groups, remaining and terminal evidence:
Executions, weighted fill, reports/P&L availability:
Refresh/restart outcome and duplicate/unrelated-order check:
Confirmed cancellations, surviving orders, replacement attempted? protection gap?:
Cleanup evidence (current holding and all test orders):
Issue / exact reproduction / severity / retest case and build:
Blocked/unobserved reason, required fixture/harness/session, owner and next action:
NOT APPLICABLE rationale and reviewer agreement, if used:
Personal verification initials/date:
```

Use local issue files under `.scratch/` with the repository's [issue-tracker conventions](agents/issue-tracker.md). Record expected versus actual behavior, reproduction, build/mode, exact private evidence references and redacted shared artifacts. A defect may affect several cases; link each affected case to the issue.

## Repeat matrix — individually recorded, never inferred

- [ ] For **each paper write family** (create bracket; target/stop/multi-leg amendment; cancel pair/all; layer/full MKT exit; convert trail; edit trail distance/gap/type/trigger; delete trail; cancel MKT) separately record valid confirm, cancel-before-confirm, deadline expiry, duplicate activation, changed broker state and disconnect-before-confirm. If not naturally reachable use E and record BLOCKED until available.
- [ ] For **each applicable editor** (quantity; draft target/loss; active target/return/price; stop-limit offset; trail distance/gap; common stops; connection numbers/presets; hypothetical levels) record valid, boundary, invalid, correction, blur, Enter, Escape and unit-switch behavior where those controls exist. A browser-refused paste is a recorded boundary, not evidence of server handling.
- [ ] For **each selectable identity family** record C/P/N isolation, available E/X instrument differences and account isolation. Non-USD/unsupported identity variants require existing holdings or isolated fixtures; do not open unsupported paper positions merely to populate the matrix.
- [ ] For **each execution outcome family** record pending/held, accepted working, partially filled, fully filled, cancelled, rejected, missing/unknown, conflicting and restarted unresolved states for every applicable order type. Mark impossible combinations specifically NOT APPLICABLE; missing natural events remain NOT OBSERVED.
- [ ] For **each major view/dialog** complete keyboard, focus, minimum-width/resize, empty/missing/error and busy feedback checks. Charts additionally need pointer/keyboard inspection, no-data/gap cases, resize and what-if interactions.
- [ ] Repeat relevant real-paper observations per supported session/quote quality, and repeat persistence/recovery after normal quit, process termination, reconnect and date change where applicable. Record each supported OS actually tested; do not claim untested platforms.

## Automated support and change verification

These commands are the project baseline, recorded separately from the manual checklist. Their success cannot check a manual box.

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m mypy
.venv/bin/python -m ruff check src tests
```

GUI tests need Qt/WebEngine and loopback access. Results/commit/log paths: __________. Test-suite preparation does not itself require running these commands; execute them when validating the identified build and after relevant fixes.

Documentation-only QA-plan verification checks case IDs, local links and acceptance-ledger completeness. No application behavior has been tested by creating this plan.

## Release decision and required personal sign-off

Fill counts from the **variant result log**, not merely top-level headings:

| Result | Count | Evidence / owner / remaining action |
| --- | --- | --- |
| PASS | | |
| FAIL | | |
| BLOCKED | | |
| NOT OBSERVED | | |
| NOT RUN | | |
| NOT APPLICABLE (agreed) | | |

- [ ] I personally performed every claimed step and verified each expected result; all independent variants have result records.
- [ ] Every applicable master case and acceptance-supplement case passed on the identified build; no unexecuted scenario is counted as passed.
- [ ] All discovered defects have issues and all fixes have affected-flow retests; critical duplicate/oversell, ownership, stale-state and recovery failures have zero unresolved exceptions.
- [ ] Final TWS reconciliation proves no unsafe surviving test orders, negative position or unexplained outcome. Current protection/flatness is verified, not inferred from the UI.
- [ ] History and execution evidence survive expected restarts; backups, preferences and changed TWS settings are reconciled; credentials/private account details are not in shared reports.
- [ ] Every blocked, unobserved or not-run branch is listed with owner and next action. If an applicable branch remains open, I label this **INCOMPLETE**, not fully QA passed.
- [ ] I understand paper success establishes only the tested paper behavior; it does not certify live stops/complex execution or authorize live transmission.

**Decision:** INCOMPLETE / FAILED / PASSED FOR IDENTIFIED PAPER BUILD: __________.

**End-user name/signature:** __________ **Date/time:** __________.

**Reviewer of evidence/scope exceptions:** __________ **Date:** __________.

## Source coverage map

| Implemented surface | Checklist sections | Source/evidence specification |
| --- | --- | --- |
| Launch modes, native lifecycle, remembered account | START, SET, UX | `app/main.py`, `app/web_window.py`, `app/account_preferences.py` |
| Local actions, inventory, drafts, management, review and feedback | INV, DRAFT, PROJ, EXEC, TRAIL, MKT, SAFE | `app/web/surface.py`, [paper execution](PAPER_EXECUTION.md), acceptance J/T/O/R/F/V/U/I |
| Dashboard, trade selector, curves, analysis what-if | DASH, AN, UX | `app/web/journal_view.py`, bundled chart JavaScript, [trade journal](TRADE_JOURNAL.md) |
| Historical matching, durable portfolio, bar collection | HIST, DASH, AN | `journal.py`, `trade_history.py`, `domain/trade_analysis.py`, [collector](TRADE_HISTORY_COLLECTOR.md) |
| Transport, snapshot, planner, execution safety persistence | SAFE, EXEC, HIST | [architecture](ARCHITECTURE.md), [snapshot](SNAPSHOTS.md), [planner](PLANNER.md), [acceptance](MANUAL_TWS_ACCEPTANCE.md) |

Paths in this table are relative to `src/ibkr_options_manager/` unless linked. Review this map and add cases whenever an action, supported state, persistence rule or recovery path changes.
