from dataclasses import asdict, replace
from decimal import Decimal

from starlette.testclient import TestClient

from ibkr_options_manager.app.demo import DEMO_ACCOUNT
from ibkr_options_manager.app.demo_history import seed_demo_history
from ibkr_options_manager.app.web import StarUIWorkbench
from ibkr_options_manager.broker.read_only import (
    CapturedContract,
    CapturedExecution,
    CapturedPosition,
)
from ibkr_options_manager.domain import ObservedExecution
from ibkr_options_manager.journal import load_journal, summarize
from ibkr_options_manager.trade_history import Discovery, MinuteBar, TradeHistoryStore
from support.workbench import _demo_workbench, _trailing_scenario_workbench
from test_trade_history import ACCOUNT, CONTRACT, NOW

D = Decimal


def test_closed_position_refresh_saves_the_sell_for_dashboard(tmp_path, monkeypatch):
    workbench = _trailing_scenario_workbench(tmp_path, "convert")
    baseline = workbench._view_model.latest_snapshot()
    assert baseline is not None
    contract = baseline.contract
    con_id = contract.con_id
    buy = ObservedExecution(
        "buy.01",
        DEMO_ACCOUNT,
        con_id,
        11,
        "BOT",
        D(1),
        D("1.25"),
        "20261016 14:00:00 UTC",
        currency="USD",
    )
    sell = replace(
        buy,
        exec_id="sell.01",
        perm_id=12,
        side="SLD",
        price=D("1.75"),
        time="20261016 14:05:00 UTC",
    )
    workbench._demo_mode = False
    workbench._history_path = tmp_path / "closed-history.sqlite3"
    store = TradeHistoryStore(workbench._history_path)
    try:
        captured = CapturedContract(**asdict(contract))
        store.register(
            DEMO_ACCOUNT,
            Discovery(
                (captured,),
                (CapturedExecution(**asdict(buy)),),
                positions=(CapturedPosition(DEMO_ACCOUNT, captured, D(1), D(125)),),
                positions_complete=True,
            ),
            NOW,
        )
        store.register(
            DEMO_ACCOUNT, Discovery((), (), positions_complete=True), NOW + 1
        )
    finally:
        store.close()
    workbench._session_closed_positions[con_id] = next(
        p for p in workbench._state.positions if p.con_id == con_id
    )
    assert summarize(workbench._journal_rows()).win_rate is None
    monkeypatch.setattr(
        workbench._view_model,
        "refresh_closed_history",
        lambda *_: replace(
            baseline,
            complete=False,
            fresh=False,
            executions_complete=True,
            executions=(buy, sell),
        ),
    )
    workbench._refresh_closed_history_locked()
    workbench._refresh_closed_history_locked()
    (row,) = workbench._journal_rows()
    assert row.status == "Closed"
    assert row.realized_pnl == D(50)
    assert summarize((row,)).win_rate == 100


def test_analysis_history_updates_only_the_viewed_contract():
    workbench = _demo_workbench()
    workbench.load_demo_data()
    workbench._demo_mode = False
    row = next(r for r in workbench._journal_rows() if r.analysis and r.analysis.bars)
    client = TestClient(workbench.app)
    response = client.post(
        workbench.path + "action", data={"action": "open-trade", "trade_id": row.row_id}
    )
    assert "Price path after entry" in response.text
    assert 'aria-label="About the price path"' not in response.text
    assert workbench._history_collection._preferred_con_id == row.contract.con_id
    url = workbench.path + "analysis-history"
    params = {
        "contract": row.contract.con_id,
        "trade": row.row_id,
        "version": str(hash(row)),
    }
    assert client.get(url, params=params).status_code == 204

    newest = row.analysis.bars[-1]
    timestamp = newest.timestamp + 60
    store = TradeHistoryStore(workbench._history_path)
    try:
        store.record(
            DEMO_ACCOUNT,
            row.contract,
            timestamp,
            timestamp + 60,
            (MinuteBar(timestamp, newest.high, newest.low, newest.close),),
        )
    finally:
        store.close()
    update = client.get(url, params=params).json()
    assert f'data-timestamp="{timestamp}"' in update["chart"]
    assert "Average observed bid" in update["summary"]
    assert update["version"] != params["version"]
    assert (
        client.get(url, params={"contract": row.contract.con_id + 1}).status_code == 204
    )
    client.post(workbench.path + "action", data={"action": "show-dashboard"})
    assert client.get(url, params=params).status_code == 204
    assert workbench._history_collection._preferred_con_id is None


def test_demo_data_is_idempotent_durable_and_account_scoped(tmp_path):
    path = tmp_path / "history.sqlite3"
    for _ in range(2):
        seed_demo_history(path)
    store = TradeHistoryStore(path)
    try:
        rows = load_journal(store, DEMO_ACCOUNT)
        assert len(rows) == 13
        summary = summarize(rows)
        assert summary.wins == 6 and summary.losses == 2
        assert summary.win_rate == 75
        assert summary.realized == D("788.5")
        assert summary.priced_count == 11  # one gap, one unknown entry
        assert summary.ambiguous_count == 1
        assert summary.stop_then_target > 0
        assert not load_journal(store, "DU1111111")
        assert any(r.observations and r.observations[-1].quantity == 0 for r in rows)
        assert sum(r.final_price is not None for r in rows) == 4
    finally:
        store.close()


def test_complete_portfolio_records_disappearance_and_restart_without_pnl(tmp_path):
    path = tmp_path / "history.sqlite3"
    store = TradeHistoryStore(path)
    position = CapturedPosition(ACCOUNT, CONTRACT, D(3), D(125))
    store.register(
        ACCOUNT,
        Discovery((CONTRACT,), (), positions=(position,), positions_complete=True),
        NOW,
    )
    # An incomplete discovery must not close the holding.
    store.register(ACCOUNT, Discovery((), ()), NOW + 60)
    assert (
        store.db.execute("SELECT closed_at FROM portfolio_state").fetchone()[0] is None
    )
    store.register(ACCOUNT, Discovery((), (), positions_complete=True), NOW + 120)
    store.close()
    store = TradeHistoryStore(path)
    try:
        (row,) = load_journal(store, ACCOUNT)
        assert row.status == "Closed · entry unknown"
        assert row.realized_pnl is None
        assert row.analysis is None
        assert row.observations[-1].quantity == 0
    finally:
        store.close()


def test_v1_position_observations_migrate_without_losing_history(tmp_path):
    path = tmp_path / "history.sqlite3"
    store = TradeHistoryStore(path)
    store.register(
        ACCOUNT,
        Discovery(
            (CONTRACT,),
            (),
            positions=(CapturedPosition(ACCOUNT, CONTRACT, D(2), D(125)),),
        ),
        NOW,
    )
    with store.db:
        store.db.execute("DROP TABLE portfolio_state")
        store.db.execute("PRAGMA user_version=1")
    store.close()
    store = TradeHistoryStore(path)
    try:
        (row,) = load_journal(store, ACCOUNT)
        assert row.quantity == 2
        assert len(row.observations) == 1
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == 2
    finally:
        store.close()


def test_dashboard_filters_analysis_and_management_roundtrip():
    workbench = _demo_workbench()
    workbench.load_demo_data()
    client = TestClient(workbench.app)
    try:
        html = client.post(
            workbench.path + "action", data={"action": "show-dashboard"}
        ).text
        assert ">Dashboard</h1>" not in html and "75%" in html
        assert 'lang="en-GB"' in html
        assert "Realised R:R" in html and "1:0.84" in html
        assert "Average biggest dip" in html
        assert "Based on 11 trades" in html
        assert "Average peak gain" in html
        assert "Illustrative history" not in html
        assert "Saved account history" not in html
        assert 'name="journal_status"' not in html
        assert 'name="journal_currency"' not in html
        assert ">Apply<" not in html
        assert "Price moves after entry" not in html
        assert "Active positions" in html
        assert "Closed trades" in html
        assert 'id="journal-stop"' not in html
        assert "Entry timing" not in html
        assert "journal-recovery-table" not in html
        assert "30-day cumulative gross realised" in html
        assert "Closed · entry unknown" not in html
        assert "Order changes" not in html
        rows = workbench._journal_rows()
        selected = next(
            r for r in rows if r.contract.con_id == workbench._selected_con_id
        )
        html = client.post(
            workbench.path + "action",
            data={"action": "open-trade", "trade_id": selected.row_id},
        ).text
        assert "data-position-analysis" in html
        assert "What-if exit" not in html and "Average observed bid" in html
        assert "data-scenario-result" not in html
        assert "data-price-low-label" not in html
        assert "data-price-high-label" not in html
        assert "Order of extremes" not in html
        assert "Contract position observations" not in html
        assert "Gross estimates use original entry quantity" not in html
        assert "Trade fills" in html
        assert "Back to dashboard" not in html
        assert selected.coverage not in html
        assert "observed minutes · USD" not in html
        html = client.post(
            workbench.path + "action", data={"action": "show-management"}
        ).text
        assert 'id="position-inventory"' in html
        assert "Build your exit draft" in html
        assert "data-position-analysis" not in html
        html = client.post(
            workbench.path + "action", data={"action": "show-dashboard"}
        ).text
        html = client.post(
            workbench.path + "action",
            data={
                "action": "journal-filter",
                "journal_status": "closed",
                "journal_currency": "USD",
                "journal_stop": "20",
                "journal_target": "40",
            },
        ).text
        assert "8 trades" in html  # only complete matched closed trades
        assert workbench._journal_target == 40
        html = client.post(
            workbench.path + "action",
            data={
                "action": "journal-filter",
                "journal_status": "closed",
                "journal_currency": "USD",
                "journal_stop": "NaN",
                "journal_target": "40",
            },
        ).text
        assert "Choose a stop" in html
        assert workbench._journal_stop == 20
    finally:
        workbench.close()


def test_saved_closed_trade_reopens_after_workbench_restart(tmp_path):
    path = tmp_path / "journal.sqlite3"
    original = _demo_workbench()
    try:
        # A new workbench shares only the database, not session dictionaries.
        seed_demo_history(path)
        reopened = StarUIWorkbench(
            original._view_model,
            initial_account=DEMO_ACCOUNT,
            demo_mode=True,
            history_path=path,
        )
        try:
            closed = next(r for r in reopened._journal_rows() if r.status == "Closed")
            assert not reopened._session_closed_positions
            html = (
                TestClient(reopened.app)
                .post(
                    reopened.path + "action",
                    data={"action": "open-trade", "trade_id": closed.row_id},
                )
                .text
            )
            assert "data-position-analysis" in html
            assert "Realised gross P&amp;L" in html
            assert "disabled" in html  # no management for a saved closed trade
        finally:
            reopened.close()
    finally:
        original.close()


def test_mixed_currency_summary_is_not_silently_summed(tmp_path):
    import pytest

    path = tmp_path / "history.sqlite3"
    seed_demo_history(path)
    store = TradeHistoryStore(path)
    try:
        row = load_journal(store, DEMO_ACCOUNT)[0]
        with pytest.raises(ValueError, match="currency"):
            summarize(
                (row, replace(row, contract=replace(row.contract, currency="GBP")))
            )
    finally:
        store.close()


def test_price_chart_preserves_elapsed_time_and_breaks_missing_minutes(tmp_path):
    import re

    from starhtml import to_xml

    from ibkr_options_manager.app.web.journal_view import _price_chart

    path = tmp_path / "history.sqlite3"
    seed_demo_history(path)
    store = TradeHistoryStore(path)
    try:
        row = next(
            r for r in load_journal(store, DEMO_ACCOUNT) if r.analysis is not None
        )
        bars = row.analysis.bars[:4]
        gap = bars[:2] + tuple(
            replace(b, timestamp=b.timestamp + 600) for b in bars[2:]
        )
        row = replace(row, analysis=replace(row.analysis, bars=gap))
        html = to_xml(_price_chart(row))
        assert html.count('class="journal-price-range"') == 2
        lines = re.findall(r'<polyline points="([^"]+)"', html)
        assert len(lines) == 2
        first_end = float(lines[0].split()[-1].split(",")[0])
        next_start = float(lines[1].split()[0].split(",")[0])
        assert next_start - first_end > 500
        assert "Elapsed time (UTC)" not in html
        assert "Range / close · dashed = entry · dotted = exit" not in html
    finally:
        store.close()


def test_live_insights_reject_stale_responses_and_invalid_inputs():
    workbench = _demo_workbench()
    workbench.load_demo_data()
    client = TestClient(workbench.app)
    try:
        client.post(workbench.path + "action", data={"action": "show-dashboard"})
        data = dict(
            journal_stop="10",
            journal_target="40",
            generation=str(workbench._insight_generation),
            revision="2",
        )
        response = client.post(workbench.path + "journal-insights", data=data)
        assert response.status_code == 200
        assert "trades reached +40%" in response.text
        assert "the median drop before reaching +40%" in response.text
        assert "Trade history" not in response.text
        assert workbench._journal_stop == 10
        stale = client.post(
            workbench.path + "journal-insights",
            data={**data, "revision": "1", "journal_stop": "40"},
        )
        assert stale.status_code == 409
        assert workbench._journal_stop == 10
        invalid = client.post(
            workbench.path + "journal-insights",
            data={**data, "revision": "3", "journal_target": "NaN"},
        )
        assert invalid.status_code == 422
        assert workbench._journal_target == 40
        client.post(workbench.path + "action", data={"action": "show-positions"})
        assert (
            client.post(
                workbench.path + "journal-insights", data={**data, "revision": "3"}
            ).status_code
            == 409
        )
    finally:
        workbench.close()


def test_entry_insights_recoveries_givebacks_and_ambiguity():
    from ibkr_options_manager.domain.trade_analysis import (
        PriceMinute,
        TradeFill,
        analyse_prices,
        group_trades,
    )
    from ibkr_options_manager.journal import JournalRow, entry_insights

    (trade,) = group_trades((TradeFill("insight.01", NOW, "BOT", D(1), D(1)),))

    def row(path):
        bars = tuple(
            PriceMinute(NOW + i * 60, D(hi), D(lo), D(close))
            for i, (hi, lo, close) in enumerate(path, 1)
        )
        return JournalRow(
            "insight",
            CONTRACT,
            trade,
            analyse_prices(trade, bars),
            "Open",
            D(1),
            D(1),
            NOW,
            None,
            None,
            "Observed minutes",
            "",
        )

    rows = (
        row((("1", ".8", ".9"), ("1.3", "1.1", "1.2"), ("1.4", ".9", "1.1"))),
        row((("1", ".6", ".8"), ("1.3", "1", "1.2"), ("1.3", "1.1", "1.2"))),
        row((("1.3", ".6", "1"),)),
        row((("1.3", "1.1", "1.2"), ("1", ".5", ".8"))),
        row((("1", ".8", ".9"), ("1", ".6", ".8"))),
    )
    insight = entry_insights(rows, stop=D(25), target=D(20))
    assert insight.eligible == 5 and insight.reached_target == 4
    assert insight.median_dip == -20 and insight.dip_count == 3
    assert insight.gave_back == 2 and insight.giveback_ambiguous == 1
    assert insight.followup_missing == 1 and insight.retained == 0
    level = next(r for r in insight.recovery if r.stop_percent == 25)
    assert (level.touched, level.recovered, level.ambiguous) == (3, 1, 1)
    gapped = replace(rows[0], coverage="Gaps in history")
    assert entry_insights((gapped,), stop=D(25), target=D(20)).eligible == 0


def test_dashboard_keeps_currency_totals_separate_without_a_filter(tmp_path):
    from starhtml import to_xml

    from ibkr_options_manager.app.web.journal_view import dashboard

    path = tmp_path / "history.sqlite3"
    seed_demo_history(path)
    store = TradeHistoryStore(path)
    try:
        row = next(
            r for r in load_journal(store, DEMO_ACCOUNT) if r.realized_pnl is not None
        )
        other = replace(
            row,
            row_id="gbp",
            contract=replace(row.contract, currency="GBP"),
            realized_pnl=D(123),
        )
        html = to_xml(
            dashboard((row, other), "/journal/", stop=D(25), target=D(20), generation=1)
        )
        assert "GBP 123.00" in html
        assert "Separate totals by currency" in html
        assert 'name="journal_currency"' not in html
    finally:
        store.close()


def test_realised_risk_reward_uses_average_loss_and_win(tmp_path):
    path = tmp_path / "history.sqlite3"
    seed_demo_history(path)
    store = TradeHistoryStore(path)
    try:
        row = load_journal(store, DEMO_ACCOUNT)[0]
        winning = replace(row, realized_pnl=D(200))
        losing = replace(row, realized_pnl=D(-200))
        summary = summarize(
            (
                winning,
                losing,
                replace(row, realized_pnl=D(0)),
                replace(row, realized_pnl=None),
            )
        )
        assert summary.average_loss == 200 and summary.average_win == 200
        assert summary.reward_per_risk == 1
        assert summarize((winning,)).reward_per_risk is None
        assert summarize((losing,)).reward_per_risk is None
        assert summarize((replace(row, realized_pnl=D(0)),)).reward_per_risk is None
    finally:
        store.close()


def test_equity_chart_groups_close_dates_and_sums_daily_pnl():
    from starhtml import to_xml

    from ibkr_options_manager.app.web.journal_view import _equity_chart

    workbench = _demo_workbench()
    workbench.load_demo_data()
    try:
        original = next(
            r for r in workbench._journal_rows() if r.realized_pnl is not None
        )
        rows = (
            replace(original, row_id="a", exit_at=86400, realized_pnl=D(100)),
            replace(original, row_id="b", exit_at=90000, realized_pnl=D(-40)),
            replace(original, row_id="c", exit_at=259200, realized_pnl=D(10)),
            replace(original, row_id="unknown", exit_at=None, realized_pnl=D(1000)),
            replace(original, row_id="older", exit_at=0, realized_pnl=D(1000)),
            replace(original, row_id="future", exit_at=31 * 86400, realized_pnl=D(1000)),
        )
        html = to_xml(_equity_chart(rows[::-1], currency="USD", as_of=30 * 86400))
        assert html.count("data-point-label=") == 30
        assert html.count('data-has-trades="true"') == 2
        assert "03 Jan · Day P&amp;L $0.00 · Cumulative P&amp;L $60.00" in html
        assert "31 Jan · Day P&amp;L $0.00 · Cumulative P&amp;L $70.00" in html
        assert "02 Jan · Day P&amp;L $60.00 · Cumulative P&amp;L $60.00" in html
        assert "04 Jan · Day P&amp;L $10.00 · Cumulative P&amp;L $70.00" in html
        assert "View trades" in html and "Starting P&amp;L" not in html
        assert 'data-x-fraction="0"' in html and 'data-x-fraction="1"' in html
        empty = to_xml(_equity_chart((), currency="USD", as_of=30 * 86400))
        assert empty.count("data-point-label=") == 30
        assert 'data-has-trades="true"' not in empty
    finally:
        workbench.close()


def test_price_path_keeps_gaps_and_handles_single_flat_observation():
    from starhtml import to_xml

    from ibkr_options_manager.app.web.journal_view import _price_chart

    workbench = _demo_workbench()
    workbench.load_demo_data()
    try:
        row = next(r for r in workbench._journal_rows() if r.analysis)
        bars = row.analysis.bars
        gapped = replace(
            row,
            analysis=replace(row.analysis, bars=(bars[0], bars[1], bars[5], bars[6])),
        )
        html = to_xml(_price_chart(gapped))
        assert html.count('data-price-segment="') == 2
        assert html.count("<circle ") == 4
        flat = replace(
            bars[0], low=row.entry_price, high=row.entry_price, close=row.entry_price
        )
        html = to_xml(
            _price_chart(replace(row, analysis=replace(row.analysis, bars=(flat,))))
        )
        assert html.count("<circle ") == 1
        assert 'data-y-fraction="0"' in html
        assert 'data-return="+0.0%"' in html
    finally:
        workbench.close()


def test_price_moves_summary_is_plain_and_excludes_uncertain_stop_first_counts():
    import re

    from starhtml import to_xml

    from ibkr_options_manager.app.web.journal_view import entry_timing_results

    workbench = _demo_workbench()
    workbench.load_demo_data()
    try:
        rows = workbench._journal_rows()
        html = to_xml(entry_timing_results(rows, stop=D(25), target=D(20)))
        text = " ".join(re.sub("<[^>]+>", " ", html).split())
        assert "10 of 11 trades reached +20%." in text
        assert "4 trades fell -25% first. 3 of those later reached +20%." in text
        assert "<details" in html and not re.search(r"<details[^>]*\sopen\b", html)
        assert "journal-recovery-table" not in html
        row = next(r for r in rows if r.analysis and r.entry_price)
        bar = replace(
            row.analysis.bars[0],
            low=row.entry_price * D(".75"),
            high=row.entry_price * D("1.2"),
            close=row.entry_price,
        )
        tied = replace(row, analysis=replace(row.analysis, bars=(bar,)))
        tied_html = to_xml(entry_timing_results((tied,), stop=D(25), target=D(20)))
        assert "1 trade first touched both selected levels" in tied_html
        assert "No clear observations" in tied_html
        empty = to_xml(entry_timing_results((), stop=D(25), target=D(20)))
        assert "No trades with complete entry and price history yet." in empty
        assert "<details" not in empty and "0 of 0" not in empty
    finally:
        workbench.close()


def test_dashboard_only_lists_completed_reconciled_trades_and_live_inventory():
    from starhtml import to_xml

    from ibkr_options_manager.app.web.journal_view import dashboard

    workbench = _demo_workbench()
    workbench.load_demo_data()
    client = TestClient(workbench.app)
    try:
        rows = workbench._journal_rows()
        closed = tuple(
            row
            for row in rows
            if row.trade is not None
            and row.trade.remaining == 0
            and row.realized_pnl is not None
            and row.exit_at is not None
        )
        assert len(closed) == 8
        incomplete = replace(closed[0], row_id="withheld", realized_pnl=None)
        undated = replace(closed[0], row_id="undated", exit_at=None)
        html = to_xml(
            dashboard(
                (*rows, incomplete, undated),
                workbench.path,
                stop=D(25),
                target=D(20),
                generation=1,
            )
        )
        assert "8 trades · all saved dates" in html
        assert 'value="withheld"' not in html
        assert 'value="undated"' not in html
        assert 'value="observed-' not in html
        empty = to_xml(
            dashboard(
                (incomplete, undated),
                workbench.path,
                stop=D(25),
                target=D(20),
                generation=1,
            )
        )
        assert "No closed trades yet" in empty

        client.post(workbench.path + "action", data={"action": "show-dashboard"})
        fragment = client.get(workbench.path + "inventory-fragment").text
        assert "Active positions" in fragment
        assert "CLOSED THIS SESSION" not in fragment
        assert fragment.count('name="con_id"') == len(workbench._state.positions)
        # Portfolio changes use the same fragment as the existing sidebar.
        workbench._state = replace(workbench._state, positions=())
        fragment = client.get(workbench.path + "inventory-fragment").text
        assert "0 active" in fragment
        assert "No active positions in the latest portfolio snapshot." in fragment
    finally:
        workbench.close()
