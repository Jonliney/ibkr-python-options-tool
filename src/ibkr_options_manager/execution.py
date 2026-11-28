"""Paper-only execution controls, kept separate from planning and snapshots."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import wraps
from hashlib import sha256
from pathlib import Path
from threading import Lock, RLock
from typing import TYPE_CHECKING, Concatenate, Protocol, runtime_checkable
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .domain import (
    BrokerSnapshot,
    ContractKey,
    ObservedExecution,
    PlanResult,
    PlanStatus,
    VerifiedOptionContract,
    WorkingOrder,
    closing_order_allocation,
    round_down_price,
    round_up_price,
    stop_limit_price,
    supports_outside_rth,
)

if TYPE_CHECKING:
    from .trailing import TrailingPlan, TrailingRequest


class ExecutionBlocked(RuntimeError):
    """Raised before any broker write when the execution contract is not met."""


class ExecutionOutcomeUnknown(ExecutionBlocked):
    """Raised after a write request when TWS does not provide enough evidence."""


@dataclass(frozen=True, slots=True)
class JournalLayer:
    quantity: int
    target_price: str
    stop_price: str
    tif: str
    target_perm_id: int = 0
    stop_perm_id: int = 0
    target_percentage: str = ""
    stop_percentage: str = ""
    cancelled: bool = False
    hidden_from_workspace: bool = False
    stop_order_type: str = "STP"
    stop_limit_price: str = ""
    stop_limit_offset: str = ""
    stop_limit_unit: str = ""


@dataclass(frozen=True, slots=True)
class JournalFill:
    exec_id: str
    perm_id: int
    side: str
    quantity: str
    price: str
    time: str
    realized_pnl: str | None = None
    currency: str = ""


@dataclass(frozen=True, slots=True)
class LayerOutcome:
    status: str
    filled_quantity: Decimal = Decimal("0")
    realized_pnl: Decimal | None = None
    currency: str = ""
    exit_side: str = ""


@dataclass(frozen=True, slots=True)
class JournalEntry:
    fingerprint: str
    account: str
    con_id: int
    state: str
    expected_order_count: int = 0
    order_ids: tuple[int, ...] = ()
    perm_ids: tuple[int, ...] = ()
    snapshot_captured_at: str = ""
    resolution_captured_at: str = ""
    oca_prefix: str = ""
    layers: tuple[JournalLayer, ...] = ()
    fills: tuple[JournalFill, ...] = ()
    trailing_quantity: int = 0
    trailing_stop: str = ""
    trailing_value: str = ""
    trailing_unit: str = ""
    trailing_limit_offset: str = ""
    trailing_tif: str = ""
    trailing_last_stop: str = ""
    trailing_last_limit: str = ""
    submission_error: str = ""
    cancellation_source: str = ""
    cancellation_order_id: int = 0
    cancellation_perm_id: int = 0
    hidden_from_workspace: bool = False
    market_quantity: int = 0
    market_reference_bid: str = ""
    submission_client_id: int = 0


def _entry_oca_prefix(entry: JournalEntry) -> str:
    """Legacy attempts used the fingerprint prefix directly."""
    return entry.oca_prefix or entry.fingerprint[:12]


def submission_pair_matches_plan(
    entry: JournalEntry, index: int, snapshot: BrokerSnapshot
) -> bool:
    """Read-only proof of an intact, unfilled pair after uncertain creation."""
    if not (
        snapshot.connected
        and snapshot.complete
        and snapshot.fresh
        and snapshot.executions_complete
        and not snapshot.errors
        and snapshot.selected.account == entry.account
        and snapshot.selected.con_id == entry.con_id
    ):
        return False
    allocated, failures = closing_order_allocation(snapshot)
    if (
        any(f.code != "POSITION_FULLY_ALLOCATED" for f in failures)
        or allocated > snapshot.position.quantity
    ):
        return False
    layer = entry.layers[index]
    orders = tuple(
        o
        for o in snapshot.working_orders
        if o.key == snapshot.selected
        and o.oca_group == f"{_entry_oca_prefix(entry)}/tranche-{index + 1}"
    )
    if len(orders) != 2:
        return False
    target = next((o for o in orders if o.order_type == "LMT"), None)
    stop = next((o for o in orders if o.order_type == layer.stop_order_type), None)
    if target is None or stop is None:
        return False
    try:
        return (
            target.perm_id == layer.target_perm_id > 0
            and stop.perm_id == layer.stop_perm_id > 0
            and target.client_id == stop.client_id > 0
            and all(
                o.order_id > 0
                and o.parent_id == 0
                and o.action == "SELL"
                and o.status in {"Submitted", "PreSubmitted"}
                and o.remaining == Decimal(layer.quantity)
                and o.tif == layer.tif
                for o in orders
            )
            and target.limit_price == Decimal(layer.target_price)
            and stop.stop_price == Decimal(layer.stop_price)
            and (
                layer.stop_order_type != "STP LMT"
                or stop.limit_price == Decimal(layer.stop_limit_price)
            )
        )
    except InvalidOperation:
        return False


def ambiguous_oca_prefixes(
    entries: tuple[JournalEntry, ...] | list[JournalEntry],
) -> frozenset[tuple[str, int, str]]:
    """Find repeated legacy OCA names that cannot identify one attempt."""
    seen: set[tuple[str, int, str]] = set()
    repeated: set[tuple[str, int, str]] = set()
    for entry in entries:
        if len(entry.fingerprint) != 64 or not entry.layers:
            continue
        key = (entry.account, entry.con_id, _entry_oca_prefix(entry))
        if key in seen:
            repeated.add(key)
        seen.add(key)
    return frozenset(repeated)


def classify_journal_layer(
    entry: JournalEntry,
    index: int,
    *,
    active_perm_ids: frozenset[int],
    observed_perm_ids: frozenset[int],
) -> LayerOutcome:
    """Classify one planned layer only from exact journal and broker evidence."""
    layer = entry.layers[index]
    target_id, stop_id = layer.target_perm_id, layer.stop_perm_id
    if (not target_id or not stop_id) and len(entry.perm_ids) == len(entry.layers) * 2:
        target_id, stop_id = entry.perm_ids[index * 2 : index * 2 + 2]
    ids = {target_id, stop_id} - {0}
    related = tuple(fill for fill in entry.fills if fill.perm_id in ids)
    try:
        filled = sum((Decimal(fill.quantity) for fill in related), Decimal("0"))
    except InvalidOperation:
        return LayerOutcome("UNKNOWN")
    if filled > 0:
        exit_side = (
            "Target and stop"
            if {fill.perm_id for fill in related} == ids
            else "Target"
            if any(fill.perm_id == target_id for fill in related)
            else "Stop"
        )
        if filled < layer.quantity:
            return LayerOutcome("PARTIAL", filled_quantity=filled, exit_side=exit_side)
        if filled > layer.quantity:
            return LayerOutcome("UNKNOWN", filled_quantity=filled)
        currencies = {fill.currency for fill in related if fill.currency}
        if (
            any(fill.realized_pnl is None or not fill.currency for fill in related)
            or len(currencies) != 1
        ):
            return LayerOutcome(
                "CLOSED_PNL_UNKNOWN", filled_quantity=filled, exit_side=exit_side
            )
        try:
            pnl = sum(
                (
                    Decimal(fill.realized_pnl)
                    for fill in related
                    if fill.realized_pnl is not None
                ),
                Decimal("0"),
            )
        except InvalidOperation:
            return LayerOutcome(
                "CLOSED_PNL_UNKNOWN", filled_quantity=filled, exit_side=exit_side
            )
        return LayerOutcome(
            "CLOSED_PROFIT" if pnl > 0 else "CLOSED_LOSS" if pnl < 0 else "CLOSED_FLAT",
            filled_quantity=filled,
            realized_pnl=pnl,
            currency=next(iter(currencies)),
            exit_side=exit_side,
        )
    if entry.state == "SUPERSEDED" and entry.resolution_captured_at:
        return LayerOutcome(
            "UNKNOWN" if ids & (observed_perm_ids | active_perm_ids) else "CANCELLED"
        )
    if layer.cancelled:
        return LayerOutcome(
            "UNKNOWN" if ids & (observed_perm_ids | active_perm_ids) else "CANCELLED"
        )
    if ids and ids.issubset(active_perm_ids):
        return LayerOutcome("ACTIVE")
    if entry.state in {"PREPARED", "SUBMISSION_UNKNOWN"}:
        return LayerOutcome("UNKNOWN")
    if not ids & observed_perm_ids and (
        entry.state in {"RECONCILED", "SUPERSEDED"}
        or bool(set(entry.perm_ids) & observed_perm_ids)
    ):
        return LayerOutcome("NO_EXECUTION_EVIDENCE")
    return LayerOutcome("PENDING")


@dataclass(frozen=True, slots=True)
class SubmissionReceipt:
    """The durable record returned after one deliberately non-retryable send."""

    entry: JournalEntry


class PaperOrderTransport(Protocol):
    """Narrow writer seam so the domain and GUI never import ibapi directly."""

    def submit(
        self,
        snapshot: BrokerSnapshot,
        plan: PlanResult,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


class PaperSubmissionResult(Protocol):
    @property
    def order_ids(self) -> tuple[int, ...]: ...

    @property
    def perm_ids(self) -> tuple[int, ...]: ...


@dataclass(frozen=True, slots=True)
class MarketExitCandidate:
    """One app-owned OCA target that may be changed to a paper MKT exit."""

    account: str
    con_id: int
    target_order_id: int
    target_perm_id: int
    client_id: int
    quantity: Decimal
    tif: str
    oca_group: str
    stop_order_id: int
    stop_perm_id: int
    target_price: Decimal | None = None
    stop_order_type: str = "STP"
    stop_price: Decimal | None = None
    stop_limit_price: Decimal | None = None


@dataclass(frozen=True, slots=True)
class PriceUpdateCandidate:
    """A price-only amendment to one proven app-owned OCA pair."""

    layer: MarketExitCandidate
    target_price: Decimal | None = None
    stop_price: Decimal | None = None
    prior_target_price: Decimal | None = None
    prior_stop_price: Decimal | None = None
    stop_limit_price: Decimal | None = None
    prior_stop_limit_price: Decimal | None = None
    stop_limit_offset: Decimal | None = None
    stop_limit_unit: str = ""


@dataclass(frozen=True, slots=True)
class TrailingChangeCandidate:
    """One reviewed change to an exact, journal-owned paper trailing order."""

    entry_fingerprint: str
    order: WorkingOrder
    stop_price: Decimal | None = None
    limit_offset: Decimal | None = None
    cancel: bool = False
    trail_value: Decimal | None = None
    trail_unit: str = "dollars"


@dataclass(frozen=True, slots=True)
class MarketCancellationCandidate:
    entry_fingerprint: str
    order: WorkingOrder


@runtime_checkable
class PaperMarketCancellationTransport(Protocol):
    def cancel_market(
        self,
        snapshot: BrokerSnapshot,
        candidate: MarketCancellationCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


@dataclass(frozen=True, slots=True)
class PositionMarketExitPlan:
    selected: ContractKey
    contract: VerifiedOptionContract
    quantity: Decimal
    basis: Decimal
    raw_average_cost: Decimal
    execution_ids: frozenset[str]
    # Diagnostic capture counter; new captures are verified by broker facts.
    connection_epoch: int
    pairs: tuple[MarketExitCandidate, ...]
    trail: TrailingChangeCandidate | None = None


@runtime_checkable
class PaperPositionMarketTransport(Protocol):
    def submit_market(
        self,
        snapshot: BrokerSnapshot,
        plan: PositionMarketExitPlan,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


@runtime_checkable
class PaperMarketExitTransport(Protocol):
    """The narrow transport seam for a staged paper market exit."""

    def cancel_pair_then_submit_market(
        self,
        snapshot: BrokerSnapshot,
        candidate: MarketExitCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


@runtime_checkable
class PaperBulkMarketExitTransport(Protocol):
    """Transport seam for a verified multi-layer market exit."""

    def cancel_pairs_then_submit_market(
        self,
        snapshot: BrokerSnapshot,
        candidates: tuple[MarketExitCandidate, ...],
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


@runtime_checkable
class PaperOcaCancellationTransport(Protocol):
    """Narrow transport seam for cancelling one app-owned OCA pair only."""

    def cancel_pair(
        self,
        snapshot: BrokerSnapshot,
        candidate: MarketExitCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
        confirmed_cancelled_order_ids: frozenset[int] = frozenset(),
    ) -> PaperSubmissionResult: ...


@runtime_checkable
class PaperTrailingTransport(Protocol):
    def submit_trailing(
        self,
        snapshot: BrokerSnapshot,
        plan: TrailingPlan,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
        confirmed_cancelled_order_ids: frozenset[int] = frozenset(),
    ) -> PaperSubmissionResult: ...


@runtime_checkable
class PaperTrailingChangeTransport(Protocol):
    def change_trailing(
        self,
        snapshot: BrokerSnapshot,
        candidate: TrailingChangeCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


@runtime_checkable
class PaperPriceUpdateTransport(Protocol):
    """Narrow transport seam for price-only amendments to app-owned pairs."""

    def modify_prices(
        self,
        snapshot: BrokerSnapshot,
        candidates: tuple[PriceUpdateCandidate, ...],
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> PaperSubmissionResult: ...


class _JournalLock:
    def __init__(self) -> None:
        self.mutex = RLock()
        self.depth = 0


_JOURNAL_LOCKS: dict[Path, _JournalLock] = {}
_JOURNAL_LOCKS_MUTEX = Lock()


@contextmanager
def _journal_transaction(path: Path) -> Iterator[None]:
    """Serialize complete read/modify/write operations, including nested calls.

    The sidecar inode remains stable when the JSON is atomically replaced.
    Process contention fails closed; no lock spans broker I/O. Unix advisory
    locks require every application writer to use this journal interface.
    """
    path = path.resolve()
    with _JOURNAL_LOCKS_MUTEX:
        state = _JOURNAL_LOCKS.setdefault(path, _JournalLock())
    with state.mutex:
        if state.depth:
            state.depth += 1
            try:
                yield
            finally:
                state.depth -= 1
            return
        try:
            import fcntl
        except ImportError as error:
            raise ExecutionBlocked(
                "execution journal locking is unavailable"
            ) from error
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ExecutionBlocked(
                    "execution journal is busy in another application instance"
                ) from error
            state.depth = 1
            try:
                yield
            finally:
                state.depth = 0
        finally:
            # Closing releases the OS lock even after an exception or crash.
            os.close(descriptor)


def _journal_update[**P, R](
    method: Callable[Concatenate[ExecutionJournal, P], R],
) -> Callable[Concatenate[ExecutionJournal, P], R]:
    @wraps(method)
    def update(self: ExecutionJournal, /, *args: P.args, **kwargs: P.kwargs) -> R:
        try:
            with _journal_transaction(self._path):
                return method(self, *args, **kwargs)
        except OSError as error:
            raise ExecutionBlocked(
                f"execution journal update failed: {error}"
            ) from error

    return update


class ExecutionJournal:
    """Durable duplicate suppression for app-owned paper submissions."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def find(self, fingerprint: str) -> JournalEntry | None:
        return next(
            (
                entry
                for entry in reversed(self._entries())
                if entry.fingerprint == fingerprint
            ),
            None,
        )

    @staticmethod
    def _management_fingerprint(
        snapshot: BrokerSnapshot, operation: str, material: tuple[object, ...]
    ) -> str:
        encoded = ":".join(
            str(value)
            for value in (
                snapshot.selected.account,
                snapshot.selected.con_id,
                *material,
            )
        )
        return f"{operation}:{sha256(encoded.encode()).hexdigest()}"

    def latest_management_attempt(
        self, snapshot: BrokerSnapshot, *, operation: str, material: tuple[object, ...]
    ) -> JournalEntry | None:
        base = self._management_fingerprint(snapshot, operation, material)
        return next(
            (
                entry
                for entry in reversed(self._entries())
                if entry.fingerprint == base
                or entry.fingerprint.startswith(f"{base}:retry-")
            ),
            None,
        )

    def unresolved_management_entries(
        self, *, account: str, con_id: int
    ) -> tuple[JournalEntry, ...]:
        """Return unresolved paper management attempts for one exact contract."""
        latest: dict[str, JournalEntry] = {}
        for entry in self._entries():
            if (
                entry.account == account
                and entry.con_id == con_id
                and entry.fingerprint.startswith(
                    (
                        "price-update:",
                        "market-exit:",
                        "market-exit-many:",
                        "market-exit-position:",
                        "cancel-bracket:",
                        "trailing-conversion:",
                        "amend-trailing:",
                        "cancel-trailing:",
                        "cancel-market:",
                    )
                )
            ):
                latest[entry.fingerprint.split(":retry-", 1)[0]] = entry
        return tuple(
            entry
            for entry in latest.values()
            if entry.state in {"PREPARED", "SUBMISSION_UNKNOWN"}
        )

    @_journal_update
    def confirm_unknown_management(
        self, snapshot: BrokerSnapshot, fingerprint: str, *, confirmed_in_tws: bool
    ) -> JournalEntry:
        """Release a contract lock only after a later complete read and TWS review."""
        if not confirmed_in_tws:
            raise ExecutionBlocked("confirm the contract's orders and fills in TWS")
        entries = list(self._entries())
        unresolved = {
            entry.fingerprint
            for entry in self.unresolved_management_entries(
                account=snapshot.selected.account, con_id=snapshot.selected.con_id
            )
        }
        matches = [
            index
            for index, entry in enumerate(entries)
            if entry.fingerprint == fingerprint
            and entry.account == snapshot.selected.account
            and entry.con_id == snapshot.selected.con_id
            and entry.fingerprint in unresolved
        ]
        if len(matches) != 1:
            raise ExecutionBlocked(
                "the uncertain management attempt is missing or ambiguous"
            )
        index = matches[0]
        entry = entries[index]
        try:
            later = snapshot.captured_at > Decimal(entry.snapshot_captured_at)
        except (InvalidOperation, ValueError, ArithmeticError):
            later = False
        if (
            not snapshot.connected
            or not snapshot.paper_account_verified
            or not snapshot.complete
            or not snapshot.fresh
            or not snapshot.completed_orders_complete
            or not snapshot.executions_complete
            or not later
            or any(order.status != "Submitted" for order in snapshot.working_orders)
        ):
            raise ExecutionBlocked(
                "a later, complete TWS read with stable working orders "
                "and fills is required"
            )
        updated = replace(
            entry, state="RESOLVED", resolution_captured_at=str(snapshot.captured_at)
        )
        entries[index] = updated
        self._write(tuple(entries))
        return updated

    def owned_perm_ids(self, *, account: str, con_id: int) -> frozenset[int]:
        """Return permanent IDs of broker orders proven to be app-owned."""
        return frozenset(
            perm_id
            for entry in self._entries()
            if entry.account == account
            and entry.con_id == con_id
            and entry.state in {"SUBMITTED", "RECONCILED", "PARTIALLY_RECONCILED"}
            and (
                entry.state != "SUBMITTED"
                or not entry.expected_order_count
                or _complete_acknowledgement(
                    entry.expected_order_count, entry.order_ids, entry.perm_ids
                )
            )
            for perm_id in entry.perm_ids
            if perm_id > 0
        )

    def submission_entries(
        self, *, account: str, con_id: int
    ) -> tuple[JournalEntry, ...]:
        """Read paper order attempts without granting any management authority."""
        return tuple(
            entry
            for entry in self._entries()
            if entry.account == account
            and entry.con_id == con_id
            and len(entry.fingerprint) == 64
            and entry.state
            in {
                "PREPARED",
                "SUBMITTED",
                "SUBMISSION_UNKNOWN",
                "PARTIALLY_RECONCILED",
                "RECONCILED",
                "SUPERSEDED",
            }
        )

    @_journal_update
    def dismiss_cancelled_layer(
        self,
        snapshot: BrokerSnapshot,
        fingerprint: str,
        attempt_captured_at: str,
        layer_index: int,
    ) -> JournalEntry:
        """Hide a verified cancelled row without erasing its safety history."""
        entries = list(self._entries())
        matches = [
            index
            for index, entry in enumerate(entries)
            if entry.fingerprint == fingerprint
            and entry.snapshot_captured_at == attempt_captured_at
            and entry.account == snapshot.selected.account
            and entry.con_id == snapshot.selected.con_id
            and 0 <= layer_index < len(entry.layers)
            and (
                entry.layers[layer_index].cancelled
                or (entry.state == "SUPERSEDED" and bool(entry.resolution_captured_at))
            )
        ]
        if len(matches) != 1:
            raise ExecutionBlocked(
                "the cancelled bracket record is missing or ambiguous"
            )
        entry_index = matches[0]
        entry = entries[entry_index]
        layer = entry.layers[layer_index]
        group = f"{_entry_oca_prefix(entry)}/tranche-{layer_index + 1}"
        layer_perm_ids = (
            entry.perm_ids[layer_index * 2 : layer_index * 2 + 2]
            if len(entry.perm_ids) == len(entry.layers) * 2
            else entry.perm_ids
            if len(entry.layers) == 1
            else ()
        )
        ids = {
            *layer_perm_ids,
            layer.target_perm_id,
            layer.stop_perm_id,
        } - {0}
        order_ids = (
            set(entry.order_ids[layer_index * 2 : layer_index * 2 + 2])
            if len(entry.order_ids) == len(entry.layers) * 2
            else set(entry.order_ids)
            if len(entry.layers) == 1
            else set()
        )
        if (
            any(fill.perm_id in ids for fill in entry.fills)
            or any(
                order.perm_id in ids
                or order.order_id in order_ids
                or (
                    (not layer.target_perm_id or not layer.stop_perm_id)
                    and order.oca_group == group
                )
                for order in snapshot.working_orders
            )
            or any(fill.perm_id in ids for fill in snapshot.executions)
        ):
            raise ExecutionBlocked("a working leg or fill is still recorded")
        layers = list(entry.layers)
        layers[layer_index] = replace(layer, hidden_from_workspace=True)
        updated = replace(entry, layers=tuple(layers))
        entries[entry_index] = updated
        self._write(tuple(entries))
        return updated

    @_journal_update
    def begin(
        self,
        snapshot: BrokerSnapshot,
        plan: PlanResult,
        *,
        stop_limit_offset: Decimal | None = None,
        stop_limit_unit: str = "",
        submission_client_id: int = 0,
    ) -> JournalEntry:
        fingerprint = plan.fingerprint
        if plan.status is not PlanStatus.VALID or fingerprint is None:
            raise ExecutionBlocked("only a valid, fingerprinted plan may be sent")
        if stop_limit_offset is not None and any(
            pair.stop.order_type == "STP LMT" for pair in plan.pairs
        ):
            if stop_limit_unit not in {"percent", "dollars"}:
                raise ExecutionBlocked("a new STP LMT bracket needs its offset rule")
            try:
                for pair in plan.pairs:
                    if (
                        pair.stop.order_type == "STP LMT"
                        and stop_limit_price(
                            pair.stop.rounded_price,
                            stop_limit_offset,
                            stop_limit_unit,
                            snapshot.market_rule.bands,
                        )
                        != pair.stop.limit_price
                    ):
                        raise ExecutionBlocked(
                            "STP LMT rule differs from the reviewed plan"
                        )
            except ValueError as error:
                raise ExecutionBlocked(str(error)) from error
        if self.unresolved_management_entries(
            account=snapshot.selected.account, con_id=snapshot.selected.con_id
        ):
            raise ExecutionBlocked(
                "this contract is locked by an uncertain order outcome"
            )
        entries = list(self._entries())
        prior_index = next(
            (
                index
                for index in range(len(entries) - 1, -1, -1)
                if entries[index].fingerprint == fingerprint
            ),
            None,
        )
        if (
            prior_index is not None
            and entries[prior_index].state != "CANCELLED"
            and not self._may_replace_absent_attempt(
                entries[prior_index], snapshot, entries
            )
        ):
            raise ExecutionBlocked(
                "this plan fingerprint is already journaled; no retry is automatic"
            )
        if any(
            entry.fingerprint != fingerprint
            and entry.account == snapshot.selected.account
            and entry.con_id == snapshot.selected.con_id
            and entry.layers
            and entry.state in {"PREPARED", "SUBMISSION_UNKNOWN"}
            and not self._may_replace_absent_attempt(entry, snapshot, entries)
            for entry in entries
        ):
            raise ExecutionBlocked("this contract has an uncertain bracket submission")
        if prior_index is not None:
            # A known, app-owned attempt can be retired only after the exact
            # fresh snapshot proves every acknowledged broker order is gone.
            # PREPARED and acknowledgement-unknown attempts intentionally
            # remain non-retryable: a timeout must never create duplicates.
            prior = entries[prior_index]
            entries[prior_index] = replace(prior, state="SUPERSEDED")
        oca_prefix = ""
        if prior_index is not None:
            used_prefixes = {
                _entry_oca_prefix(entry)
                for entry in entries
                if entry.account == snapshot.selected.account
                and entry.con_id == snapshot.selected.con_id
            }
            for _ in range(8):
                candidate_prefix = f"{fingerprint[:12]}-{uuid4().hex[:12]}"
                if candidate_prefix not in used_prefixes:
                    oca_prefix = candidate_prefix
                    break
            if not oca_prefix:
                raise ExecutionBlocked("could not allocate a distinct OCA group")
        entry = JournalEntry(
            fingerprint=fingerprint,
            account=snapshot.selected.account,
            con_id=snapshot.selected.con_id,
            state="PREPARED",
            expected_order_count=len(plan.pairs) * 2,
            snapshot_captured_at=str(snapshot.captured_at),
            oca_prefix=oca_prefix,
            submission_client_id=submission_client_id,
            layers=tuple(
                JournalLayer(
                    quantity=pair.quantity,
                    target_price=format(pair.target.rounded_price, "f"),
                    stop_price=format(pair.stop.rounded_price, "f"),
                    tif=pair.target.tif,
                    stop_order_type=pair.stop.order_type,
                    stop_limit_price=(
                        format(pair.stop.limit_price, "f")
                        if pair.stop.limit_price is not None
                        else ""
                    ),
                    stop_limit_offset=(
                        format(stop_limit_offset, "f")
                        if pair.stop.order_type == "STP LMT"
                        and stop_limit_offset is not None
                        else ""
                    ),
                    stop_limit_unit=(
                        stop_limit_unit if pair.stop.order_type == "STP LMT" else ""
                    ),
                    target_percentage=format(pair.target_percentage, "f"),
                    stop_percentage=(
                        format(
                            (
                                (
                                    Decimal("1")
                                    - pair.stop.raw_price / snapshot.position.unit_basis
                                )
                                * Decimal("100")
                            )
                            .quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                            .normalize(),
                            "f",
                        )
                        if snapshot.position.unit_basis > 0
                        else ""
                    ),
                )
                for pair in plan.pairs
            ),
        )
        self._write(tuple((*entries, entry)))
        return entry

    @staticmethod
    def _may_replace_absent_attempt(
        entry: JournalEntry,
        snapshot: BrokerSnapshot,
        entries: list[JournalEntry],
    ) -> bool:
        """Allow an explicit recreation only after known prior orders disappear.

        This is deliberately narrower than an ordinary retry.  We need known
        permanent IDs, a broker-confirmed submission/reconciliation state, and
        a later fresh snapshot for the same account and contract with none of
        those orders still working. Older journal entries without a capture
        time need a completed app cancellation for the same broker orders.
        An unknown outcome can only be retired if a later complete broker
        snapshot shows every exact fingerprinted leg cancelled without fills.
        """
        if (
            entry.account != snapshot.selected.account
            or entry.con_id != snapshot.selected.con_id
        ):
            return False
        if entry.state == "SUBMISSION_UNKNOWN":
            if (
                entry.account,
                entry.con_id,
                _entry_oca_prefix(entry),
            ) in ambiguous_oca_prefixes(entries):
                return False
            return ExecutionJournal._cancelled_submission_attempt(entry, snapshot)
        if entry.state == "CANCELLED_CONFIRMED":
            try:
                later = snapshot.captured_at > Decimal(entry.resolution_captured_at)
            except (InvalidOperation, ValueError):
                later = False
            groups = {
                f"{_entry_oca_prefix(entry)}/tranche-{number}"
                for number in range(1, len(entry.layers) + 1)
            }
            return bool(
                later
                and snapshot.connected
                and snapshot.paper_account_verified
                and snapshot.complete
                and snapshot.fresh
                and snapshot.executions_complete
                and snapshot.completed_orders_complete
                and not ExecutionJournal._has_possible_entry_execution(
                    entry, snapshot, groups, entries
                )
                and snapshot.position.quantity
                >= sum(layer.quantity for layer in entry.layers)
                and not any(
                    order.oca_group in groups
                    or order.order_id in entry.order_ids
                    or order.perm_id in entry.perm_ids
                    for order in snapshot.working_orders
                )
                and not any(
                    order.oca_group in groups
                    and order.status not in {"Cancelled", "ApiCancelled", "Inactive"}
                    for order in snapshot.completed_orders
                )
            )
        if (
            entry.state not in {"SUBMITTED", "RECONCILED", "PARTIALLY_RECONCILED"}
            or not entry.perm_ids
        ):
            return False
        prior_perm_ids = frozenset(entry.perm_ids)
        if any(
            order.key == snapshot.selected and order.perm_id in prior_perm_ids
            for order in snapshot.working_orders
        ):
            return False
        if entry.snapshot_captured_at:
            try:
                return snapshot.captured_at > Decimal(entry.snapshot_captured_at)
            except ArithmeticError:
                return False
        return any(
            completed.state == "COMPLETED"
            and set(completed.order_ids) & set(entry.order_ids)
            for completed in entries
        )

    @staticmethod
    def _has_possible_entry_execution(
        entry: JournalEntry,
        snapshot: BrokerSnapshot,
        groups: set[str],
        entries: list[JournalEntry],
    ) -> tuple[int, ...]:
        """Treat fills as unrelated only when broker order identity proves it."""
        entry_ids = {perm_id for perm_id in entry.perm_ids if perm_id > 0}
        entry_ids.update(
            perm_id
            for layer in entry.layers
            for perm_id in (layer.target_perm_id, layer.stop_perm_id)
            if perm_id > 0
        )
        other_ids: set[int] = set()
        for other in entries:
            if (
                other.fingerprint == entry.fingerprint
                or other.account != entry.account
                or other.con_id != entry.con_id
            ):
                continue
            other_ids.update(perm_id for perm_id in other.perm_ids if perm_id > 0)
            other_ids.update(
                perm_id
                for layer in other.layers
                for perm_id in (layer.target_perm_id, layer.stop_perm_id)
                if perm_id > 0
            )
        for orders in (snapshot.completed_orders, snapshot.working_orders):
            for order in orders:
                if order.oca_group in groups or order.order_id in entry.order_ids:
                    entry_ids.add(order.perm_id)
                elif order.perm_id > 0:
                    other_ids.add(order.perm_id)
        return tuple(
            sorted(
                {
                    fill.perm_id
                    for fill in snapshot.executions
                    if fill.perm_id in entry_ids
                    or (
                        fill.side.upper() not in {"BOT", "BUY"}
                        and fill.perm_id not in other_ids
                    )
                }
            )
        )

    @staticmethod
    def _cancelled_submission_attempt(
        entry: JournalEntry, snapshot: BrokerSnapshot
    ) -> bool:
        if (
            not snapshot.complete
            or not snapshot.fresh
            or not snapshot.completed_orders_complete
            or not snapshot.executions_complete
            or entry.expected_order_count != len(entry.layers) * 2
            or not entry.layers
            or entry.fills
            or snapshot.captured_at <= Decimal(entry.snapshot_captured_at)
        ):
            return False
        prefix = _entry_oca_prefix(entry)
        for index in range(len(entry.layers)):
            group = f"{prefix}/tranche-{index + 1}"
            if any(order.oca_group == group for order in snapshot.working_orders):
                return False
            legs = [
                order
                for order in snapshot.completed_orders
                if order.account == entry.account
                and order.con_id == entry.con_id
                and order.oca_group == group
            ]
            if (
                len(legs) != 2
                or {leg.order_type for leg in legs}
                != {"LMT", entry.layers[index].stop_order_type}
                or any(
                    leg.action != "SELL"
                    or leg.status not in {"Cancelled", "ApiCancelled"}
                    or leg.perm_id <= 0
                    for leg in legs
                )
                or len({leg.perm_id for leg in legs}) != 2
                or any(
                    fill.perm_id in {leg.perm_id for leg in legs}
                    for fill in snapshot.executions
                )
            ):
                return False
        return True

    @_journal_update
    def confirm_cancelled_unknown(
        self,
        snapshot: BrokerSnapshot,
        fingerprint: str,
        *,
        confirmed_in_tws: bool,
    ) -> JournalEntry:
        """Retire an indeterminate send after confirmation and a clean read."""
        if not confirmed_in_tws:
            raise ExecutionBlocked("confirm both bracket legs are cancelled in TWS")
        entries = list(self._entries())
        matches = [
            index
            for index, entry in enumerate(entries)
            if entry.fingerprint == fingerprint
            and entry.account == snapshot.selected.account
            and entry.con_id == snapshot.selected.con_id
            and entry.state
            in {"SUBMISSION_UNKNOWN", "PARTIALLY_RECONCILED", "SUBMITTED", "RECONCILED"}
        ]
        if len(matches) != 1:
            raise ExecutionBlocked("the unresolved bracket is missing or ambiguous")
        index = matches[0]
        entry = entries[index]
        if (
            not snapshot.connected
            or not snapshot.paper_account_verified
            or not snapshot.complete
            or not snapshot.fresh
            or not snapshot.completed_orders_complete
            or not snapshot.executions_complete
            or not entry.layers
            or entry.expected_order_count != len(entry.layers) * 2
            or entry.fills
            or snapshot.position.quantity
            < sum(layer.quantity for layer in entry.layers)
        ):
            raise ExecutionBlocked(
                "complete TWS order and execution evidence is required"
            )
        try:
            later = snapshot.captured_at > Decimal(entry.snapshot_captured_at)
        except (InvalidOperation, ValueError):
            later = False
        if not later:
            raise ExecutionBlocked("a later TWS snapshot is required")
        groups = {
            f"{_entry_oca_prefix(entry)}/tranche-{number}"
            for number in range(1, len(entry.layers) + 1)
        }
        possible_fills = self._has_possible_entry_execution(
            entry, snapshot, groups, entries
        )
        if possible_fills:
            raise ExecutionBlocked(
                "execution permanent ID(s) "
                + ", ".join(str(perm_id) for perm_id in possible_fills)
                + " may belong to this bracket; check the TWS trade log"
            )
        if any(
            order.oca_group in groups
            or order.order_id in entry.order_ids
            or order.perm_id in entry.perm_ids
            for order in snapshot.working_orders
        ):
            raise ExecutionBlocked("a bracket leg is still working in TWS")
        if any(
            order.oca_group in groups
            and order.status not in {"Cancelled", "ApiCancelled", "Inactive"}
            for order in snapshot.completed_orders
        ):
            raise ExecutionBlocked("TWS completion history conflicts with cancellation")
        updated = replace(
            entry,
            state="CANCELLED_CONFIRMED",
            resolution_captured_at=str(snapshot.captured_at),
        )
        entries[index] = updated
        self._write(tuple(entries))
        return updated

    @_journal_update
    def confirm_cancelled_layer(
        self,
        snapshot: BrokerSnapshot,
        fingerprint: str,
        layer_index: int,
        *,
        confirmed_in_tws: bool,
    ) -> JournalEntry:
        """Mark only one absent OCA pair cancelled after a complete broker read."""
        if not confirmed_in_tws:
            raise ExecutionBlocked("confirm both bracket legs are absent in TWS")
        entries = list(self._entries())
        matches = [
            i
            for i, entry in enumerate(entries)
            if entry.fingerprint == fingerprint
            and entry.account == snapshot.selected.account
            and entry.con_id == snapshot.selected.con_id
            and entry.state
            in {"SUBMISSION_UNKNOWN", "PARTIALLY_RECONCILED", "SUBMITTED", "RECONCILED"}
            and 0 <= layer_index < len(entry.layers)
        ]
        if len(matches) != 1:
            raise ExecutionBlocked("the bracket layer is missing or ambiguous")
        entry_index = matches[0]
        entry = entries[entry_index]
        layer = entry.layers[layer_index]
        if layer.cancelled:
            raise ExecutionBlocked("this bracket layer was already cleared")
        if (
            not snapshot.connected
            or not snapshot.paper_account_verified
            or not snapshot.complete
            or not snapshot.fresh
            or not snapshot.completed_orders_complete
            or not snapshot.executions_complete
            or entry.expected_order_count != len(entry.layers) * 2
            or snapshot.position.quantity < layer.quantity
        ):
            raise ExecutionBlocked(
                "complete TWS order and execution evidence is required"
            )
        try:
            later = snapshot.captured_at > Decimal(entry.snapshot_captured_at)
        except (InvalidOperation, ValueError):
            later = False
        if not later:
            raise ExecutionBlocked("a later TWS snapshot is required")
        group = f"{_entry_oca_prefix(entry)}/tranche-{layer_index + 1}"
        if (
            entry.account,
            entry.con_id,
            _entry_oca_prefix(entry),
        ) in ambiguous_oca_prefixes(entries):
            raise ExecutionBlocked("the bracket OCA group is ambiguous")
        ids = {layer.target_perm_id, layer.stop_perm_id} - {0}
        if len(entry.perm_ids) == len(entry.layers) * 2:
            ids.update(entry.perm_ids[layer_index * 2 : layer_index * 2 + 2])
        order_ids = (
            set(entry.order_ids[layer_index * 2 : layer_index * 2 + 2])
            if len(entry.order_ids) == len(entry.layers) * 2
            else set()
        )
        if any(
            order.oca_group == group
            or order.perm_id in ids
            or order.order_id in order_ids
            for order in snapshot.working_orders
        ):
            raise ExecutionBlocked("a bracket leg is still working in TWS")
        if any(
            order.oca_group == group
            and order.status not in {"Cancelled", "ApiCancelled", "Inactive"}
            for order in snapshot.completed_orders
        ):
            raise ExecutionBlocked("TWS completion history conflicts with cancellation")
        if any(fill.perm_id in ids for fill in entry.fills):
            raise ExecutionBlocked("a bracket fill is already recorded")
        # A sell execution without a proven different order identity may be this pair.
        other_ids = {
            perm_id
            for other in entries
            for perm_id in other.perm_ids
            if other.account == entry.account
            and other.con_id == entry.con_id
            and other is not entry
            and perm_id > 0
        }
        other_ids.update(
            perm_id
            for i, other_layer in enumerate(entry.layers)
            if i != layer_index
            for perm_id in (other_layer.target_perm_id, other_layer.stop_perm_id)
            if perm_id > 0
        )
        if len(entry.perm_ids) == len(entry.layers) * 2:
            other_ids.update(
                perm_id
                for i, perm_id in enumerate(entry.perm_ids)
                if i // 2 != layer_index and perm_id > 0
            )
        for orders in (snapshot.working_orders, snapshot.completed_orders):
            for order in orders:
                if order.oca_group == group or order.order_id in order_ids:
                    ids.add(order.perm_id)
                elif order.perm_id > 0:
                    other_ids.add(order.perm_id)
        if any(
            fill.perm_id in ids
            or (
                fill.side.upper() not in {"BOT", "BUY"}
                and fill.perm_id not in other_ids
            )
            for fill in snapshot.executions
        ):
            raise ExecutionBlocked(
                "an execution may belong to this bracket; check the TWS trade log"
            )
        layers = list(entry.layers)
        layers[layer_index] = replace(layer, cancelled=True)
        all_cancelled = all(item.cancelled for item in layers)
        updated = replace(
            entry,
            layers=tuple(layers),
            state="CANCELLED_CONFIRMED" if all_cancelled else entry.state,
            resolution_captured_at=str(snapshot.captured_at)
            if all_cancelled
            else entry.resolution_captured_at,
        )
        entries[entry_index] = updated
        self._write(tuple(entries))
        return updated

    @_journal_update
    def dismiss_cancelled_trailing(
        self, snapshot: BrokerSnapshot, fingerprint: str, attempt_captured_at: str
    ) -> JournalEntry:
        """Hide an exact cancelled trail, retaining all order and fill history."""
        from .trailing_outcome import classify_trailing

        self.record_executions(snapshot)
        entries = list(self._entries())
        matches = [
            index
            for index, entry in enumerate(entries)
            if entry.fingerprint == fingerprint
            and entry.snapshot_captured_at == attempt_captured_at
            and entry.fingerprint.startswith("trailing-conversion:")
            and entry.account == snapshot.selected.account
            and entry.con_id == snapshot.selected.con_id
            and entry.state == "CANCELLED_CONFIRMED"
        ]
        if len(matches) != 1:
            raise ExecutionBlocked(
                "the cancelled trailing record is missing or ambiguous"
            )
        index = matches[0]
        if classify_trailing(entries[index], snapshot).status != "CANCELLED":
            raise ExecutionBlocked("refresh and verify the trailing cancellation first")
        updated = replace(entries[index], hidden_from_workspace=True)
        entries[index] = updated
        self._write(tuple(entries))
        return updated

    def begin_market_exit(
        self, snapshot: BrokerSnapshot, candidate: MarketExitCandidate
    ) -> JournalEntry:
        """Durably reserve one exact app-owned pair before cancelling it.

        A cancellation can succeed just before a client disconnects, so this
        operation must be non-retryable in the same way as new OCA submission.
        """
        return self.begin_management(
            snapshot,
            operation="market-exit",
            material=(
                candidate.target_order_id,
                candidate.target_perm_id,
                candidate.stop_order_id,
                candidate.stop_perm_id,
                candidate.quantity,
            ),
            expected_order_count=1,
            market_quantity=int(candidate.quantity),
        )

    @_journal_update
    def begin_management(
        self,
        snapshot: BrokerSnapshot,
        *,
        operation: str,
        material: tuple[object, ...],
        expected_order_count: int,
        allow_unknown_price_retry: bool = False,
        trailing_cancellation: TrailingChangeCandidate | None = None,
        market_cancellation: MarketCancellationCandidate | None = None,
        market_quantity: int = 0,
    ) -> JournalEntry:
        """Reserve a management attempt, retaining any indeterminate predecessor."""
        if not operation or expected_order_count <= 0:
            raise ExecutionBlocked("management journal entry is incomplete")
        if trailing_cancellation is not None and (
            operation != "cancel-trailing"
            or not trailing_cancellation.cancel
            or trailing_cancellation.order.key != snapshot.selected
            or trailing_cancellation.order.order_id <= 0
            or trailing_cancellation.order.perm_id <= 0
        ):
            raise ExecutionBlocked("the trailing cancellation identity is invalid")
        if market_cancellation is not None and (
            trailing_cancellation is not None
            or operation != "cancel-market"
            or market_cancellation.order.key != snapshot.selected
            or market_cancellation.order.order_id <= 0
            or market_cancellation.order.perm_id <= 0
        ):
            raise ExecutionBlocked("the market cancellation identity is invalid")
        cancellation = trailing_cancellation or market_cancellation
        if self.unresolved_management_entries(
            account=snapshot.selected.account, con_id=snapshot.selected.con_id
        ):
            raise ExecutionBlocked(
                "this contract is locked by an uncertain order outcome"
            )
        fingerprint = self._management_fingerprint(snapshot, operation, material)
        previous = self.latest_management_attempt(
            snapshot, operation=operation, material=material
        )
        if previous is not None:
            if (
                not allow_unknown_price_retry
                or operation != "price-update"
                or previous.state != "RESOLVED"
            ):
                raise ExecutionBlocked(
                    "this management attempt is already journaled; "
                    "no retry is automatic"
                )
            try:
                later = (
                    snapshot.captured_at.is_finite()
                    and snapshot.captured_at > Decimal(previous.snapshot_captured_at)
                )
            except (InvalidOperation, ValueError, ArithmeticError):
                later = False
            if not later:
                raise ExecutionBlocked(
                    "a fresh TWS snapshot later than the unknown price "
                    "amendment is required"
                )
            attempts = sum(
                entry.fingerprint == fingerprint
                or entry.fingerprint.startswith(f"{fingerprint}:retry-")
                for entry in self._entries()
            )
            fingerprint = f"{fingerprint}:retry-{attempts}"
        entry = JournalEntry(
            fingerprint=fingerprint,
            account=snapshot.selected.account,
            con_id=snapshot.selected.con_id,
            state="PREPARED",
            expected_order_count=expected_order_count,
            snapshot_captured_at=str(snapshot.captured_at),
            market_quantity=market_quantity,
            market_reference_bid=str(snapshot.quote.bid)
            if market_quantity and snapshot.quote.bid is not None
            else "",
            cancellation_source=cancellation.entry_fingerprint
            if cancellation is not None
            else "",
            cancellation_order_id=cancellation.order.order_id
            if cancellation is not None
            else 0,
            cancellation_perm_id=cancellation.order.perm_id
            if cancellation is not None
            else 0,
        )
        self._write((*self._entries(), entry))
        return entry

    @_journal_update
    def record_submission(
        self, fingerprint: str, *, order_ids: tuple[int, ...], perm_ids: tuple[int, ...]
    ) -> JournalEntry:
        entries = list(self._entries())
        for index in range(len(entries) - 1, -1, -1):
            entry = entries[index]
            if entry.fingerprint == fingerprint:
                if (order_ids or perm_ids) and not _complete_acknowledgement(
                    entry.expected_order_count, order_ids, perm_ids
                ):
                    reason = "TWS acknowledgement was incomplete or ambiguous"
                    entries[index] = replace(
                        entry, state="SUBMISSION_UNKNOWN", submission_error=reason
                    )
                    self._write(tuple(entries))
                    raise ExecutionOutcomeUnknown(reason)
                layers = entry.layers
                if len(perm_ids) == len(layers) * 2 and all(perm_ids):
                    layers = tuple(
                        replace(
                            layer,
                            target_perm_id=perm_ids[layer_index * 2],
                            stop_perm_id=perm_ids[layer_index * 2 + 1],
                        )
                        for layer_index, layer in enumerate(layers)
                    )
                updated = replace(
                    entry,
                    state="SUBMISSION_UNKNOWN" if not perm_ids else "SUBMITTED",
                    order_ids=order_ids,
                    perm_ids=perm_ids,
                    layers=layers,
                )
                entries[index] = updated
                self._write(tuple(entries))
                return updated
        raise ExecutionBlocked(
            "execution journal entry disappeared before acknowledgement"
        )

    @_journal_update
    def record_trailing_plan(
        self,
        fingerprint: str,
        *,
        quantity: int,
        stop: Decimal,
        value: Decimal,
        unit: str,
        limit_offset: Decimal | None,
        tif: str,
    ) -> None:
        entries = list(self._entries())
        matches = [
            i for i, entry in enumerate(entries) if entry.fingerprint == fingerprint
        ]
        if len(matches) != 1 or entries[matches[0]].state != "PREPARED":
            raise ExecutionBlocked("the trailing conversion intent is missing")
        index = matches[0]
        entries[index] = replace(
            entries[index],
            trailing_quantity=quantity,
            trailing_stop=str(stop),
            trailing_value=str(value),
            trailing_unit=unit,
            trailing_limit_offset=str(limit_offset) if limit_offset is not None else "",
            trailing_tif=tif,
        )
        self._write(tuple(entries))

    @_journal_update
    def record_market_outcomes(self, snapshot: BrokerSnapshot) -> None:
        """Retain terminal evidence for market rows, including legacy quantities."""
        from .market_outcome import classify_market

        self.record_executions(snapshot)
        entries = list(self._entries())
        changed = False
        for index, entry in enumerate(entries):
            if (
                entry.account != snapshot.selected.account
                or entry.con_id != snapshot.selected.con_id
                or not entry.fingerprint.startswith(
                    ("market-exit:", "market-exit-many:", "market-exit-position:")
                )
            ):
                continue
            outcome = classify_market(entry, snapshot)
            updated = entry
            if outcome.status == "FILLED" and not entry.market_quantity:
                updated = replace(entry, market_quantity=int(outcome.filled_quantity))
            elif outcome.status == "CANCELLED" and entry.state == "SUBMITTED":
                updated = replace(entry, state="CANCELLED_CONFIRMED")
            if updated != entry:
                entries[index] = updated
                changed = True
        if (
            snapshot.connected
            and snapshot.complete
            and snapshot.fresh
            and not snapshot.errors
            and snapshot.executions_complete
            and snapshot.completed_orders_complete
            and snapshot.paper_account_verified
        ):
            for index, attempt in enumerate(entries):
                if (
                    not attempt.fingerprint.startswith("cancel-market:")
                    or attempt.state not in {"PREPARED", "SUBMISSION_UNKNOWN"}
                    or not attempt.cancellation_source
                    or attempt.cancellation_order_id <= 0
                    or attempt.cancellation_perm_id <= 0
                    or attempt.account != snapshot.selected.account
                    or attempt.con_id != snapshot.selected.con_id
                ):
                    continue
                try:
                    captured = Decimal(attempt.snapshot_captured_at)
                    later = captured.is_finite() and snapshot.captured_at > captured
                except (InvalidOperation, ValueError):
                    later = False
                sources = [
                    source
                    for source in entries
                    if source.fingerprint == attempt.cancellation_source
                    and source.account == attempt.account
                    and source.con_id == attempt.con_id
                    and source.order_ids == (attempt.cancellation_order_id,)
                    and source.perm_ids == (attempt.cancellation_perm_id,)
                ]
                terminal = [
                    item
                    for item in snapshot.completed_orders
                    if item.account == attempt.account
                    and item.con_id == attempt.con_id
                    and item.perm_id == attempt.cancellation_perm_id
                    and item.order_id == attempt.cancellation_order_id
                ]
                if (
                    later
                    and len(sources) == len(terminal) == 1
                    and (terminal[0].status or terminal[0].completed_status)
                    in {"Cancelled", "ApiCancelled"}
                    and classify_market(sources[0], snapshot).status == "CANCELLED"
                ):
                    entries[index] = replace(
                        attempt,
                        state="COMPLETED",
                        order_ids=(attempt.cancellation_order_id,),
                        resolution_captured_at=str(snapshot.captured_at),
                    )
                    changed = True
        if changed:
            self._write(tuple(entries))

    @_journal_update
    def record_market_cancellation(
        self, candidate: MarketCancellationCandidate
    ) -> None:
        entries = list(self._entries())
        matches = [
            i
            for i, entry in enumerate(entries)
            if entry.fingerprint == candidate.entry_fingerprint
            and entry.account == candidate.order.key.account
            and entry.con_id == candidate.order.key.con_id
            and entry.state == "SUBMITTED"
            and entry.order_ids == (candidate.order.order_id,)
            and entry.perm_ids == (candidate.order.perm_id,)
        ]
        if len(matches) != 1:
            raise ExecutionBlocked("the app-owned market journal record changed")
        index = matches[0]
        entries[index] = replace(entries[index], state="CANCELLED_CONFIRMED")
        self._write(tuple(entries))

    def market_entries(self, *, account: str, con_id: int) -> tuple[JournalEntry, ...]:
        return tuple(
            entry
            for entry in self._entries()
            if entry.account == account
            and entry.con_id == con_id
            and entry.fingerprint.startswith(
                ("market-exit:", "market-exit-many:", "market-exit-position:")
            )
        )

    @_journal_update
    def dismiss_cancelled_market(
        self, snapshot: BrokerSnapshot, fingerprint: str, attempt_captured_at: str
    ) -> JournalEntry:
        """Hide a cancelled market row while preserving its order and fills."""
        from .market_outcome import classify_market, market_snapshot_is_current

        self.record_executions(snapshot)
        matches = [
            entry
            for entry in self.market_entries(
                account=snapshot.selected.account, con_id=snapshot.selected.con_id
            )
            if entry.fingerprint == fingerprint
            and entry.snapshot_captured_at == attempt_captured_at
        ]
        if len(matches) != 1:
            raise ExecutionBlocked(
                "the cancelled market record is missing or ambiguous"
            )
        entry = matches[0]
        if (
            not market_snapshot_is_current(entry, snapshot)
            or classify_market(entry, snapshot).status != "CANCELLED"
        ):
            raise ExecutionBlocked("refresh and verify the market cancellation first")
        updated = replace(entry, hidden_from_workspace=True)
        self._write(tuple(updated if row == entry else row for row in self._entries()))
        return updated

    def trailing_entries(
        self, *, account: str, con_id: int
    ) -> tuple[JournalEntry, ...]:
        return tuple(
            entry
            for entry in self._entries()
            if entry.account == account
            and entry.con_id == con_id
            and entry.fingerprint.startswith("trailing-conversion:")
        )

    @_journal_update
    def record_trailing_change(self, candidate: TrailingChangeCandidate) -> None:
        entries = list(self._entries())
        matches = [
            index
            for index, entry in enumerate(entries)
            if entry.fingerprint == candidate.entry_fingerprint
            and entry.state == "SUBMITTED"
            and entry.perm_ids == (candidate.order.perm_id,)
            and entry.order_ids == (candidate.order.order_id,)
        ]
        if len(matches) != 1:
            raise ExecutionBlocked("the app-owned trailing journal record changed")
        index = matches[0]
        entry = entries[index]
        entries[index] = replace(
            entry,
            state="CANCELLED_CONFIRMED" if candidate.cancel else entry.state,
            trailing_value=format(candidate.trail_value, "f")
            if candidate.trail_value is not None and not candidate.cancel
            else entry.trailing_value,
            trailing_unit=candidate.trail_unit
            if candidate.trail_value is not None and not candidate.cancel
            else entry.trailing_unit,
            trailing_stop=format(candidate.stop_price, "f")
            if candidate.stop_price is not None
            else entry.trailing_stop,
            trailing_limit_offset=(
                format(candidate.limit_offset, "f")
                if candidate.limit_offset is not None
                else ""
            )
            if not candidate.cancel
            else entry.trailing_limit_offset,
            trailing_last_stop=format(candidate.stop_price, "f")
            if candidate.stop_price is not None
            else entry.trailing_last_stop,
            trailing_last_limit=(
                format(candidate.stop_price - candidate.limit_offset, "f")
                if candidate.stop_price is not None
                and candidate.limit_offset is not None
                else ""
            )
            if not candidate.cancel
            else entry.trailing_last_limit,
        )
        self._write(tuple(entries))

    @_journal_update
    def record_verified_price_updates(
        self,
        snapshot: BrokerSnapshot,
        updates: tuple[PriceUpdateCandidate, ...],
        percentages: dict[int, tuple[str, str]],
    ) -> None:
        """Persist verified amended display values on exact app-owned layers."""
        entries = list(self._entries())
        replacements: list[tuple[int, int, JournalLayer]] = []
        for update in updates:
            matches = [
                (entry_index, layer_index)
                for entry_index, entry in enumerate(entries)
                if entry.account == snapshot.selected.account
                and entry.con_id == snapshot.selected.con_id
                and len(entry.fingerprint) == 64
                and entry.state in {"SUBMITTED", "RECONCILED", "PARTIALLY_RECONCILED"}
                for layer_index, layer in enumerate(entry.layers)
                if layer.target_perm_id == update.layer.target_perm_id
                and layer.stop_perm_id == update.layer.stop_perm_id
            ]
            if len(matches) != 1 or update.layer.target_perm_id not in percentages:
                raise ExecutionBlocked("amended OCA layer has no unique journal record")
            entry_index, layer_index = matches[0]
            layer = entries[entry_index].layers[layer_index]
            target_percent, stop_percent = percentages[update.layer.target_perm_id]
            replacements.append(
                (
                    entry_index,
                    layer_index,
                    replace(
                        layer,
                        target_price=format(update.target_price, "f")
                        if update.target_price is not None
                        else layer.target_price,
                        stop_price=format(update.stop_price, "f")
                        if update.stop_price is not None
                        else layer.stop_price,
                        stop_limit_price=format(update.stop_limit_price, "f")
                        if update.stop_limit_price is not None
                        else layer.stop_limit_price,
                        stop_limit_offset=format(update.stop_limit_offset, "f")
                        if update.stop_limit_offset is not None
                        else layer.stop_limit_offset,
                        stop_limit_unit=update.stop_limit_unit or layer.stop_limit_unit,
                        target_percentage=target_percent
                        if update.target_price is not None
                        else layer.target_percentage,
                        stop_percentage=stop_percent
                        if update.stop_price is not None
                        else layer.stop_percentage,
                    ),
                )
            )
        for entry_index, layer_index, replacement in replacements:
            layers = list(entries[entry_index].layers)
            layers[layer_index] = replacement
            entries[entry_index] = replace(entries[entry_index], layers=tuple(layers))
        if replacements:
            self._write(tuple(entries))

    @_journal_update
    def record_pair_cancellation(self, candidate: MarketExitCandidate) -> None:
        """Retain confirmed cancellation on the exact app-owned source layer."""
        entries = list(self._entries())
        matches: list[tuple[int, int]] = []
        for entry_index, entry in enumerate(entries):
            if (
                entry.account != candidate.account
                or entry.con_id != candidate.con_id
                or entry.state
                not in {"SUBMITTED", "RECONCILED", "PARTIALLY_RECONCILED"}
            ):
                continue
            for layer_index, layer in enumerate(entry.layers):
                group = f"{_entry_oca_prefix(entry)}/tranche-{layer_index + 1}"
                if group != candidate.oca_group:
                    continue
                target_id, stop_id = layer.target_perm_id, layer.stop_perm_id
                if not target_id or not stop_id:
                    pair_ids = entry.perm_ids[layer_index * 2 : layer_index * 2 + 2]
                    if len(pair_ids) == 2:
                        target_id, stop_id = pair_ids
                if (not target_id or not stop_id) and {
                    candidate.target_perm_id,
                    candidate.stop_perm_id,
                } <= set(entry.perm_ids):
                    target_id, stop_id = (
                        candidate.target_perm_id,
                        candidate.stop_perm_id,
                    )
                if (
                    target_id == candidate.target_perm_id
                    and stop_id == candidate.stop_perm_id
                ):
                    matches.append((entry_index, layer_index))
        if len(matches) != 1:
            raise ExecutionBlocked("cancelled bracket source is missing or ambiguous")
        entry_index, layer_index = matches[0]
        entry = entries[entry_index]
        layers = list(entry.layers)
        layers[layer_index] = replace(layers[layer_index], cancelled=True)
        entries[entry_index] = replace(entry, layers=tuple(layers))
        self._write(tuple(entries))

    def stop_limit_rule(
        self, *, account: str, con_id: int, target_perm_id: int, stop_perm_id: int
    ) -> tuple[Decimal, str] | None:
        """Return only a rule saved for the exact app-owned bracket layer."""
        matches = [
            layer
            for entry in self._entries()
            if entry.account == account
            and entry.con_id == con_id
            and entry.state in {"SUBMITTED", "RECONCILED", "PARTIALLY_RECONCILED"}
            for layer in entry.layers
            if layer.target_perm_id == target_perm_id
            and layer.stop_perm_id == stop_perm_id
        ]
        if len(matches) != 1 or not matches[0].stop_limit_offset:
            return None
        layer = matches[0]
        if layer.stop_order_type != "STP LMT" or layer.stop_limit_unit not in {
            "percent",
            "dollars",
        }:
            return None
        try:
            offset = Decimal(layer.stop_limit_offset)
        except InvalidOperation:
            return None
        return (
            (offset, layer.stop_limit_unit)
            if offset.is_finite() and offset > 0
            else None
        )

    @_journal_update
    def mark_unknown(self, fingerprint: str, *, reason: str = "") -> JournalEntry:
        """Record an indeterminate outcome and its reason; never retry it."""
        updated = self.record_submission(fingerprint, order_ids=(), perm_ids=())
        if reason:
            entries = list(self._entries())
            for index in range(len(entries) - 1, -1, -1):
                if entries[index].fingerprint == fingerprint:
                    updated = replace(entries[index], submission_error=reason)
                    entries[index] = updated
                    self._write(tuple(entries))
                    break
        return updated

    @_journal_update
    def record_management_completion(
        self, fingerprint: str, *, order_ids: tuple[int, ...]
    ) -> JournalEntry:
        """Record a broker-confirmed management operation with no new orders."""
        entries = list(self._entries())
        for index in range(len(entries) - 1, -1, -1):
            entry = entries[index]
            if entry.fingerprint == fingerprint:
                updated = replace(
                    entry,
                    state="COMPLETED",
                    order_ids=order_ids,
                    perm_ids=(),
                )
                entries[index] = updated
                self._write(tuple(entries))
                return updated
        raise ExecutionBlocked(
            "management journal entry disappeared before acknowledgement"
        )

    @_journal_update
    def record_completed_orders(self, snapshot: BrokerSnapshot) -> None:
        """Recover planned layer IDs from exact app OCA groups for display only."""
        self._recover_confirmed_cancellations()
        entries = list(self._entries())
        ambiguous = ambiguous_oca_prefixes(entries)
        changed = False
        for index, entry in enumerate(entries):
            if (
                entry.account != snapshot.selected.account
                or entry.con_id != snapshot.selected.con_id
                or len(entry.fingerprint) != 64
                or not entry.layers
                or (
                    (entry.account, entry.con_id, _entry_oca_prefix(entry)) in ambiguous
                    and not entry.perm_ids
                )
            ):
                continue
            layers = list(entry.layers)
            for layer_index, layer in enumerate(layers):
                group = f"{_entry_oca_prefix(entry)}/tranche-{layer_index + 1}"
                candidates = [
                    (order.oca_group, order.action, order.order_type, order.perm_id)
                    for order in snapshot.working_orders
                    if order.key == snapshot.selected
                    and (
                        not entry.submission_client_id
                        or order.client_id == entry.submission_client_id
                    )
                ]
                if snapshot.completed_orders_complete:
                    candidates.extend(
                        (order.oca_group, order.action, order.order_type, order.perm_id)
                        for order in snapshot.completed_orders
                        if order.account == entry.account
                        and order.con_id == entry.con_id
                        and (
                            not entry.submission_client_id
                            or order.client_id == entry.submission_client_id
                        )
                    )
                for order_type, field in (
                    ("LMT", "target_perm_id"),
                    (layer.stop_order_type, "stop_perm_id"),
                ):
                    matching_ids = {
                        perm_id
                        for oca_group, action, kind, perm_id in candidates
                        if oca_group == group
                        and action == "SELL"
                        and kind == order_type
                        and perm_id > 0
                    }
                    if len(matching_ids) != 1:
                        continue
                    perm_id = next(iter(matching_ids))
                    if field == "target_perm_id":
                        if layer.target_perm_id in {0, perm_id}:
                            layer = replace(layer, target_perm_id=perm_id)
                    elif layer.stop_perm_id in {0, perm_id}:
                        layer = replace(layer, stop_perm_id=perm_id)
                layers[layer_index] = layer
            if tuple(layers) != entry.layers:
                entries[index] = replace(entry, layers=tuple(layers))
                changed = True
        if changed:
            self._write(tuple(entries))

    @_journal_update
    def _recover_confirmed_cancellations(self) -> None:
        """Apply earlier completed app cancellation receipts to their source layers."""
        entries = list(self._entries())
        changed = False
        for receipt in entries:
            if (
                receipt.state != "COMPLETED"
                or not receipt.fingerprint.startswith("cancel-bracket:")
                or len(receipt.order_ids) != 2
            ):
                continue
            matches = [
                (entry_index, layer_index)
                for entry_index, entry in enumerate(entries)
                if entry.account == receipt.account
                and entry.con_id == receipt.con_id
                and len(entry.fingerprint) == 64
                for layer_index in range(len(entry.layers))
                if set(entry.order_ids[layer_index * 2 : layer_index * 2 + 2])
                == set(receipt.order_ids)
            ]
            if len(matches) != 1:
                continue
            entry_index, layer_index = matches[0]
            entry = entries[entry_index]
            if entry.layers[layer_index].cancelled:
                continue
            layers = list(entry.layers)
            layers[layer_index] = replace(layers[layer_index], cancelled=True)
            entries[entry_index] = replace(entry, layers=tuple(layers))
            changed = True
        if changed:
            self._write(tuple(entries))

    @_journal_update
    def record_executions(self, snapshot: BrokerSnapshot) -> None:
        """Cache complete, exact-contract TWS fill evidence by permanent order ID."""
        if not snapshot.executions_complete:
            return
        entries = list(self._entries())
        ambiguous = ambiguous_oca_prefixes(entries)
        changed = False
        for index, entry in enumerate(entries):
            market_entry = entry.fingerprint.startswith(
                ("market-exit:", "market-exit-many:", "market-exit-position:")
            )
            bracket_entry = len(entry.fingerprint) == 64
            trailing_entry = (
                entry.fingerprint.startswith("trailing-conversion:")
                and len(entry.fingerprint.removeprefix("trailing-conversion:")) == 64
                and entry.state in {"SUBMITTED", "CANCELLED_CONFIRMED"}
                and entry.trailing_quantity > 0
                and len(entry.perm_ids) == 1
                and entry.perm_ids[0] > 0
            )
            if (
                entry.account != snapshot.selected.account
                or entry.con_id != snapshot.selected.con_id
                or not (bracket_entry or trailing_entry or market_entry)
                or (
                    bracket_entry
                    and (entry.account, entry.con_id, _entry_oca_prefix(entry))
                    in ambiguous
                    and not entry.perm_ids
                )
            ):
                continue
            known_ids = set(entry.perm_ids) | {
                perm_id
                for layer in entry.layers
                for perm_id in (layer.target_perm_id, layer.stop_perm_id)
                if perm_id > 0
            }
            if not known_ids:
                continue
            fills = {_execution_identity(fill.exec_id): fill for fill in entry.fills}
            for observed in snapshot.executions:
                if not _usable_execution(observed, snapshot, known_ids):
                    continue
                identity = _execution_identity(observed.exec_id)
                prior = fills.get(identity)
                if prior is not None and _execution_revision(
                    prior.exec_id
                ) > _execution_revision(observed.exec_id):
                    continue
                replacement = JournalFill(
                    exec_id=observed.exec_id,
                    perm_id=observed.perm_id,
                    side=observed.side,
                    quantity=format(observed.quantity, "f"),
                    price=format(observed.price, "f"),
                    time=observed.time,
                    realized_pnl=(
                        format(observed.realized_pnl, "f")
                        if observed.realized_pnl is not None
                        else prior.realized_pnl
                        if prior is not None and prior.exec_id == observed.exec_id
                        else None
                    ),
                    currency=observed.currency or (prior.currency if prior else ""),
                )
                fills[identity] = replacement
            updated_fills = tuple(sorted(fills.values(), key=lambda fill: fill.exec_id))
            if updated_fills != entry.fills:
                entries[index] = replace(entry, fills=updated_fills)
                changed = True
        if changed:
            self._write(tuple(entries))

    @_journal_update
    def record_trailing_cancellations(
        self, snapshot: BrokerSnapshot
    ) -> tuple[JournalEntry, ...]:
        """Persist only fresh, exact terminal cancellation evidence for owned trails."""
        from .trailing_outcome import classify_trailing

        self.record_executions(snapshot)
        entries = list(self._entries())
        cancelled = []
        for index, entry in enumerate(entries):
            if entry.state != "SUBMITTED" or not entry.fingerprint.startswith(
                "trailing-conversion:"
            ):
                continue
            if classify_trailing(entry, snapshot).status == "CANCELLED":
                updated = replace(
                    entry,
                    state="CANCELLED_CONFIRMED",
                    resolution_captured_at=str(snapshot.captured_at),
                )
                entries[index] = updated
                cancelled.append(updated)
        # An uncertain cancellation receipt is distinct from the source order.
        # Resolve only an explicitly linked attempt using fresh terminal evidence,
        # including when the source was already reconciled by an earlier refresh.
        resolved = False
        for index, attempt in enumerate(entries):
            if (
                not attempt.fingerprint.startswith("cancel-trailing:")
                or attempt.state not in {"PREPARED", "SUBMISSION_UNKNOWN"}
                or not attempt.cancellation_source
                or attempt.cancellation_order_id <= 0
                or attempt.cancellation_perm_id <= 0
                or attempt.account != snapshot.selected.account
                or attempt.con_id != snapshot.selected.con_id
            ):
                continue
            try:
                captured = Decimal(attempt.snapshot_captured_at)
                later = captured.is_finite() and snapshot.captured_at > captured
            except (InvalidOperation, ValueError):
                later = False
            sources = [
                entry
                for entry in entries
                if entry.fingerprint == attempt.cancellation_source
                and entry.fingerprint.startswith("trailing-conversion:")
                and entry.account == attempt.account
                and entry.con_id == attempt.con_id
                and entry.order_ids == (attempt.cancellation_order_id,)
                and entry.perm_ids == (attempt.cancellation_perm_id,)
                and entry.state in {"SUBMITTED", "CANCELLED_CONFIRMED"}
            ]
            if (
                later
                and len(sources) == 1
                and classify_trailing(sources[0], snapshot).status == "CANCELLED"
            ):
                entries[index] = replace(
                    attempt,
                    state="COMPLETED",
                    order_ids=(attempt.cancellation_order_id,),
                    resolution_captured_at=str(snapshot.captured_at),
                )
                resolved = True
        if cancelled or resolved:
            self._write(tuple(entries))
        return tuple(cancelled)

    @_journal_update
    def record_trailing_prices(self, snapshot: BrokerSnapshot) -> None:
        """Keep the last positive TWS-reported trigger for an exact owned trail."""
        entries = list(self._entries())
        changed = False
        for index, entry in enumerate(entries):
            if (
                entry.state != "SUBMITTED"
                or entry.account != snapshot.selected.account
                or entry.con_id != snapshot.selected.con_id
                or len(entry.perm_ids) != 1
                or entry.trailing_quantity <= 0
            ):
                continue
            matches = [
                order
                for order in snapshot.working_orders
                if order.perm_id == entry.perm_ids[0]
                and order.key == snapshot.selected
                and order.action == "SELL"
                and order.order_type in {"TRAIL", "TRAIL LIMIT"}
            ]
            if len(matches) != 1 or matches[0].stop_price is None:
                continue
            stop = matches[0].stop_price
            if not stop.is_finite() or stop <= 0:
                continue
            limit = ""
            if entry.trailing_limit_offset:
                try:
                    offset = Decimal(entry.trailing_limit_offset)
                except InvalidOperation:
                    continue
                if not offset.is_finite() or offset <= 0 or stop <= offset:
                    continue
                limit = format(stop - offset, "f")
            updated = replace(
                entry,
                trailing_last_stop=format(stop, "f"),
                trailing_last_limit=limit,
            )
            if updated != entry:
                entries[index] = updated
                changed = True
        if changed:
            self._write(tuple(entries))

    @_journal_update
    def reconcile_snapshot(
        self,
        snapshot: BrokerSnapshot,
    ) -> tuple[JournalEntry, ...]:
        """Adopt complete, app-identifiable OCA pairs observed from TWS.

        This does not turn an incomplete or arbitrary external order into an
        app-owned order.  Every observed order must use the plan fingerprint's
        OCA-group prefix, have a permanent ID, and form a complete SELL LMT /
        SELL STP pair. If an unknown submission has since lost a sibling pair
        in TWS, its surviving complete pairs can be recovered safely as
        ``PARTIALLY_RECONCILED``. The original expected count is retained so a
        later snapshot can promote the entry once every planned order is
        observed. Older journals have no count and are marked ``RECONCILED``.
        """
        if (
            not snapshot.connected
            or not snapshot.complete
            or not snapshot.fresh
            or not snapshot.paper_account_verified
            or snapshot.errors
        ):
            return ()
        entries = list(self._entries())
        ambiguous = ambiguous_oca_prefixes(entries)
        reconciled: list[JournalEntry] = []
        changed = False
        for index, entry in enumerate(entries):
            if (
                entry.state
                not in {
                    "PREPARED",
                    "SUBMITTED",
                    "SUBMISSION_UNKNOWN",
                    "PARTIALLY_RECONCILED",
                }
                or entry.account != snapshot.selected.account
                or entry.con_id != snapshot.selected.con_id
                or (entry.account, entry.con_id, _entry_oca_prefix(entry)) in ambiguous
            ):
                continue
            if self._cancelled_submission_attempt(entry, snapshot):
                entries[index] = replace(entry, state="CANCELLED")
                changed = True
                continue
            observed = _complete_app_oca_orders(snapshot, entry)
            if not observed:
                continue
            state = (
                "RECONCILED"
                if not entry.expected_order_count
                or len(observed) == entry.expected_order_count
                else "PARTIALLY_RECONCILED"
            )
            updated = replace(
                entry,
                state=state,
                order_ids=tuple(order.order_id for order in observed),
                perm_ids=tuple(order.perm_id for order in observed),
                submission_error=(
                    entry.submission_error if state != "RECONCILED" else ""
                ),
            )
            entries[index] = updated
            reconciled.append(updated)
            changed = True
        if changed:
            self._write(tuple(entries))
        return tuple(reconciled)

    def _entries(self) -> tuple[JournalEntry, ...]:
        try:
            payload = json.loads(self._path.read_text())
        except FileNotFoundError:
            return ()
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ExecutionBlocked(
                f"execution journal is unreadable: {error}"
            ) from error
        if not isinstance(payload, list):
            raise ExecutionBlocked("execution journal has an invalid format")
        try:
            return tuple(
                JournalEntry(
                    fingerprint=str(item["fingerprint"]),
                    account=str(item["account"]),
                    con_id=int(item["con_id"]),
                    state=str(item["state"]),
                    expected_order_count=int(item.get("expected_order_count", 0)),
                    order_ids=tuple(int(value) for value in item.get("order_ids", ())),
                    perm_ids=tuple(int(value) for value in item.get("perm_ids", ())),
                    snapshot_captured_at=str(item.get("snapshot_captured_at", "")),
                    resolution_captured_at=str(item.get("resolution_captured_at", "")),
                    oca_prefix=str(item.get("oca_prefix", "")),
                    submission_error=str(item.get("submission_error", "")),
                    submission_client_id=int(item.get("submission_client_id", 0)),
                    market_quantity=int(item.get("market_quantity", 0)),
                    market_reference_bid=str(item.get("market_reference_bid", "")),
                    cancellation_source=str(item.get("cancellation_source", "")),
                    cancellation_order_id=int(item.get("cancellation_order_id", 0)),
                    cancellation_perm_id=int(item.get("cancellation_perm_id", 0)),
                    hidden_from_workspace=bool(
                        item.get("hidden_from_workspace", False)
                    ),
                    layers=tuple(
                        JournalLayer(
                            quantity=int(layer["quantity"]),
                            target_price=str(layer["target_price"]),
                            stop_price=str(layer["stop_price"]),
                            tif=str(layer["tif"]),
                            stop_order_type=str(layer.get("stop_order_type", "STP")),
                            stop_limit_price=str(layer.get("stop_limit_price", "")),
                            stop_limit_offset=str(layer.get("stop_limit_offset", "")),
                            stop_limit_unit=str(layer.get("stop_limit_unit", "")),
                            target_perm_id=int(layer.get("target_perm_id", 0)),
                            stop_perm_id=int(layer.get("stop_perm_id", 0)),
                            target_percentage=str(layer.get("target_percentage", "")),
                            stop_percentage=str(layer.get("stop_percentage", "")),
                            cancelled=bool(layer.get("cancelled", False)),
                            hidden_from_workspace=bool(
                                layer.get("hidden_from_workspace", False)
                            ),
                        )
                        for layer in item.get("layers", ())
                    ),
                    fills=tuple(
                        JournalFill(
                            exec_id=str(fill["exec_id"]),
                            perm_id=int(fill["perm_id"]),
                            side=str(fill["side"]),
                            quantity=str(fill["quantity"]),
                            price=str(fill["price"]),
                            time=str(fill["time"]),
                            realized_pnl=(
                                None
                                if fill.get("realized_pnl") is None
                                else str(fill["realized_pnl"])
                            ),
                            currency=str(fill.get("currency", "")),
                        )
                        for fill in item.get("fills", ())
                    ),
                    trailing_quantity=int(item.get("trailing_quantity", 0)),
                    trailing_stop=str(item.get("trailing_stop", "")),
                    trailing_value=str(item.get("trailing_value", "")),
                    trailing_unit=str(item.get("trailing_unit", "")),
                    trailing_limit_offset=str(item.get("trailing_limit_offset", "")),
                    trailing_tif=str(item.get("trailing_tif", "")),
                    trailing_last_stop=str(item.get("trailing_last_stop", "")),
                    trailing_last_limit=str(item.get("trailing_last_limit", "")),
                )
                for item in payload
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ExecutionBlocked(
                "execution journal contains an invalid entry"
            ) from error

    @_journal_update
    def _write(self, entries: tuple[JournalEntry, ...]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps([asdict(entry) for entry in entries], indent=2))
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, self._path)
        descriptor = os.open(self._path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def require_paper_management_snapshot(snapshot: BrokerSnapshot) -> None:
    """Validate TWS/account safety before an app-owned order modification."""
    if (
        not snapshot.paper_account_verified
        or not snapshot.selected.account.upper().startswith("DU")
    ):
        raise ExecutionBlocked("paper account verification is required")
    if not snapshot.connected or not snapshot.complete or not snapshot.fresh:
        raise ExecutionBlocked("a complete, fresh connection snapshot is required")
    if snapshot.errors or snapshot.connection_epoch <= 0:
        raise ExecutionBlocked("the connection snapshot has unresolved broker errors")
    if (
        snapshot.position.key != snapshot.selected
        or snapshot.contract.con_id != snapshot.selected.con_id
        or snapshot.contract.sec_type != "OPT"
    ):
        raise ExecutionBlocked(
            "the selected option contract does not match the position"
        )
    if not snapshot.localhost_only:
        raise ExecutionBlocked("localhost-only TWS access is required")
    if not snapshot.api_read_only_observed or snapshot.read_only_api:
        raise ExecutionBlocked("TWS must explicitly report API read-only mode disabled")


def require_position_market_session(snapshot: BrokerSnapshot) -> None:
    """For SPX/XSP, require the exact contract's TWS regular session for MKT."""
    if snapshot.contract.trading_class.upper() not in {"SPX", "SPXW", "SPXPM", "XSP"}:
        return
    unknown = "TWS regular trading hours for this option could not be verified"
    if snapshot.server_time is None or not snapshot.hours_time_zone:
        raise ExecutionBlocked(unknown)
    try:
        zone = ZoneInfo(snapshot.hours_time_zone)
        now = datetime.fromtimestamp(snapshot.server_time, zone)
        date = now.strftime("%Y%m%d")
        sessions = [
            item.partition(":")[2]
            for item in snapshot.liquid_hours.split(";")
            if item.startswith(f"{date}:")
        ]
        if len(sessions) != 1 or not sessions[0]:
            raise ValueError("missing or ambiguous regular session")
        intervals = []
        if sessions[0] != "CLOSED":
            for span in sessions[0].split(","):
                start, end = span.split("-")
                if ":" not in start:
                    start = f"{date}:{start}"
                if ":" not in end:
                    end = f"{date}:{end}"
                opening, closing = (
                    datetime.strptime(value, "%Y%m%d:%H%M").replace(tzinfo=zone)
                    for value in (start, end)
                )
                if closing <= opening:
                    raise ValueError("invalid regular session interval")
                intervals.append((opening, closing))
    except (ValueError, OverflowError, OSError, ZoneInfoNotFoundError) as error:
        raise ExecutionBlocked(unknown) from error
    if not any(opening <= now < closing for opening, closing in intervals):
        raise ExecutionBlocked(
            "SPX and XSP market exits require the contract's regular trading hours. "
            "Use a limit order in TWS during an eligible extended session"
        )


def require_paper_execution_snapshot(
    snapshot: BrokerSnapshot,
    plan: PlanResult,
) -> None:
    """Validate a fresh, quantity-safe plan before opening a TWS writer."""
    if (
        plan.status is not PlanStatus.VALID
        or plan.fingerprint is None
        or not plan.pairs
    ):
        raise ExecutionBlocked("the refreshed plan is not valid")
    outside_rth = supports_outside_rth(snapshot)
    if any(
        pair.target.outside_rth != outside_rth or pair.stop.outside_rth != outside_rth
        for pair in plan.pairs
    ):
        raise ExecutionBlocked(
            "the bracket Outside RTH setting does not match the verified contract"
        )
    if any(
        pair.target.order_type != "LMT"
        or pair.stop.order_type not in {"STP", "STP LMT"}
        or (
            pair.stop.order_type == "STP LMT"
            and (
                pair.stop.limit_price is None
                or not pair.stop.limit_price.is_finite()
                or not pair.stop.rounded_price.is_finite()
                or not 0 < pair.stop.limit_price < pair.stop.rounded_price
            )
        )
        or (pair.stop.order_type == "STP" and pair.stop.limit_price is not None)
        for pair in plan.pairs
    ):
        raise ExecutionBlocked("the bracket stop type or limit price is invalid")
    groups: set[str] = set()
    for pair in plan.pairs:
        target, stop = pair.target, pair.stop
        if (
            pair.quantity <= 0
            or target.quantity != pair.quantity
            or stop.quantity != pair.quantity
            or any(
                intent.account != snapshot.selected.account
                or intent.con_id != snapshot.selected.con_id
                or intent.action != "SELL"
                or intent.oca_type != 2
                or intent.tif != "GTC"
                for intent in (target, stop)
            )
            or target.tif != stop.tif
            or target.logical_oca_group != stop.logical_oca_group
            or not target.logical_oca_group
            or target.logical_oca_group in groups
        ):
            raise ExecutionBlocked("the bracket pair identity or quantity is invalid")
        groups.add(target.logical_oca_group)
        try:
            prices: tuple[Decimal, ...] = (target.rounded_price, stop.rounded_price)
            if stop.limit_price is not None:
                prices += (stop.limit_price,)
            if any(
                not price.is_finite()
                or price <= 0
                or round_up_price(price, snapshot.market_rule.bands) != price
                for price in prices
            ):
                raise ValueError("price is not on the verified market rule")
        except (InvalidOperation, ValueError) as error:
            raise ExecutionBlocked(
                "the bracket contains an invalid price increment"
            ) from error
    require_paper_management_snapshot(snapshot)
    reserved, failures = closing_order_allocation(snapshot)
    if failures or reserved != plan.allocated_quantity:
        raise ExecutionBlocked("existing order reservations changed or are ambiguous")
    if (
        Decimal(plan.available_quantity) != snapshot.position.quantity - reserved
        or plan.planned_quantity > plan.available_quantity
        or sum(pair.quantity for pair in plan.pairs) != plan.planned_quantity
    ):
        raise ExecutionBlocked(
            "the refreshed plan exceeds verified available contracts"
        )


class PaperExecutionService:
    """The one application service permitted to call the isolated paper writer.

    A fresh plan must already have been built from the immediate pre-send
    snapshot.  The journal is written before opening TWS so a timeout or a
    process crash can never lead to an automatic duplicate submission.
    """

    def __init__(
        self,
        transport: PaperOrderTransport,
        journal: ExecutionJournal,
    ) -> None:
        self._transport = transport
        self._journal = journal

    def _record_submission(
        self,
        fingerprint: str,
        *,
        order_ids: tuple[int, ...],
        perm_ids: tuple[int, ...],
    ) -> JournalEntry:
        try:
            return self._journal.record_submission(
                fingerprint, order_ids=order_ids, perm_ids=perm_ids
            )
        except ExecutionOutcomeUnknown:
            raise
        except ExecutionBlocked as error:
            raise ExecutionOutcomeUnknown(
                f"TWS acknowledged the order but its journal receipt could not "
                f"be saved: {error}"
            ) from error

    def submit(
        self,
        snapshot: BrokerSnapshot,
        plan: PlanResult,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
        stop_limit_offset: Decimal | None = None,
        stop_limit_unit: str = "",
    ) -> SubmissionReceipt:
        require_paper_execution_snapshot(
            snapshot,
            plan,
        )
        if (
            any(pair.stop.order_type == "STP LMT" for pair in plan.pairs)
            and stop_limit_offset is None
        ):
            raise ExecutionBlocked("a new STP LMT bracket needs its offset rule")
        entry = self._journal.begin(
            snapshot,
            plan,
            stop_limit_offset=stop_limit_offset,
            stop_limit_unit=stop_limit_unit,
            submission_client_id=client_id,
        )
        submission_plan = plan
        if entry.oca_prefix:
            submission_plan = replace(
                plan,
                pairs=tuple(
                    replace(
                        pair,
                        target=replace(
                            pair.target,
                            logical_oca_group=f"{entry.oca_prefix}/tranche-{index}",
                        ),
                        stop=replace(
                            pair.stop,
                            logical_oca_group=f"{entry.oca_prefix}/tranche-{index}",
                        ),
                    )
                    for index, pair in enumerate(plan.pairs, start=1)
                ),
            )
        try:
            result = self._transport.submit(
                snapshot,
                submission_plan,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            order_ids = tuple(int(value) for value in result.order_ids)
            perm_ids = tuple(int(value) for value in result.perm_ids)
            if not _complete_acknowledgement(
                entry.expected_order_count, order_ids, perm_ids
            ):
                raise ExecutionBlocked(
                    "TWS acknowledgement was incomplete or ambiguous"
                )
        except Exception as error:
            self._journal.mark_unknown(entry.fingerprint, reason=str(error))
            if isinstance(error, ExecutionOutcomeUnknown):
                raise
            raise ExecutionOutcomeUnknown(
                f"TWS submission was not fully acknowledged: {error}"
            ) from error
        return SubmissionReceipt(
            self._record_submission(
                entry.fingerprint,
                order_ids=order_ids,
                perm_ids=perm_ids,
            )
        )

    def reconcile_snapshot(self, snapshot: BrokerSnapshot) -> tuple[JournalEntry, ...]:
        """Record broker-observed app OCA pairs after an interrupted send."""
        return self._journal.reconcile_snapshot(snapshot)

    def confirm_cancelled_unknown(
        self, snapshot: BrokerSnapshot, fingerprint: str, *, confirmed_in_tws: bool
    ) -> JournalEntry:
        """Release an unresolved draft only after operator and broker checks agree."""
        return self._journal.confirm_cancelled_unknown(
            snapshot, fingerprint, confirmed_in_tws=confirmed_in_tws
        )

    def confirm_cancelled_layer(
        self,
        snapshot: BrokerSnapshot,
        fingerprint: str,
        layer_index: int,
        *,
        confirmed_in_tws: bool,
    ) -> JournalEntry:
        return self._journal.confirm_cancelled_layer(
            snapshot, fingerprint, layer_index, confirmed_in_tws=confirmed_in_tws
        )

    def dismiss_cancelled_layer(
        self,
        snapshot: BrokerSnapshot,
        fingerprint: str,
        attempt_captured_at: str,
        layer_index: int,
    ) -> JournalEntry:
        return self._journal.dismiss_cancelled_layer(
            snapshot, fingerprint, attempt_captured_at, layer_index
        )

    def dismiss_cancelled_trailing(
        self, snapshot: BrokerSnapshot, fingerprint: str, attempt_captured_at: str
    ) -> JournalEntry:
        return self._journal.dismiss_cancelled_trailing(
            snapshot, fingerprint, attempt_captured_at
        )

    def dismiss_cancelled_market(
        self, snapshot: BrokerSnapshot, fingerprint: str, attempt_captured_at: str
    ) -> JournalEntry:
        return self._journal.dismiss_cancelled_market(
            snapshot, fingerprint, attempt_captured_at
        )

    def record_completed_orders(self, snapshot: BrokerSnapshot) -> None:
        """Persist exact layer identifiers found in completed TWS orders."""
        self._journal.record_completed_orders(snapshot)

    def record_executions(self, snapshot: BrokerSnapshot) -> None:
        """Persist read-only fill and realized P&L observations."""
        self._journal.record_executions(snapshot)

    def record_trailing_cancellations(
        self, snapshot: BrokerSnapshot
    ) -> tuple[JournalEntry, ...]:
        return self._journal.record_trailing_cancellations(snapshot)

    def record_trailing_prices(self, snapshot: BrokerSnapshot) -> None:
        """Persist exact app-owned trailing prices observed in TWS."""
        self._journal.record_trailing_prices(snapshot)

    def record_verified_price_updates(
        self,
        snapshot: BrokerSnapshot,
        updates: tuple[PriceUpdateCandidate, ...],
        percentages: dict[int, tuple[str, str]],
    ) -> None:
        self._journal.record_verified_price_updates(snapshot, updates, percentages)

    def owned_perm_ids(self, *, account: str, con_id: int) -> frozenset[int]:
        """Return only journal-proven app-owned broker order IDs."""
        return self._journal.owned_perm_ids(account=account, con_id=con_id)

    def submission_entries(
        self, *, account: str, con_id: int
    ) -> tuple[JournalEntry, ...]:
        """Expose durable submission attempts to the read-only UI."""
        return self._journal.submission_entries(account=account, con_id=con_id)

    def trailing_entries(
        self, *, account: str, con_id: int
    ) -> tuple[JournalEntry, ...]:
        return self._journal.trailing_entries(account=account, con_id=con_id)

    def record_market_outcomes(self, snapshot: BrokerSnapshot) -> None:
        self._journal.record_market_outcomes(snapshot)

    def market_entries(self, *, account: str, con_id: int) -> tuple[JournalEntry, ...]:
        return self._journal.market_entries(account=account, con_id=con_id)

    def prepare_market_cancellation(
        self, snapshot: BrokerSnapshot, *, perm_id: int, expected_client_id: int
    ) -> MarketCancellationCandidate:
        require_paper_management_snapshot(snapshot)
        if (
            snapshot.errors
            or not snapshot.executions_complete
            or not snapshot.completed_orders_complete
        ):
            raise ExecutionBlocked("fresh complete order and fill history is required")
        contract = snapshot.contract
        if (
            snapshot.position.key != snapshot.selected
            or contract.con_id != snapshot.selected.con_id
            or contract.sec_type != "OPT"
            or contract.currency != "USD"
            or not contract.expiry
            or contract.right not in {"C", "P"}
            or not contract.trading_class
            or not contract.multiplier.is_finite()
            or contract.multiplier <= 0
            or not contract.strike.is_finite()
            or contract.strike <= 0
        ):
            raise ExecutionBlocked(
                "the selected option contract is incomplete or changed"
            )
        entries = [
            entry
            for entry in self.market_entries(
                account=snapshot.selected.account, con_id=snapshot.selected.con_id
            )
            if entry.state == "SUBMITTED"
            and entry.perm_ids == (perm_id,)
            and len(entry.order_ids) == 1
        ]
        orders = [
            order
            for order in snapshot.working_orders
            if order.key == snapshot.selected and order.perm_id == perm_id
        ]
        if len(entries) != 1 or len(orders) != 1:
            raise ExecutionBlocked(
                "the app-owned market order is missing or ambiguous; it may have filled"
            )
        entry, order = entries[0], orders[0]
        if (
            order.order_id != entry.order_ids[0]
            or order.client_id != expected_client_id
            or order.action != "SELL"
            or order.order_type != "MKT"
            or order.tif != "GTC"
            or order.oca_group
            or order.parent_id
            or order.remaining <= 0
            or order.status not in {"Submitted", "PreSubmitted"}
        ):
            raise ExecutionBlocked("the market order is no longer safely cancellable")
        return MarketCancellationCandidate(
            entry.fingerprint, replace(order, observed_at=Decimal("0"))
        )

    def cancel_market(
        self,
        snapshot: BrokerSnapshot,
        candidate: MarketCancellationCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> SubmissionReceipt:
        fresh = self.prepare_market_cancellation(
            snapshot, perm_id=candidate.order.perm_id, expected_client_id=client_id
        )
        if fresh != candidate:
            raise ExecutionBlocked(
                "the market order changed after review; check fills and review again"
            )
        transport = self._transport
        if not isinstance(transport, PaperMarketCancellationTransport):
            raise ExecutionBlocked("the paper transport cannot cancel market orders")
        entry = self._journal.begin_management(
            snapshot,
            operation="cancel-market",
            market_cancellation=candidate,
            material=(
                candidate.entry_fingerprint,
                candidate.order.order_id,
                candidate.order.perm_id,
                candidate.order.remaining,
            ),
            expected_order_count=1,
        )
        try:
            result = transport.cancel_market(
                snapshot,
                candidate,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            if tuple(result.order_ids) != (candidate.order.order_id,):
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge the exact market cancellation"
                )
        except Exception as error:
            self._journal.mark_unknown(entry.fingerprint, reason=str(error))
            raise
        completed = self._journal.record_management_completion(
            entry.fingerprint, order_ids=(candidate.order.order_id,)
        )
        self._journal.record_market_cancellation(candidate)
        return SubmissionReceipt(completed)

    def prepare_trailing_change(
        self,
        snapshot: BrokerSnapshot,
        *,
        perm_id: int,
        expected_client_id: int,
        stop_price: Decimal | None = None,
        limit_offset: Decimal | None = None,
        cancel: bool = False,
        trail_value: Decimal | None = None,
        trail_unit: str = "dollars",
    ) -> TrailingChangeCandidate:
        require_paper_management_snapshot(snapshot)
        if not snapshot.executions_complete or not snapshot.completed_orders_complete:
            raise ExecutionBlocked("complete order and fill history is required")
        contract = snapshot.contract
        if (
            contract.con_id != snapshot.selected.con_id
            or contract.sec_type != "OPT"
            or contract.currency != "USD"
            or not contract.expiry
            or not contract.right
            or not contract.trading_class
            or not contract.multiplier.is_finite()
            or contract.multiplier <= 0
            or not contract.strike.is_finite()
            or contract.strike <= 0
        ):
            raise ExecutionBlocked("the selected option contract is incomplete")
        entries = [
            entry
            for entry in self.trailing_entries(
                account=snapshot.selected.account, con_id=snapshot.selected.con_id
            )
            if entry.state == "SUBMITTED"
            and entry.perm_ids == (perm_id,)
            and len(entry.order_ids) == 1
        ]
        orders = [
            order
            for order in snapshot.working_orders
            if order.perm_id == perm_id and order.key == snapshot.selected
        ]
        if len(entries) != 1 or len(orders) != 1:
            raise ExecutionBlocked(
                "the app-owned trailing order is missing or ambiguous"
            )
        entry, order = entries[0], orders[0]
        if (
            order.order_id != entry.order_ids[0]
            or order.client_id != expected_client_id
            or order.action != "SELL"
            or order.order_type
            != ("TRAIL LIMIT" if entry.trailing_limit_offset else "TRAIL")
            or order.status not in {"Submitted", "PreSubmitted"}
            or order.tif != "GTC"
            or order.oca_group
            or order.parent_id
            or order.remaining <= 0
            or order.remaining > snapshot.position.quantity
            or order.remaining != Decimal(entry.trailing_quantity)
            or order.stop_price is None
            or not order.stop_price.is_finite()
            or order.stop_price <= 0
        ):
            raise ExecutionBlocked("the trailing order is no longer safely modifiable")
        _, failures = closing_order_allocation(snapshot)
        for failure in failures:
            if failure.code != "POSITION_FULLY_ALLOCATED":
                raise ExecutionBlocked(failure.message)
        try:
            expected_value = Decimal(entry.trailing_value)
            expected_offset = (
                Decimal(entry.trailing_limit_offset)
                if entry.trailing_limit_offset
                else None
            )
        except InvalidOperation as error:
            raise ExecutionBlocked("the trailing journal prices are invalid") from error
        if (
            order.trailing_percent
            if entry.trailing_unit == "percent"
            else order.trailing_amount
        ) != expected_value:
            raise ExecutionBlocked("the trailing amount changed in TWS")
        if entry.trailing_limit_offset and order.limit_offset != expected_offset:
            raise ExecutionBlocked("the trailing limit gap changed in TWS")
        if not entry.trailing_limit_offset and order.limit_offset is not None:
            raise ExecutionBlocked("the trailing order type changed in TWS")
        if not cancel:
            if trail_value is not None:
                if (
                    trail_unit not in {"dollars", "percent"}
                    or not trail_value.is_finite()
                    or trail_value <= 0
                    or (trail_unit == "percent" and trail_value >= 100)
                ):
                    raise ExecutionBlocked("enter a positive STP trail below 100%")
                if trail_unit == "dollars":
                    try:
                        if (
                            round_up_price(trail_value, snapshot.market_rule.bands)
                            != trail_value
                        ):
                            raise ExecutionBlocked(
                                "the dollar trail is not on a valid price increment"
                            )
                    except (ValueError, TypeError) as error:
                        raise ExecutionBlocked(
                            "the option market rule is invalid"
                        ) from error
            if stop_price is None or not stop_price.is_finite() or stop_price <= 0:
                raise ExecutionBlocked("enter a positive STP price")
            if (
                not snapshot.quote.fresh
                or snapshot.quote.bid is None
                or not snapshot.quote.bid.is_finite()
                or stop_price >= snapshot.quote.bid
            ):
                raise ExecutionBlocked(
                    "a fresh bid above the new STP price is required"
                )
            if limit_offset is not None and (
                not limit_offset.is_finite() or limit_offset <= 0
            ):
                raise ExecutionBlocked("enter a positive trailing limit gap")
            if snapshot.market_rule.exchange != snapshot.contract.exchange:
                raise ExecutionBlocked("the option market rule changed")
            bands = snapshot.market_rule.bands
            try:
                prices_valid = round_down_price(stop_price, bands) == stop_price and (
                    limit_offset is None
                    or (
                        round_up_price(limit_offset, bands) == limit_offset
                        and stop_price > limit_offset
                    )
                )
            except (ValueError, TypeError) as error:
                raise ExecutionBlocked("the option market rule is invalid") from error
            if not prices_valid:
                raise ExecutionBlocked(
                    "STP or limit gap is outside valid price increments"
                )
            if (
                stop_price == order.stop_price
                and limit_offset == order.limit_offset
                and (
                    trail_value is None
                    or (
                        trail_value == expected_value
                        and trail_unit == entry.trailing_unit
                    )
                )
            ):
                raise ExecutionBlocked("the trailing prices have not changed")
        return TrailingChangeCandidate(
            entry.fingerprint,
            replace(order, observed_at=Decimal("0")),
            stop_price,
            limit_offset,
            cancel,
            trail_value,
            trail_unit,
        )

    def submit_trailing_change(
        self,
        snapshot: BrokerSnapshot,
        candidate: TrailingChangeCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> SubmissionReceipt:
        refreshed = self.prepare_trailing_change(
            snapshot,
            perm_id=candidate.order.perm_id,
            expected_client_id=client_id,
            stop_price=candidate.stop_price,
            limit_offset=candidate.limit_offset,
            cancel=candidate.cancel,
            trail_value=candidate.trail_value,
            trail_unit=candidate.trail_unit,
        )
        if refreshed != candidate:
            raise ExecutionBlocked("the trailing order changed after review")
        transport = self._transport
        if not isinstance(transport, PaperTrailingChangeTransport):
            raise ExecutionBlocked("the paper transport cannot change trailing orders")
        entry = self._journal.begin_management(
            snapshot,
            operation="cancel-trailing" if candidate.cancel else "amend-trailing",
            trailing_cancellation=candidate if candidate.cancel else None,
            material=(
                candidate.entry_fingerprint,
                candidate.order.order_id,
                candidate.order.perm_id,
                candidate.order.stop_price,
                candidate.order.limit_offset,
                candidate.stop_price,
                candidate.limit_offset,
                candidate.trail_value,
                candidate.trail_unit,
            ),
            expected_order_count=1,
        )
        try:
            result = transport.change_trailing(
                snapshot,
                candidate,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            if tuple(result.order_ids) != (candidate.order.order_id,) or (
                not candidate.cancel
                and tuple(result.perm_ids) != (candidate.order.perm_id,)
            ):
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge the exact trailing order"
                )
        except Exception as error:
            self._journal.mark_unknown(entry.fingerprint, reason=str(error))
            raise
        completed = self._journal.record_management_completion(
            entry.fingerprint, order_ids=(candidate.order.order_id,)
        )
        self._journal.record_trailing_change(candidate)
        return SubmissionReceipt(completed)

    def prepare_position_market_exit(
        self,
        snapshot: BrokerSnapshot,
        *,
        target_perm_ids: tuple[int, ...],
        expected_client_id: int,
    ) -> PositionMarketExitPlan:
        require_paper_management_snapshot(snapshot)
        require_position_market_session(snapshot)
        contract = snapshot.contract
        quantity = snapshot.position.quantity
        if (
            contract.con_id != snapshot.selected.con_id
            or contract.sec_type != "OPT"
            or contract.currency != "USD"
            or not contract.expiry
            or not contract.right
            or not contract.trading_class
            or not contract.multiplier.is_finite()
            or contract.multiplier <= 0
            or not contract.strike.is_finite()
            or contract.strike <= 0
            or snapshot.position.key != snapshot.selected
            or snapshot.connection_epoch <= 0
            or not quantity.is_finite()
            or quantity <= 0
            or quantity != quantity.to_integral_value()
            or not snapshot.executions_complete
            or not snapshot.completed_orders_complete
        ):
            raise ExecutionBlocked(
                "a complete long option position and fill history is required"
            )
        pairs = (
            self.prepare_market_exits(
                snapshot,
                target_perm_ids=target_perm_ids,
                expected_client_id=expected_client_id,
            )
            if target_perm_ids
            else ()
        )
        trails = [
            order
            for order in snapshot.working_orders
            if order.key == snapshot.selected
            and order.order_type in {"TRAIL", "TRAIL LIMIT"}
        ]
        if len(trails) > 1:
            raise ExecutionBlocked("multiple working trails are not supported")
        trail = (
            self.prepare_trailing_change(
                snapshot,
                perm_id=trails[0].perm_id,
                expected_client_id=expected_client_id,
                cancel=True,
            )
            if trails
            else None
        )
        owned = {
            id_ for pair in pairs for id_ in (pair.target_perm_id, pair.stop_perm_id)
        }
        if trail is not None:
            owned.add(trail.order.perm_id)
        if {
            order.perm_id
            for order in snapshot.working_orders
            if order.key == snapshot.selected
        } != owned:
            raise ExecutionBlocked("another working order exists for this option")
        return PositionMarketExitPlan(
            snapshot.selected,
            contract,
            quantity,
            snapshot.position.unit_basis,
            snapshot.position.raw_average_cost,
            frozenset(
                item.exec_id
                for item in snapshot.executions
                if item.account == snapshot.selected.account
                and item.con_id == snapshot.selected.con_id
            ),
            snapshot.connection_epoch,
            pairs,
            trail,
        )

    @staticmethod
    def verify_position_exit_baseline(
        snapshot: BrokerSnapshot, plan: PositionMarketExitPlan
    ) -> None:
        require_paper_management_snapshot(snapshot)
        require_position_market_session(snapshot)
        if snapshot.connection_epoch <= 0 or snapshot.errors:
            raise ExecutionBlocked("a valid, error-free broker capture is required")
        if not snapshot.executions_complete or not snapshot.completed_orders_complete:
            raise ExecutionBlocked("complete order and execution history is required")
        # The adapter increments connection_epoch for every bounded capture.
        # Fresh, coherent captures must agree on broker facts, not this counter.
        comparisons = (
            ("selected account/option", snapshot.selected, plan.selected),
            ("option contract", snapshot.contract, plan.contract),
            ("position identity", snapshot.position.key, plan.selected),
            ("position quantity", snapshot.position.quantity, plan.quantity),
            ("position basis", snapshot.position.unit_basis, plan.basis),
            (
                "position cost",
                snapshot.position.raw_average_cost,
                plan.raw_average_cost,
            ),
            (
                "fills",
                frozenset(
                    item.exec_id
                    for item in snapshot.executions
                    if item.account == plan.selected.account
                    and item.con_id == plan.selected.con_id
                ),
                plan.execution_ids,
            ),
        )
        changed = [
            label for label, observed, expected in comparisons if observed != expected
        ]
        if changed:
            raise ExecutionBlocked(f"{', '.join(changed)} changed after review")

    def submit_position_market_exit(
        self,
        snapshot: BrokerSnapshot,
        plan: PositionMarketExitPlan,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> SubmissionReceipt:
        self.verify_position_exit_baseline(snapshot, plan)
        if any(order.key == snapshot.selected for order in snapshot.working_orders):
            raise ExecutionBlocked("a closing order still works for this option")
        transport = self._transport
        if not isinstance(transport, PaperPositionMarketTransport):
            raise ExecutionBlocked(
                "the paper transport cannot submit a position market exit"
            )
        entry = self._journal.begin_management(
            snapshot,
            operation="market-exit-position",
            market_quantity=int(plan.quantity),
            material=(
                plan.selected,
                plan.contract,
                plan.quantity,
                plan.basis,
                tuple(sorted(plan.execution_ids)),
                tuple((p.target_perm_id, p.stop_perm_id) for p in plan.pairs),
                plan.trail.order.perm_id if plan.trail else None,
            ),
            expected_order_count=1,
        )
        try:
            result = transport.submit_market(
                snapshot,
                plan,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            order_ids, perm_ids = tuple(result.order_ids), tuple(result.perm_ids)
            if (
                len(order_ids) != 1
                or len(perm_ids) != 1
                or order_ids[0] <= 0
                or perm_ids[0] <= 0
            ):
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge the position market exit"
                )
        except Exception:
            self._journal.mark_unknown(entry.fingerprint)
            raise
        return SubmissionReceipt(
            self._record_submission(
                entry.fingerprint, order_ids=order_ids, perm_ids=perm_ids
            )
        )

    def prepare_entire_position_trailing(
        self,
        snapshot: BrokerSnapshot,
        *,
        target_perm_ids: tuple[int, ...],
        expected_client_id: int,
        request: TrailingRequest,
    ) -> TrailingPlan:
        from .trailing import plan_entire_position

        require_paper_management_snapshot(snapshot)
        candidates = (
            self.prepare_market_exits(
                snapshot,
                target_perm_ids=target_perm_ids,
                expected_client_id=expected_client_id,
            )
            if target_perm_ids
            else ()
        )
        return plan_entire_position(snapshot, candidates, request)

    def submit_entire_position_trailing(
        self,
        snapshot: BrokerSnapshot,
        plan: TrailingPlan,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
        confirmed_cancelled_order_ids: frozenset[int] = frozenset(),
    ) -> SubmissionReceipt:
        """Send once after every reviewed pair has been cancelled and re-observed."""
        from .trailing import plan_entire_position

        require_paper_management_snapshot(snapshot)
        self.verify_trailing_baseline(snapshot, plan)
        if plan.candidates and snapshot.selected.account != plan.candidates[0].account:
            raise ExecutionBlocked("the account changed during conversion")
        reviewed_order_ids = {
            order_id
            for candidate in plan.candidates
            if candidate.client_id == client_id
            for order_id in (candidate.target_order_id, candidate.stop_order_id)
        }
        if not confirmed_cancelled_order_ids <= reviewed_order_ids:
            raise ExecutionBlocked("a confirmed cancellation is outside the review")
        for candidate in plan.candidates:
            ids = {candidate.target_perm_id, candidate.stop_perm_id}
            if any(order.perm_id in ids for order in snapshot.working_orders):
                raise ExecutionBlocked("a selected bracket leg is still working")
        fresh = plan_entire_position(snapshot, (), plan.request)
        if fresh.quantity != plan.quantity:
            raise ExecutionBlocked("the available trailing quantity changed")
        transport = self._transport
        if not isinstance(transport, PaperTrailingTransport):
            raise ExecutionBlocked("the paper transport cannot submit trailing orders")
        entry = self._journal.begin_management(
            snapshot,
            operation="trailing-conversion",
            material=(plan.fingerprint, plan.request, plan.quantity),
            expected_order_count=1,
        )
        self._journal.record_trailing_plan(
            entry.fingerprint,
            quantity=fresh.quantity,
            stop=fresh.initial_stop,
            value=fresh.request.trail_value,
            unit=fresh.request.trail_unit,
            limit_offset=fresh.limit_offset,
            tif=fresh.request.tif,
        )
        try:
            result = transport.submit_trailing(
                snapshot,
                fresh,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
                confirmed_cancelled_order_ids=confirmed_cancelled_order_ids,
            )
            order_ids = tuple(int(value) for value in result.order_ids)
            perm_ids = tuple(int(value) for value in result.perm_ids)
            if len(order_ids) != 1 or len(perm_ids) != 1 or perm_ids[0] <= 0:
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge the trailing order"
                )
        except Exception:
            self._journal.mark_unknown(entry.fingerprint)
            raise
        return SubmissionReceipt(
            self._record_submission(
                entry.fingerprint,
                order_ids=order_ids,
                perm_ids=perm_ids,
            )
        )

    @staticmethod
    def verify_trailing_baseline(snapshot: BrokerSnapshot, plan: TrailingPlan) -> None:
        """Reject changed position, contract, or fill history on a fresh capture."""
        require_paper_management_snapshot(snapshot)
        if snapshot.selected != plan.selected or snapshot.position.key != plan.selected:
            raise ExecutionBlocked("the selected account or option changed")
        if snapshot.position.quantity != Decimal(plan.position_quantity):
            raise ExecutionBlocked("the position quantity changed during conversion")
        if (
            snapshot.position.unit_basis != plan.position_basis
            or snapshot.position.raw_average_cost != plan.position_raw_average_cost
        ):
            raise ExecutionBlocked("the position basis changed during conversion")
        if not snapshot.executions_complete or not snapshot.completed_orders_complete:
            raise ExecutionBlocked("complete order and execution history is required")
        if (
            frozenset(
                execution.exec_id
                for execution in snapshot.executions
                if execution.account == snapshot.selected.account
                and execution.con_id == snapshot.selected.con_id
            )
            != plan.execution_ids
        ):
            raise ExecutionBlocked("an execution changed during conversion")
        selected_ids = {
            id_
            for candidate in plan.candidates
            for id_ in (candidate.target_perm_id, candidate.stop_perm_id)
        }
        retained = tuple(
            sorted(
                (
                    replace(order, observed_at=Decimal("0"))
                    for order in snapshot.working_orders
                    if order.key == snapshot.selected
                    and order.perm_id not in selected_ids
                ),
                key=lambda order: order.perm_id,
            )
        )
        if retained != plan.retained_orders:
            raise ExecutionBlocked("the other working orders changed during conversion")
        if snapshot.contract != plan.contract:
            raise ExecutionBlocked("the option contract changed during conversion")

    def unresolved_management_entries(
        self, *, account: str, con_id: int
    ) -> tuple[JournalEntry, ...]:
        return self._journal.unresolved_management_entries(
            account=account, con_id=con_id
        )

    def confirm_unknown_management(
        self, snapshot: BrokerSnapshot, fingerprint: str, *, confirmed_in_tws: bool
    ) -> JournalEntry:
        return self._journal.confirm_unknown_management(
            snapshot, fingerprint, confirmed_in_tws=confirmed_in_tws
        )

    def prepare_market_exit(
        self,
        snapshot: BrokerSnapshot,
        *,
        target_perm_id: int,
        expected_client_id: int,
    ) -> MarketExitCandidate:
        """Return one exact app-owned OCA target eligible for an MKT change."""
        require_paper_management_snapshot(snapshot)
        owned = self.owned_perm_ids(
            account=snapshot.selected.account,
            con_id=snapshot.selected.con_id,
        )
        targets = [
            order
            for order in snapshot.working_orders
            if order.perm_id == target_perm_id
        ]
        if len(targets) != 1:
            raise ExecutionBlocked("the selected target is missing or ambiguous")
        target = targets[0]
        if target.perm_id not in owned:
            raise ExecutionBlocked(
                "the selected target was not created by this application"
            )
        if (
            target.key != snapshot.selected
            or target.action != "SELL"
            or target.order_type != "LMT"
            or target.order_id <= 0
            or target.client_id != expected_client_id
            or target.remaining <= 0
            or not target.oca_group
            or target.tif != "GTC"
            or target.status not in {"Submitted", "PreSubmitted"}
        ):
            raise ExecutionBlocked(
                "the selected LMT target is no longer safely modifiable"
            )
        peers = [
            order
            for order in snapshot.working_orders
            if order.oca_group == target.oca_group
        ]
        stops = [
            order
            for order in peers
            if order.action == "SELL"
            and order.order_type in {"STP", "STP LMT"}
            and (
                order.order_type != "STP LMT"
                or (
                    order.stop_price is not None
                    and order.limit_price is not None
                    and order.stop_price.is_finite()
                    and order.limit_price.is_finite()
                    and 0 < order.limit_price < order.stop_price
                )
            )
            and order.perm_id in owned
            and order.order_id > 0
            and order.client_id == expected_client_id
            and order.remaining == target.remaining
            and order.status in {"Submitted", "PreSubmitted"}
        ]
        if len(peers) != 2 or len(stops) != 1:
            raise ExecutionBlocked(
                "the app-owned OCA pair is incomplete or has changed"
            )
        if snapshot.position.quantity < target.remaining:
            raise ExecutionBlocked("the position quantity no longer covers this layer")
        stop = stops[0]
        if stop.tif != "GTC":
            raise ExecutionBlocked("the selected OCA pair must use GTC")
        return MarketExitCandidate(
            account=snapshot.selected.account,
            con_id=snapshot.selected.con_id,
            target_order_id=target.order_id,
            target_perm_id=target.perm_id,
            client_id=target.client_id,
            quantity=target.remaining,
            tif=target.tif,
            oca_group=target.oca_group,
            stop_order_id=stop.order_id,
            stop_perm_id=stop.perm_id,
            target_price=target.limit_price,
            stop_order_type=stop.order_type,
            stop_price=stop.stop_price,
            stop_limit_price=stop.limit_price if stop.order_type == "STP LMT" else None,
        )

    def prepare_market_exits(
        self,
        snapshot: BrokerSnapshot,
        *,
        target_perm_ids: tuple[int, ...],
        expected_client_id: int,
    ) -> tuple[MarketExitCandidate, ...]:
        """Prepare every selected pair before any cancellation can occur."""
        selected = tuple(sorted(set(target_perm_ids)))
        if not selected:
            raise ExecutionBlocked("select at least one active layer")
        candidates = tuple(
            self.prepare_market_exit(
                snapshot,
                target_perm_id=perm_id,
                expected_client_id=expected_client_id,
            )
            for perm_id in selected
        )
        if len({candidate.oca_group for candidate in candidates}) != len(candidates):
            raise ExecutionBlocked(
                "selected layers do not resolve to distinct OCA pairs"
            )
        total = sum((candidate.quantity for candidate in candidates), Decimal("0"))
        if snapshot.position.quantity < total:
            raise ExecutionBlocked(
                "the position quantity no longer covers selected layers"
            )
        return candidates

    def stop_limit_rule(
        self, snapshot: BrokerSnapshot, layer: MarketExitCandidate
    ) -> tuple[Decimal, str] | None:
        return self._journal.stop_limit_rule(
            account=snapshot.selected.account,
            con_id=snapshot.selected.con_id,
            target_perm_id=layer.target_perm_id,
            stop_perm_id=layer.stop_perm_id,
        )

    def saved_stop_limit_rule(
        self, *, account: str, con_id: int, target_perm_id: int, stop_perm_id: int
    ) -> tuple[Decimal, str] | None:
        return self._journal.stop_limit_rule(
            account=account,
            con_id=con_id,
            target_perm_id=target_perm_id,
            stop_perm_id=stop_perm_id,
        )

    def prepare_price_updates(
        self,
        snapshot: BrokerSnapshot,
        *,
        updates: tuple[PriceUpdateCandidate, ...],
        expected_client_id: int,
    ) -> tuple[PriceUpdateCandidate, ...]:
        """Re-verify selected app pairs and allow only finite positive prices."""
        if not updates:
            raise ExecutionBlocked("select at least one active layer")
        validated: list[PriceUpdateCandidate] = []
        seen_targets: set[int] = set()
        for update in updates:
            if update.layer.target_perm_id in seen_targets:
                raise ExecutionBlocked("selected layers must be distinct")
            seen_targets.add(update.layer.target_perm_id)
            fresh = self.prepare_market_exit(
                snapshot,
                target_perm_id=update.layer.target_perm_id,
                expected_client_id=expected_client_id,
            )
            if fresh != update.layer:
                raise ExecutionBlocked("the selected OCA layer changed since review")
            orders_by_id = {order.order_id: order for order in snapshot.working_orders}
            target = orders_by_id.get(update.layer.target_order_id)
            stop = orders_by_id.get(update.layer.stop_order_id)
            if target is None or stop is None:
                raise ExecutionBlocked("the selected OCA layer is no longer complete")
            if stop.order_type == "STP LMT":
                rule = self.stop_limit_rule(snapshot, update.layer)
                if rule is None:
                    raise ExecutionBlocked(
                        "this STP LMT layer has no saved offset rule"
                    )
                if update.stop_limit_offset is not None and not update.stop_limit_unit:
                    raise ExecutionBlocked("a new stop-limit offset needs its unit")
                if update.stop_limit_unit and update.stop_limit_offset is None:
                    raise ExecutionBlocked("a new stop-limit unit needs its offset")
                if update.stop_limit_offset is not None and update.stop_price is None:
                    raise ExecutionBlocked("stop-limit rule needs a stop amendment")
                if update.stop_price is not None:
                    offset = (
                        update.stop_limit_offset
                        if update.stop_limit_offset is not None
                        else rule[0]
                    )
                    unit = update.stop_limit_unit or rule[1]
                    try:
                        computed_limit = stop_limit_price(
                            update.stop_price, offset, unit, snapshot.market_rule.bands
                        )
                    except ValueError as error:
                        raise ExecutionBlocked(str(error)) from error
                    if update.stop_limit_price != computed_limit:
                        raise ExecutionBlocked(
                            "stop-limit price does not match its saved rule"
                        )
                    if update.prior_stop_limit_price != stop.limit_price:
                        raise ExecutionBlocked("stop-limit price changed since review")
                elif update.stop_limit_price is not None:
                    raise ExecutionBlocked(
                        "stop-limit price requires a stop trigger update"
                    )
            elif (
                update.stop_limit_price is not None
                or update.stop_limit_offset is not None
            ):
                raise ExecutionBlocked("a plain stop cannot have a stop-limit offset")
            if (
                update.prior_target_price is not None
                and target.limit_price != update.prior_target_price
            ) or (
                update.prior_stop_price is not None
                and stop.stop_price != update.prior_stop_price
            ):
                raise ExecutionBlocked("the selected OCA prices changed since review")
            for price in (update.target_price, update.stop_price):
                if price is not None and (not price.is_finite() or price <= 0):
                    raise ExecutionBlocked("updated prices must be positive and finite")
            if (
                update.stop_price is not None
                and round_up_price(update.stop_price, snapshot.market_rule.bands)
                != update.stop_price
            ):
                raise ExecutionBlocked("updated stop is not on a valid price increment")
            if update.target_price is None and update.stop_price is None:
                raise ExecutionBlocked("each selected layer needs a price change")
            validated.append(update)
        return tuple(validated)

    @staticmethod
    def _price_update_material(
        updates: tuple[PriceUpdateCandidate, ...],
    ) -> tuple[object, ...]:
        material: list[object] = []
        for update in updates:
            material.extend(
                (
                    update.layer.target_order_id,
                    update.layer.target_perm_id,
                    update.prior_target_price,
                    update.target_price,
                    update.layer.stop_order_id,
                    update.layer.stop_perm_id,
                    update.prior_stop_price,
                    update.stop_price,
                )
            )
            if update.layer.stop_order_type == "STP LMT":
                material.extend(
                    (
                        update.prior_stop_limit_price,
                        update.stop_limit_price,
                        update.stop_limit_offset,
                        update.stop_limit_unit,
                    )
                )
        return tuple(material)

    def price_update_attempt_state(
        self, snapshot: BrokerSnapshot, updates: tuple[PriceUpdateCandidate, ...]
    ) -> str | None:
        attempt = self._journal.latest_management_attempt(
            snapshot,
            operation="price-update",
            material=self._price_update_material(updates),
        )
        return attempt.state if attempt is not None else None

    def modify_prices(
        self,
        snapshot: BrokerSnapshot,
        updates: tuple[PriceUpdateCandidate, ...],
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
        allow_unknown_retry: bool = False,
    ) -> SubmissionReceipt:
        """Perform a revalidated, price-only amendment of selected OCA pairs."""
        refreshed = self.prepare_price_updates(
            snapshot,
            updates=updates,
            expected_client_id=client_id,
        )
        if refreshed != updates:
            raise ExecutionBlocked("the selected OCA layers changed since confirmation")
        if allow_unknown_retry and any(
            (update.target_price is not None and update.prior_target_price is None)
            or (update.stop_price is not None and update.prior_stop_price is None)
            for update in updates
        ):
            raise ExecutionBlocked("the prior broker price is required for recovery")
        transport = self._transport
        if not isinstance(transport, PaperPriceUpdateTransport):
            raise ExecutionBlocked(
                "the configured paper transport cannot modify app-owned OCA prices"
            )
        expected_order_count = sum(
            int(update.target_price is not None) + int(update.stop_price is not None)
            for update in updates
        )
        entry = self._journal.begin_management(
            snapshot,
            operation="price-update",
            material=self._price_update_material(updates),
            expected_order_count=expected_order_count,
            allow_unknown_price_retry=allow_unknown_retry,
        )
        try:
            result = transport.modify_prices(
                snapshot,
                updates,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            order_ids = tuple(int(value) for value in result.order_ids)
            perm_ids = tuple(int(value) for value in result.perm_ids)
            if (
                len(order_ids) != expected_order_count
                or len(perm_ids) != expected_order_count
                or not all(perm_ids)
            ):
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge every selected price amendment"
                )
        except Exception:
            self._journal.mark_unknown(entry.fingerprint)
            raise
        return SubmissionReceipt(
            self._record_submission(
                entry.fingerprint,
                order_ids=order_ids,
                perm_ids=perm_ids,
            )
        )

    def cancel_pair(
        self,
        snapshot: BrokerSnapshot,
        candidate: MarketExitCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
        confirmed_cancelled_order_ids: frozenset[int] = frozenset(),
    ) -> SubmissionReceipt:
        """Cancel one re-verified app-owned bracket without replacing it.

        The cancellation is deliberate and non-retryable.  Its successful
        receipt records the two broker order IDs that TWS confirmed cancelled;
        it creates no replacement order and grants no ownership to anything
        that was not already journal-proven.
        """
        refreshed = self.prepare_market_exit(
            snapshot,
            target_perm_id=candidate.target_perm_id,
            expected_client_id=client_id,
        )
        if refreshed != candidate:
            raise ExecutionBlocked("the selected OCA layer changed since confirmation")
        transport = self._transport
        if not isinstance(transport, PaperOcaCancellationTransport):
            raise ExecutionBlocked(
                "the configured paper transport cannot cancel an app-owned OCA bracket"
            )
        entry = self._journal.begin_management(
            snapshot,
            operation="cancel-bracket",
            material=(
                candidate.target_order_id,
                candidate.target_perm_id,
                candidate.stop_order_id,
                candidate.stop_perm_id,
            ),
            expected_order_count=2,
        )
        expected_order_ids = tuple(
            sorted((candidate.target_order_id, candidate.stop_order_id))
        )
        try:
            result = transport.cancel_pair(
                snapshot,
                candidate,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
                confirmed_cancelled_order_ids=confirmed_cancelled_order_ids,
            )
            order_ids = tuple(sorted(int(value) for value in result.order_ids))
            if order_ids != expected_order_ids:
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge cancellation of both selected OCA legs"
                )
        except Exception:
            self._journal.mark_unknown(entry.fingerprint)
            raise
        completed = self._journal.record_management_completion(
            entry.fingerprint,
            order_ids=order_ids,
        )
        self._journal.record_pair_cancellation(candidate)
        return SubmissionReceipt(completed)

    def cancel_pair_then_submit_market(
        self,
        snapshot: BrokerSnapshot,
        candidate: MarketExitCandidate,
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> SubmissionReceipt:
        """Cancel one exact owned pair, then submit one standalone paper MKT."""
        refreshed = self.prepare_market_exit(
            snapshot,
            target_perm_id=candidate.target_perm_id,
            expected_client_id=client_id,
        )
        if refreshed != candidate:
            raise ExecutionBlocked("the selected OCA layer changed since confirmation")
        transport = self._transport
        if not isinstance(transport, PaperMarketExitTransport):
            raise ExecutionBlocked(
                "the configured paper transport cannot execute a staged market exit"
            )
        entry = self._journal.begin_market_exit(snapshot, candidate)
        try:
            result = transport.cancel_pair_then_submit_market(
                snapshot,
                candidate,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            order_ids = tuple(int(value) for value in result.order_ids)
            perm_ids = tuple(int(value) for value in result.perm_ids)
            if len(order_ids) != 1 or len(perm_ids) != 1 or not perm_ids[0]:
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge the standalone market order"
                )
        except Exception:
            self._journal.mark_unknown(entry.fingerprint)
            raise
        return SubmissionReceipt(
            self._record_submission(
                entry.fingerprint,
                order_ids=order_ids,
                perm_ids=perm_ids,
            )
        )

    def cancel_pairs_then_submit_market(
        self,
        snapshot: BrokerSnapshot,
        candidates: tuple[MarketExitCandidate, ...],
        *,
        host: str,
        port: int,
        client_id: int,
        timeout_seconds: float,
    ) -> SubmissionReceipt:
        """Cancel all selected pairs, recheck once, then send one total MKT."""
        refreshed = self.prepare_market_exits(
            snapshot,
            target_perm_ids=tuple(candidate.target_perm_id for candidate in candidates),
            expected_client_id=client_id,
        )
        if refreshed != candidates:
            raise ExecutionBlocked("the selected OCA layers changed since confirmation")
        transport = self._transport
        if not isinstance(transport, PaperBulkMarketExitTransport):
            raise ExecutionBlocked(
                "the configured paper transport cannot execute a staged market exit"
            )
        entry = self._journal.begin_management(
            snapshot,
            operation="market-exit-many",
            market_quantity=int(sum(item.quantity for item in candidates)),
            material=tuple(
                value
                for candidate in candidates
                for value in (
                    candidate.target_order_id,
                    candidate.target_perm_id,
                    candidate.stop_order_id,
                    candidate.stop_perm_id,
                    candidate.quantity,
                )
            ),
            expected_order_count=1,
        )
        try:
            result = transport.cancel_pairs_then_submit_market(
                snapshot,
                candidates,
                host=host,
                port=port,
                client_id=client_id,
                timeout_seconds=timeout_seconds,
            )
            order_ids = tuple(int(value) for value in result.order_ids)
            perm_ids = tuple(int(value) for value in result.perm_ids)
            if len(order_ids) != 1 or len(perm_ids) != 1 or not perm_ids[0]:
                raise ExecutionOutcomeUnknown(
                    "TWS did not acknowledge the standalone market order"
                )
        except Exception:
            self._journal.mark_unknown(entry.fingerprint)
            raise
        return SubmissionReceipt(
            self._record_submission(
                entry.fingerprint,
                order_ids=order_ids,
                perm_ids=perm_ids,
            )
        )


def _complete_acknowledgement(
    expected_count: int, order_ids: tuple[int, ...], perm_ids: tuple[int, ...]
) -> bool:
    return (
        expected_count > 0
        and len(order_ids) == len(set(order_ids)) == expected_count
        and len(perm_ids) == len(set(perm_ids)) == expected_count
        and all(value > 0 for value in (*order_ids, *perm_ids))
    )


def default_paper_journal_path() -> Path:
    """Return the user-local, durable paper submission journal location."""
    if sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return root / "IBKR Options Manager" / "paper-execution-journal.json"


def _execution_identity(exec_id: str) -> str:
    prefix, separator, revision = exec_id.rpartition(".")
    return prefix if separator and revision.isdigit() else exec_id


def _execution_revision(exec_id: str) -> int:
    _prefix, separator, revision = exec_id.rpartition(".")
    return int(revision) if separator and revision.isdigit() else 0


def _usable_execution(
    execution: ObservedExecution,
    snapshot: BrokerSnapshot,
    known_ids: set[int],
) -> bool:
    return (
        bool(execution.exec_id)
        and execution.account == snapshot.selected.account
        and execution.con_id == snapshot.selected.con_id
        and execution.perm_id in known_ids
        and execution.side.upper() in {"SLD", "SELL"}
        and execution.quantity.is_finite()
        and execution.quantity > 0
        and execution.price.is_finite()
        and execution.price > 0
        and (execution.realized_pnl is None or execution.realized_pnl.is_finite())
    )


def _complete_app_oca_orders(
    snapshot: BrokerSnapshot,
    entry: JournalEntry,
) -> tuple[WorkingOrder, ...]:
    prefix = f"{_entry_oca_prefix(entry)}/tranche-"
    groups: dict[str, list[WorkingOrder]] = {}
    for order in snapshot.working_orders:
        group = order.oca_group
        if (
            order.key != snapshot.selected
            or not group
            or not group.startswith(prefix)
            or order.action != "SELL"
            or order.order_type not in {"LMT", "STP", "STP LMT"}
            or order.perm_id <= 0
            or order.order_id <= 0
        ):
            continue
        groups.setdefault(group, []).append(order)

    complete: list[WorkingOrder] = []
    for group in sorted(groups):
        pair = groups[group]
        suffix = group.rsplit("-", 1)[-1]
        if not suffix.isdecimal():
            return ()
        index = int(suffix) - 1
        if index < 0 or index >= len(entry.layers):
            return ()
        layer = entry.layers[index]
        try:
            expected_stop = Decimal(layer.stop_price)
            expected_limit = (
                Decimal(layer.stop_limit_price)
                if layer.stop_order_type == "STP LMT"
                else None
            )
        except InvalidOperation:
            return ()
        if not expected_stop.is_finite() or (
            expected_limit is not None and not expected_limit.is_finite()
        ):
            return ()
        known_ids = {
            "LMT": layer.target_perm_id,
            layer.stop_order_type: layer.stop_perm_id,
        }
        if (
            len(pair) != 2
            or {order.order_type for order in pair} != {"LMT", layer.stop_order_type}
            or len({order.client_id for order in pair}) != 1
            or any(
                not order.remaining.is_finite()
                or not 0 < order.remaining <= layer.quantity
                or order.parent_id != 0
                or order.status not in {"Submitted", "PreSubmitted"}
                or (
                    entry.submission_client_id > 0
                    and order.client_id != entry.submission_client_id
                )
                or known_ids[order.order_type] not in {0, order.perm_id}
                for order in pair
            )
            or pair[0].remaining != pair[1].remaining
            or any(
                order.order_type == "STP LMT"
                and (
                    order.stop_price != expected_stop
                    or order.limit_price != expected_limit
                )
                for order in pair
            )
        ):
            return ()
        complete.extend(sorted(pair, key=lambda order: order.order_type))
    if not _complete_acknowledgement(
        len(complete),
        tuple(order.order_id for order in complete),
        tuple(order.perm_id for order in complete),
    ):
        return ()
    return tuple(complete)
