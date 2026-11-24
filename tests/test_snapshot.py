from dataclasses import replace
from decimal import Decimal

import pytest

from ibkr_options_manager.broker import (
    REQUIRED_COMPLETIONS,
    BrokerCapture,
    CapturedContract,
    CapturedMarketRule,
    CapturedOrder,
    CapturedPosition,
    CapturedQuote,
    SnapshotRequest,
)
from ibkr_options_manager.domain import PriceBand
from ibkr_options_manager.snapshot import SnapshotCoordinator, SnapshotStatus


def complete_capture() -> BrokerCapture:
    contract = CapturedContract(
        con_id=917864414,
        sec_type="OPT",
        expiry="20260916",
        strike=Decimal("7605"),
        right="C",
        multiplier=Decimal("100"),
        currency="USD",
        trading_class="SPXW",
        exchange="SMART",
        local_symbol="SPXW  260916C07605000",
    )
    return BrokerCapture(
        connection_epoch=7,
        connected=True,
        server_version=223,
        server_time=1_789_569_600,
        read_only_api=True,
        localhost_only=True,
        managed_accounts=("DU1234567",),
        positions=(
            CapturedPosition(
                account="DU1234567",
                contract=contract,
                quantity=Decimal("10"),
                average_cost=Decimal("100"),
            ),
        ),
        orders=(
            CapturedOrder(
                perm_id=1197098753,
                client_id=0,
                order_id=0,
                account="DU1234567",
                con_id=917864414,
                action="SELL",
                order_type="LMT",
                remaining=Decimal("1"),
                status="Submitted",
                oca_group=None,
                parent_id=0,
            ),
        ),
        contract_details=(contract,),
        quote=CapturedQuote(
            bid=Decimal("0.95"),
            ask=Decimal("1.05"),
            last=Decimal("1.00"),
            close=Decimal("0.90"),
            market_data_type="DELAYED",
            observed_at=Decimal("100.0"),
        ),
        market_rule=CapturedMarketRule(
            exchange="SMART",
            bands=(PriceBand(Decimal("0"), Decimal("0.05")),),
        ),
        completed=REQUIRED_COMPLETIONS,
        completion_times=tuple(
            (name, Decimal("100.0")) for name in sorted(REQUIRED_COMPLETIONS)
        ),
        errors=(),
        captured_at=Decimal("100.0"),
    )


class FakeReadOnlyBroker:
    def __init__(self, capture: BrokerCapture) -> None:
        self.capture_value = capture
        self.received: SnapshotRequest | None = None

    def capture(self, request: SnapshotRequest) -> BrokerCapture:
        self.received = request
        return self.capture_value


def request() -> SnapshotRequest:
    return SnapshotRequest(
        host="127.0.0.1",
        port=7497,
        client_id=17,
        expected_account="DU1234567",
        option_con_id=917864414,
        timeout_seconds=10,
    )


def test_closed_history_capture_accepts_zero_position_only_with_complete_history() -> (
    None
):
    capture = replace(
        complete_capture(),
        positions=(),
        read_only_api=False,
        completed_orders_complete=True,
        executions_complete=True,
    )
    broker = FakeReadOnlyBroker(capture)
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("15"), clock=lambda: Decimal("100")
    )
    assert coordinator.capture_closed_history(request()) == capture
    assert coordinator.current().snapshot is None

    broker.capture_value = replace(capture, executions_complete=False)
    assert coordinator.capture_closed_history(request()) is None


def test_closed_order_evidence_is_scoped_fresh_and_invalidated_on_failure():
    capture = replace(
        complete_capture(),
        positions=(),
        completed_orders_complete=True,
        executions_complete=True,
    )
    capture = replace(
        capture, orders=(replace(capture.orders[0], oca_group="app/tranche-1"),)
    )
    now = Decimal("100")
    broker = FakeReadOnlyBroker(capture)
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("15"), clock=lambda: now
    )
    account, con_id = request().expected_account, request().option_con_id
    assert coordinator.closed_order_evidence(account, con_id) is None
    assert coordinator.capture_closed_history(request()) is not None
    assert coordinator.closed_order_evidence(account, con_id) == (
        frozenset({"app/tranche-1"}),
        frozenset({capture.orders[0].perm_id}),
    )
    assert coordinator.closed_order_evidence("DU_OTHER", con_id) is None
    assert coordinator.closed_order_evidence(account, con_id + 1) is None
    assert coordinator.current().snapshot is None
    now = Decimal("116")
    assert coordinator.closed_order_evidence(account, con_id) is None
    now = Decimal("100")
    broker.capture_value = replace(capture, executions_complete=False)
    assert coordinator.capture_closed_history(request()) is None
    assert coordinator.closed_order_evidence(account, con_id) is None
    broker.capture_value = replace(capture, managed_accounts=("DU_OTHER",))
    assert coordinator.capture_closed_history(request()) is None


def test_snapshot_request_rejects_a_non_paper_account_id() -> None:
    try:
        SnapshotRequest(
            host="127.0.0.1",
            port=7496,
            client_id=17,
            expected_account="U1234567",
            option_con_id=917864414,
        )
    except ValueError as error:
        assert str(error) == "expected_account must be a paper account ID"
    else:
        raise AssertionError("a non-paper account ID must fail closed")


def test_complete_capture_publishes_one_immutable_domain_snapshot() -> None:
    broker = FakeReadOnlyBroker(complete_capture())
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )

    result = coordinator.refresh(request())

    assert result.status is SnapshotStatus.READY
    assert result.errors == ()
    assert result.snapshot is not None
    assert result.snapshot.connection_epoch == 7
    assert result.snapshot.server_version == 223
    assert result.snapshot.server_time == 1_789_569_600
    assert result.snapshot.position.unit_basis == Decimal("1")
    assert result.snapshot.contract.con_id == 917864414
    assert result.snapshot.working_orders[0].perm_id == 1197098753
    assert result.snapshot.quote.market_data_type == "DELAYED"
    assert broker.received == request()
    assert coordinator.current() == result


def test_orders_only_snapshot_omits_quote_but_keeps_order_safety_barriers() -> None:
    capture = replace(
        complete_capture(),
        quote=None,
        completed=REQUIRED_COMPLETIONS - {"quote"},
    )
    broker = FakeReadOnlyBroker(capture)
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )
    orders_only = replace(request(), include_quote=False)

    result = coordinator.refresh(orders_only)

    assert result.status is SnapshotStatus.READY
    assert result.snapshot is not None
    assert result.snapshot.quote.market_data_type == "NOT_REQUESTED"
    assert result.snapshot.quote.bid is None
    assert result.snapshot.quote.ask is None
    assert not result.snapshot.quote.fresh
    assert broker.received == orders_only

    broker.capture_value = replace(
        capture, completed=capture.completed - {"open_orders"}
    )
    assert coordinator.refresh(orders_only).status is SnapshotStatus.BLOCKED
    broker.capture_value = capture
    assert coordinator.refresh(request()).status is SnapshotStatus.BLOCKED


def test_incomplete_refresh_invalidates_previous_snapshot_and_redacts_errors() -> None:
    broker = FakeReadOnlyBroker(complete_capture())
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )
    assert coordinator.refresh(request()).status is SnapshotStatus.READY
    broker.capture_value = replace(
        complete_capture(),
        completed=REQUIRED_COMPLETIONS - {"quote"},
        errors=("account DU1234567 quote request timed out",),
    )

    result = coordinator.refresh(request())

    assert result.status is SnapshotStatus.BLOCKED
    assert result.snapshot is None
    assert result.errors == (
        "missing completion barriers: quote",
        "account ***4567 quote request timed out",
    )
    assert coordinator.current() == result


def test_position_and_contract_details_identity_must_match_exactly() -> None:
    capture = complete_capture()
    mismatched_position = replace(
        capture.positions[0],
        contract=replace(capture.positions[0].contract, trading_class="SPX"),
    )
    broker = FakeReadOnlyBroker(replace(capture, positions=(mismatched_position,)))
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )

    result = coordinator.refresh(request())

    assert result.status is SnapshotStatus.BLOCKED
    assert result.snapshot is None
    assert result.errors == (
        "position contract identity does not match contract details",
    )


def test_current_snapshot_expires_without_returning_cached_state() -> None:
    now = Decimal("101")
    broker = FakeReadOnlyBroker(complete_capture())
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: now
    )
    assert coordinator.refresh(request()).status is SnapshotStatus.READY

    now = Decimal("105.001")
    result = coordinator.current()

    assert result.status is SnapshotStatus.STALE
    assert result.snapshot is None
    assert result.errors == ("snapshot exceeded its freshness limit",)


@pytest.mark.parametrize("timestamp", ["102", "NaN", "Infinity", "95"])
def test_refresh_with_invalid_capture_age_publishes_no_snapshot(timestamp):
    broker = FakeReadOnlyBroker(
        replace(complete_capture(), captured_at=Decimal(timestamp))
    )
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )
    assert coordinator.refresh(request()).status is SnapshotStatus.STALE
    assert coordinator.current().snapshot is None


def test_future_quote_does_not_count_as_fresh():
    capture = complete_capture()
    broker = FakeReadOnlyBroker(
        replace(capture, quote=replace(capture.quote, observed_at=Decimal("102")))
    )
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )
    assert not coordinator.refresh(request()).snapshot.quote.fresh


def test_invalid_multiplier_blocks_normalization_instead_of_raising() -> None:
    capture = complete_capture()
    invalid_contract = replace(capture.contract_details[0], multiplier=Decimal("0"))
    invalid_position = replace(capture.positions[0], contract=invalid_contract)
    broker = FakeReadOnlyBroker(
        replace(
            capture,
            positions=(invalid_position,),
            contract_details=(invalid_contract,),
        )
    )
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )

    result = coordinator.refresh(request())

    assert result.status is SnapshotStatus.BLOCKED
    assert result.snapshot is None
    assert result.errors == ("contract multiplier is invalid",)


def test_callback_order_does_not_change_the_published_snapshot() -> None:
    capture = complete_capture()
    second_order = replace(
        capture.orders[0],
        perm_id=1197098754,
        order_id=1,
        remaining=Decimal("2"),
    )
    first = replace(capture, orders=(second_order, capture.orders[0]))
    second = replace(capture, orders=(capture.orders[0], second_order))
    broker = FakeReadOnlyBroker(first)
    coordinator = SnapshotCoordinator(
        broker, max_age_seconds=Decimal("5"), clock=lambda: Decimal("101")
    )

    first_result = coordinator.refresh(request())
    broker.capture_value = second
    second_result = coordinator.refresh(request())

    assert first_result.status is SnapshotStatus.READY
    assert second_result.status is SnapshotStatus.READY
    assert first_result.snapshot == second_result.snapshot
