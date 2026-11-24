from threading import Event
from types import SimpleNamespace

from starlette.testclient import TestClient

from ibkr_options_manager.app import account_preferences
from ibkr_options_manager.app.history_collection import PriceHistoryCollection
from ibkr_options_manager.trade_history import Discovery, TradeHistoryStore
from support.workbench import _demo_workbench
from test_trade_history import REQUEST


def test_history_collection_setting_persists():
    assert not account_preferences.load_history_collection()
    account_preferences.save_history_collection(True)
    assert account_preferences.load_history_collection()
    account_preferences.save_history_collection(False)
    assert not account_preferences.load_history_collection()


def test_history_collection_settings_start_and_stop_a_separate_client(monkeypatch):
    workbench = _demo_workbench()
    workbench.load_demo_data()
    workbench._demo_mode = False
    configured, saved = [], []
    monkeypatch.setattr(
        workbench,
        "_history_collection",
        SimpleNamespace(configure=configured.append, status="", close=lambda: None),
    )
    workbench._save_collection = saved.append
    client = TestClient(workbench.app)
    response = client.get(workbench.path)
    assert "Collect price history" in response.text
    client.post(
        workbench.path + "action",
        data={
            "action": "refresh",
            "client_id": "19",
            "price_history_settings": "1",
            "collect_price_history": "yes",
        },
    )
    assert saved == [True]
    assert configured[-1].client_id == 20
    assert configured[-1].expected_account == workbench._settings.account
    client.post(workbench.path + "action", data={"action": "refresh"})
    assert saved == [True] and configured[-1].client_id == 20
    client.post(
        workbench.path + "action",
        data={"action": "refresh", "price_history_settings": "1"},
    )
    assert saved == [True, False] and configured[-1] is None


def test_disabling_worker_discards_a_discovery_already_in_flight(tmp_path):
    started, release = Event(), Event()

    def discover(_request):
        started.set()
        assert release.wait(3)
        return Discovery((), (), errors=("stopped while discovering",))

    path = tmp_path / "history.sqlite3"
    worker = PriceHistoryCollection(path, SimpleNamespace(discover=discover))
    try:
        worker.configure(REQUEST)
        assert started.wait(3)
        worker.configure(None)
    finally:
        release.set()
        worker.close()
    assert not worker.status
    store = TradeHistoryStore(path)
    try:
        assert store.db.execute("SELECT COUNT(*) FROM discovery_errors").fetchone() == (
            0,
        )
    finally:
        store.close()
