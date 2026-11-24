# IBKR Options Manager

Experimental, safety-first tooling for constructing protective stop and
profit-taking ladder orders for long single-leg options positions in
Interactive Brokers Trader Workstation (TWS).

The default mode is deliberately non-trading: connect to TWS in read-only mode,
display exact positions and working orders, and preview a validated laddered
OCA bracket plan for an open position. Coherent closing orders reserve their
remaining quantity regardless of origin; ambiguous orders block submission.

See [docs/PROJECT_BRIEF.md](docs/PROJECT_BRIEF.md) for the current requirements
and safety constraints. The reviewed architecture, safety gates, delivery
slices, and acceptance criteria for the first milestone are in
[docs/MILESTONE_1_PLAN.md](docs/MILESTONE_1_PLAN.md).
The implemented module map and current safety seams are documented in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Slice 0 is complete with a dependency-light
[read-only paper-TWS capability probe](docs/READ_ONLY_PROBE.md). It deliberately
contains no order-placement, modification, cancellation, or exercise path.
The passing, redacted environment evidence is recorded in the
[compatibility note](docs/compatibility/TWS_10_50_1e_API_10_45_1.md).

Slice 1 is complete with a pure deterministic
[exit-plan engine](docs/PLANNER.md). The domain package produces preview-only
closing intents and contains no IBKR or GUI dependency.

Slice 2 is complete with an official-API
[read-only coherent snapshot adapter](docs/SNAPSHOTS.md). Its deterministic
offline suite and redacted paper-TWS smoke test pass.

Slice 3 now has a runnable PySide6 desktop shell containing a local
StarHTML/StarUI [desktop workbench](docs/DESKTOP_PREVIEW.md). It provides
position inventory, draft layer controls, outcome projection, and a
chronological order review.

To rehearse the desktop workbench without TWS or market data, start it with
deterministic simulated positions:

```sh
.venv/bin/ibkr-options-manager-gui --demo-data
```

The simulated-data header is deliberately prominent and the process never
opens a TWS connection or exposes order transmission.

In **Settings → Layer defaults**, **All DTE** supplies the fallback LMT target
and STP loss percentages. Use **Add DTE range** to set overrides for inclusive,
non-overlapping ranges of days to expiry. DTE counts calendar days in New York
time, with expiration day counted as 0. The presets populate new draft layers
and Build Draft. Existing draft prices and working orders retain their values.

## Trade history collection

Enable **Collect price history** in the desktop **Settings** to save one-minute
option bid prices while the app is open. The setting is off by default and is
remembered across restarts. The read-only
[trade history collector](docs/TRADE_HISTORY_COLLECTOR.md) can also run from the
command line:

```sh
.venv/bin/ibkr-options-manager collect --account DU1234567
```

It retains tracked contracts after sale and retries history on reconnect.
The [trade dashboard and position Analysis tab](docs/TRADE_JOURNAL.md) use the
same database for prices, fills, position changes and saved closed holdings.
The normal desktop launch opens the dashboard; **Positions → Management**
retains the existing order workbench. Preview populated illustrative history with:

```sh
.venv/bin/ibkr-options-manager-gui --demo-data
```

## Paper execution (explicit opt-in)

The normal launch remains read-only. To expose the two-click paper submission
control, launch with:

```sh
.venv/bin/ibkr-options-manager-gui --account DU1234567 --enable-paper-execution
```

The desktop app remembers a paper account ID entered in Settings or the TWS
unavailable dialog. You can omit `--account` on later launches; an explicit
value overrides the remembered one. Without either, the dialog asks for a
paper account ID before any TWS connection attempt.

New bracket submission is intentionally blocked unless the fresh pre-send snapshot proves a
`DU` account, a loopback TWS connection, a complete/fresh position/contract/
quote/tick/order snapshot, API read-only mode explicitly **disabled**, and
coherent reservations for all existing selected-option closing orders.
Ungrouped SELL orders and complete target/stop OCA pairs reserve their verified
remaining quantity, including orders created outside this app. Only the
unreserved balance is eligible for new SELL LMT + SELL STP OCA pairs; changed
orders invalidate confirmation. For
journal-proven app-owned, complete active OCA pairs, **Sell now
(MKT)** is available as a separate two-confirmation paper-only experiment; it
cancels that layer's app-owned LMT/STP pair, verifies the cancellation, then
submits a standalone MKT without touching external orders. See
[paper-execution notes](docs/PAPER_EXECUTION.md).

The [full manual QA checklist](docs/MANUAL_QA_CHECKLIST.md) is the end-user
sign-off plan for every identified desktop action and flow, including Dashboard,
Analysis, settings, drafts, execution, history, accessibility and recovery.
It requires personally performed steps, verified expected results and separate
evidence for each variant; blocked or unobserved cases cannot count as passed.

The [manual paper-TWS acceptance suite](docs/MANUAL_TWS_ACCEPTANCE.md) provides
contract fixtures, exact quantities, bracket/trailing/market-exit journeys,
failure and recovery drills, invalid-input checks, and a copyable evidence log.
It distinguishes runnable desktop cases from conditional market observations
and failures requiring controlled injection.

Local verification from the repository root:

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m mypy
.venv/bin/python -m ruff check src tests
```

Use `.venv/bin/python -m pytest -q -m 'not gui'` for domain, transport,
journal and HTTP workbench checks, or `-m gui` for Qt/WebEngine checks. The full
command above includes both groups. Browser tests require loopback socket
access. Tests isolate preferences, journals and traces in temporary directories.
See [test suite audit](docs/TEST_SUITE_AUDIT.md) for the coverage rationale.
