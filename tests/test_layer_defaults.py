from datetime import date, timedelta

import pytest
from starlette.testclient import TestClient

from ibkr_options_manager.app import account_preferences
from ibkr_options_manager.app.layer_defaults import (
    LayerDefaults,
    days_to_expiry,
    validate_defaults,
)
from ibkr_options_manager.app.web import surface
from support.workbench import _demo_workbench


def test_dte_is_a_calendar_day_and_uses_inclusive_ranges():
    today = date(2026, 11, 27)
    assert days_to_expiry("20261127", today=today) == 0
    assert days_to_expiry("20261130", today=today) == 3
    assert days_to_expiry("20261126", today=today) is None
    assert days_to_expiry("20261131", today=today) is None
    defaults = validate_defaults("20", "25", (("0", "3", "30", "35"),))
    for days in (0, 3):
        assert defaults.for_dte(days) == ("30", "35")
    for days in (4, None):
        assert defaults.for_dte(days) == ("20", "25")


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ((("0", "3", "20", "25"), ("3", "4", "20", "25")), "overlap"),
        ((("3", "1", "20", "25"),), "starts after"),
        ((("0.5", "1", "20", "25"),), "whole numbers"),
        ((("0", "1", "NaN", "25"),), "LMT targets"),
        ((("0", "1", "20", "101"),), "STP losses"),
    ],
)
def test_invalid_dte_settings_are_rejected(rows, message):
    with pytest.raises(ValueError, match=message):
        validate_defaults("20", "25", rows)


def test_layer_defaults_persist_in_local_settings():
    assert account_preferences.load_layer_defaults() == LayerDefaults()
    saved = validate_defaults("50, 80", "30", (("0", "5", "70", "20"),))
    account_preferences.save_layer_defaults(saved)
    assert account_preferences.load_layer_defaults() == saved


def test_settings_apply_dte_only_to_new_draft_layers(monkeypatch):
    workbench = _demo_workbench()
    workbench.load_demo_data()
    snapshot = workbench._view_model.latest_snapshot()
    assert snapshot is not None
    today = date.fromisoformat(snapshot.contract.expiry) - timedelta(days=2)
    monkeypatch.setattr(
        surface, "days_to_expiry", lambda expiry: days_to_expiry(expiry, today=today)
    )
    workbench._add_layer_locked()
    original = workbench._current_layers()[0]
    saved = []
    workbench._save_defaults = saved.append
    client = TestClient(workbench.app)
    assert "All DTE" in client.get(workbench.path).text
    result = client.post(
        workbench.path + "action",
        data={
            "action": "refresh",
            "feedback": "settings",
            "dte_presets": "1",
            "target_presets": "20,40",
            "stop_presets": "25",
            "dte_min": ["0", "3"],
            "dte_max": ["2", "5"],
            "dte_targets": ["30, 60", "40"],
            "dte_stops": ["15, 20", "30"],
        },
    )
    assert 'data-completion-feedback="settings"' in result.text
    assert workbench._current_layers() == (original,)
    assert len(saved) == 1 and len(saved[0].ranges) == 2
    client.post(workbench.path + "action", data={"action": "add-layer"})
    first, second = workbench._current_layers()
    assert first.target_price == original.target_price
    assert first.stop_price == original.stop_price
    assert (second.target_percentage, second.stop_percentage) == ("60", "20")
    workbench._drafts[snapshot.selected.con_id] = ()
    client.post(workbench.path + "action", data={"action": "build-draft"})
    assert [
        (row.target_percentage, row.stop_percentage)
        for row in workbench._current_layers()
    ] == [("30", "15"), ("60", "20")]
    result = client.post(
        workbench.path + "action",
        data={
            "action": "refresh",
            "feedback": "settings",
            "dte_presets": "1",
            "dte_min": ["0", "2"],
            "dte_max": ["2", "5"],
            "dte_targets": ["40", "50"],
            "dte_stops": ["25", "35"],
        },
    )
    assert "DTE ranges 0 to 2 and 2 to 5 overlap." in result.text
    assert 'name="dte_targets"' in result.text and 'value="50"' in result.text
    assert workbench._dte_presets == saved[0].ranges
    client.post(
        workbench.path + "action", data={"action": "refresh", "dte_presets": "1"}
    )
    assert workbench._dte_presets == ()
