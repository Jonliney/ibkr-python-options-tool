from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from .broker import (
    PORTFOLIO_COMPLETIONS,
    REQUIRED_COMPLETIONS,
    BrokerCapture,
    ReadOnlyBroker,
    SnapshotRequest,
)
from .broker.observations import working_orders_from_capture
from .domain import (
    BrokerSnapshot,
    ContractKey,
    MarketRule,
    ObservedCompletedOrder,
    ObservedExecution,
    ObservedPosition,
    Quote,
    VerifiedOptionContract,
)
from .redaction import redact_accounts


class SnapshotStatus(StrEnum):
    READY = "READY"
    BLOCKED = "BLOCKED"
    EMPTY = "EMPTY"
    STALE = "STALE"


@dataclass(frozen=True, slots=True)
class SnapshotResult:
    status: SnapshotStatus
    snapshot: BrokerSnapshot | None
    errors: tuple[str, ...]


def observation_is_fresh(
    observed_at: Decimal, now: Decimal, max_age_seconds: Decimal
) -> bool:
    return (
        observed_at.is_finite()
        and now.is_finite()
        and 0 <= now - observed_at <= max_age_seconds
    )


class SnapshotCoordinator:
    """Publishes only complete coherent captures from a read-only adapter."""

    def __init__(
        self,
        broker: ReadOnlyBroker,
        *,
        max_age_seconds: Decimal,
        clock: Callable[[], Decimal],
    ) -> None:
        if not max_age_seconds.is_finite() or max_age_seconds <= 0:
            raise ValueError("max_age_seconds must be positive and finite")
        self._broker = broker
        self._max_age_seconds = max_age_seconds
        self._clock = clock
        self._current = SnapshotResult(SnapshotStatus.EMPTY, None, ())
        self._closed_captures: dict[tuple[str, int], BrokerCapture] = {}

    def refresh(self, request: SnapshotRequest) -> SnapshotResult:
        self._current = SnapshotResult(SnapshotStatus.EMPTY, None, ())
        capture = self._broker.capture(request)
        self._current = _publish(capture, request, self._max_age_seconds, self._clock())
        return self._current

    def capture_closed_history(self, request: SnapshotRequest) -> BrokerCapture | None:
        """Read broker history without publishing an execution-eligible snapshot."""
        key = (request.expected_account, request.option_con_id)
        self._closed_captures.pop(key, None)
        capture = self._broker.capture(request)
        if (
            not capture.connected
            or capture.localhost_only is not True
            or request.expected_account not in capture.managed_accounts
            or capture.errors
            or not (PORTFOLIO_COMPLETIONS | {"contract_details"}).issubset(
                capture.completed
            )
            or not capture.completed_orders_complete
            or not capture.executions_complete
            or not observation_is_fresh(
                capture.captured_at, self._clock(), self._max_age_seconds
            )
            or len(
                [
                    contract
                    for contract in capture.contract_details
                    if contract.con_id == request.option_con_id
                ]
            )
            != 1
        ):
            return None
        self._closed_captures[key] = capture
        return capture

    def closed_order_evidence(
        self, account: str, con_id: int
    ) -> tuple[frozenset[str], frozenset[int]] | None:
        """Fresh read-only evidence; never grants order management authority."""
        capture = self._closed_captures.get((account, con_id))
        if (
            capture is None
            or not observation_is_fresh(
                capture.captured_at, self._clock(), self._max_age_seconds
            )
        ):
            return None
        orders = tuple(
            order
            for order in working_orders_from_capture(capture)
            if order.key.account == account and order.key.con_id == con_id
        )
        return (
            frozenset(order.oca_group for order in orders if order.oca_group),
            frozenset(order.perm_id for order in orders),
        )

    def current(self) -> SnapshotResult:
        snapshot = self._current.snapshot
        if snapshot is None:
            return self._current
        if not observation_is_fresh(
            snapshot.captured_at, self._clock(), self._max_age_seconds
        ):
            self._current = SnapshotResult(
                SnapshotStatus.STALE,
                None,
                ("snapshot exceeded its freshness limit",),
            )
        return self._current


def _publish(
    capture: BrokerCapture,
    request: SnapshotRequest,
    max_age_seconds: Decimal,
    now: Decimal,
) -> SnapshotResult:
    errors: list[str] = []
    required = REQUIRED_COMPLETIONS - (
        {"quote"} if not request.include_quote else set()
    )
    missing = sorted(required - capture.completed)
    if missing:
        errors.append(f"missing completion barriers: {', '.join(missing)}")
    errors.extend(
        redact_accounts(
            message,
            (request.expected_account, *capture.managed_accounts),
        )
        for message in capture.errors
    )
    if errors:
        return SnapshotResult(SnapshotStatus.BLOCKED, None, tuple(errors))
    if not observation_is_fresh(capture.captured_at, now, max_age_seconds):
        return SnapshotResult(
            SnapshotStatus.STALE, None, ("snapshot exceeded its freshness limit",)
        )

    positions = [
        position
        for position in capture.positions
        if position.account == request.expected_account
        and position.contract.con_id == request.option_con_id
    ]
    details = [
        contract
        for contract in capture.contract_details
        if contract.con_id == request.option_con_id
    ]
    if len(positions) != 1 or len(details) != 1:
        return SnapshotResult(
            SnapshotStatus.BLOCKED,
            None,
            ("selected option did not resolve to one position and contract",),
        )

    position = positions[0]
    contract = details[0]
    if not _same_required_identity(position.contract, contract):
        return SnapshotResult(
            SnapshotStatus.BLOCKED,
            None,
            ("position contract identity does not match contract details",),
        )
    if (request.include_quote and capture.quote is None) or capture.market_rule is None:
        return SnapshotResult(
            SnapshotStatus.BLOCKED,
            None,
            ("quote or market rule was not captured",),
        )
    if (
        not contract.multiplier.is_finite()
        or contract.multiplier <= 0
        or contract.multiplier != contract.multiplier.to_integral_value()
    ):
        return SnapshotResult(
            SnapshotStatus.BLOCKED,
            None,
            ("contract multiplier is invalid",),
        )

    key = ContractKey(request.expected_account, request.option_con_id)
    verified_contract = VerifiedOptionContract(
        con_id=contract.con_id,
        sec_type=contract.sec_type,
        expiry=contract.expiry,
        strike=contract.strike,
        right=contract.right,
        multiplier=contract.multiplier,
        currency=contract.currency,
        trading_class=contract.trading_class,
        exchange=contract.exchange,
        local_symbol=contract.local_symbol,
    )
    quote = capture.quote
    snapshot = BrokerSnapshot(
        selected=key,
        connected=capture.connected,
        read_only_api=capture.read_only_api is True,
        localhost_only=capture.localhost_only is True,
        paper_account_verified=request.expected_account in capture.managed_accounts,
        complete=True,
        fresh=True,
        connection_epoch=capture.connection_epoch,
        errors=capture.errors,
        contract=verified_contract,
        position=ObservedPosition(
            key=key,
            quantity=position.quantity,
            raw_average_cost=position.average_cost,
            unit_basis=position.average_cost / contract.multiplier,
        ),
        working_orders=working_orders_from_capture(capture),
        executions=tuple(
            ObservedExecution(
                exec_id=fill.exec_id,
                account=fill.account,
                con_id=fill.con_id,
                perm_id=fill.perm_id,
                side=fill.side,
                quantity=fill.quantity,
                price=fill.price,
                time=fill.time,
                realized_pnl=fill.realized_pnl,
                currency=fill.currency,
            )
            for fill in capture.executions
            if fill.account == request.expected_account
            and fill.con_id == request.option_con_id
        ),
        executions_complete=capture.executions_complete,
        completed_orders=tuple(
            ObservedCompletedOrder(
                account=order.account,
                con_id=order.con_id,
                perm_id=order.perm_id,
                order_id=order.order_id,
                client_id=order.client_id,
                action=order.action,
                order_type=order.order_type,
                oca_group=order.oca_group,
                status=order.status,
                completed_status=order.completed_status,
            )
            for order in capture.completed_orders
            if order.account == request.expected_account
            and order.con_id == request.option_con_id
        ),
        completed_orders_complete=capture.completed_orders_complete,
        quote=Quote(
            bid=quote.bid if request.include_quote and quote is not None else None,
            ask=quote.ask if request.include_quote and quote is not None else None,
            last=quote.last if request.include_quote and quote is not None else None,
            close=quote.close if request.include_quote and quote is not None else None,
            market_data_type=(
                quote.market_data_type
                if request.include_quote and quote is not None
                else "NOT_REQUESTED"
            ),
            fresh=(
                observation_is_fresh(quote.observed_at, now, max_age_seconds)
                if request.include_quote and quote is not None
                else False
            ),
            observed_at=quote.observed_at if quote is not None else Decimal("0"),
        ),
        market_rule=MarketRule(
            exchange=capture.market_rule.exchange,
            bands=capture.market_rule.bands,
        ),
        server_version=capture.server_version,
        server_time=capture.server_time,
        liquid_hours=contract.liquid_hours,
        hours_time_zone=contract.hours_time_zone,
        captured_at=capture.captured_at,
        completion_times=capture.completion_times,
        api_read_only_observed=capture.read_only_api is not None,
    )
    return SnapshotResult(SnapshotStatus.READY, snapshot, ())


def _same_required_identity(left: object, right: object) -> bool:
    fields = (
        "con_id",
        "sec_type",
        "expiry",
        "strike",
        "right",
        "multiplier",
        "currency",
        "trading_class",
        "local_symbol",
    )
    return all(getattr(left, field) == getattr(right, field) for field in fields)
