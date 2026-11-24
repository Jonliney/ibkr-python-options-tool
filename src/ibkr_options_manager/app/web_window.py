from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

import uvicorn
from PySide6.QtCore import QUrl
from PySide6.QtGui import QCloseEvent
from PySide6.QtWebEngineCore import (
    QWebEngineSettings,
    QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QMainWindow

from ..execution import PaperExecutionService
from .layer_defaults import DEFAULT_LAYER_SETTINGS, LayerDefaults
from .view_model import PlannerViewModel
from .web import StarUIWorkbench


class _LoopbackOnlyRequestInterceptor(QWebEngineUrlRequestInterceptor):
    """Reject every browser request except the process-local StarUI surface."""

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:
        url = info.requestUrl()
        if url.scheme() != "http" or url.host() != "127.0.0.1":
            info.block(True)


class StarUIPlannerWindow(QMainWindow):
    """Embedded, loopback-only StarUI renderer for the paper workbench."""

    def __init__(
        self,
        view_model: PlannerViewModel,
        *,
        initial_account: str = "",
        initial_con_id: int | None = None,
        demo_mode: bool = False,
        demo_scenario: str = "standard",
        paper_execution: PaperExecutionService | None = None,
        observe_positions: bool = False,
        observer_client_id: int = 18,
        save_account: Callable[[str], None] | None = None,
        layer_defaults: LayerDefaults = DEFAULT_LAYER_SETTINGS,
        save_defaults: Callable[[LayerDefaults], None] | None = None,
        collect_price_history: bool = False,
        save_collection: Callable[[bool], None] | None = None,
        demo_journal_dir: TemporaryDirectory[str] | None = None,
        history_path: Path | None = None,
        home_dashboard: bool = False,
    ) -> None:
        super().__init__()
        self._demo_mode = demo_mode
        self._demo_journal_dir = demo_journal_dir
        self._surface = StarUIWorkbench(
            view_model,
            initial_account=initial_account,
            initial_con_id=initial_con_id,
            demo_mode=demo_mode,
            demo_scenario=demo_scenario,
            paper_execution=paper_execution,
            observe_positions=observe_positions,
            observer_client_id=observer_client_id,
            save_account=save_account,
            layer_defaults=layer_defaults,
            save_defaults=save_defaults,
            collect_price_history=collect_price_history,
            save_collection=save_collection,
            history_path=history_path,
            home_dashboard=home_dashboard,
        )
        self._server, self._thread, port = _start_local_server(self._surface.app)
        self._url = QUrl(f"http://127.0.0.1:{port}{self._surface.path}")
        self.setWindowTitle("IBKR Options Manager — Paper OCA manager")
        self.resize(1500, 920)
        self.setMinimumSize(1120, 720)
        self._view = QWebEngineView(self)
        self._view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
        )
        self._interceptor = _LoopbackOnlyRequestInterceptor(self)
        self._view.page().profile().setUrlRequestInterceptor(self._interceptor)
        self.setCentralWidget(self._view)
        self._closed = False

    def load_demo_data(self) -> None:
        self._surface.load_demo_data()
        self._view.setUrl(self._url)

    def refresh_on_launch(self) -> None:
        """Begin the in-page connection flow without delaying initial paint."""
        self._surface.start_launch_refresh()
        # Do not navigate until the surface is marked as connecting. Otherwise
        # the first page can render while the state is still idle, leaving it
        # with no dialog or polling script to observe the background result.
        self._view.setUrl(self._url)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closed = True
        self._surface.close()
        self._server.should_exit = True
        self._thread.join(timeout=2)
        if self._demo_journal_dir is not None:
            self._demo_journal_dir.cleanup()
        super().closeEvent(event)


def _start_local_server(
    app: Callable[..., object],
) -> tuple[uvicorn.Server, Thread, int]:
    """Start StarHTML on loopback only and wait until the port is serving."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=port, log_level="warning", access_log=False
        )
    )
    thread = Thread(target=server.run, name="starui-workbench", daemon=True)
    thread.start()
    deadline = monotonic() + 3
    while not server.started and thread.is_alive() and monotonic() < deadline:
        sleep(0.01)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=1)
        raise RuntimeError("The local StarUI workbench did not start.")
    return server, thread, port


__all__ = ["StarUIPlannerWindow"]
