"""Run the read-only history collector without blocking the desktop."""

from pathlib import Path
from threading import Condition, Event, Thread
from time import time

from ..broker.history import IbkrHistorySource
from ..broker.read_only import PortfolioRequest
from ..redaction import redact_accounts
from ..trade_history import HistorySource, TradeHistoryCollector, TradeHistoryStore


class PriceHistoryCollection:
    def __init__(self, path: Path, source: HistorySource | None = None) -> None:
        self._path = path
        self._source = source if source is not None else IbkrHistorySource()
        self._condition = Condition()
        self._request: PortfolioRequest | None = None
        self._stop = Event()
        self._thread: Thread | None = None
        self._closed = False
        self._status = ""
        self._preferred_con_id: int | None = None

    @property
    def status(self) -> str:
        with self._condition:
            return self._status

    def configure(self, request: PortfolioRequest | None) -> None:
        with self._condition:
            if self._closed or request == self._request:
                return
            self._stop.set()
            self._stop = Event()
            self._request = request
            self._status = "Collecting price history…" if request is not None else ""
            if request is not None and self._thread is None:
                self._thread = Thread(
                    target=self._run, name="ibkr-price-history", daemon=True
                )
                self._thread.start()
            self._condition.notify_all()

    def prioritize(self, con_id: int | None) -> None:
        with self._condition:
            self._preferred_con_id = con_id

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._stop.set()
            self._condition.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=0.1)

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._closed or self._request is not None
                )
                if self._closed:
                    return
                request, stop = self._request, self._stop
                preferred_con_id = self._preferred_con_id
                assert request is not None
            now = int(time())
            status = self._collect(request, stop, now, preferred_con_id)
            with self._condition:
                if not stop.is_set():
                    self._status = status
                    next_pass = (now // 60 + 1) * 60 + 5
                    self._condition.wait_for(
                        stop.is_set, timeout=max(5, next_pass - time())
                    )

    def _collect(
        self,
        request: PortfolioRequest,
        stop: Event,
        now: int,
        preferred_con_id: int | None,
    ) -> str:
        try:
            store = TradeHistoryStore(self._path)
            try:
                counts = TradeHistoryCollector(store, self._source).collect(
                    request,
                    now,
                    record_positions=False,
                    stop_requested=stop.is_set,
                    preferred_con_id=preferred_con_id,
                )
            finally:
                store.close()
        except (
            Exception
        ) as error:  # Keep background reads independent of the workbench.
            details = redact_accounts(str(error), (request.expected_account,))
            return f"Price history collection will retry. {details}"
        if counts["errors"]:
            return (
                f"Saved {counts['bars']} minute bars. Some history requests failed "
                "and will be retried."
            )
        return f"Saved {counts['bars']} minute bars in the last pass."
