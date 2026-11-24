"""Local preferences for the desktop connection and layer defaults."""

import json

from PySide6.QtCore import QSettings

from .layer_defaults import LayerDefaults, PresetRow, validate_defaults

_ACCOUNT_KEY = "connection/paper_account"
_LAYER_DEFAULTS_KEY = "planning/layer_defaults"
_HISTORY_COLLECTION_KEY = "journal/collect_price_history"


def _preferences() -> QSettings:
    return QSettings("Local", "IBKR Options Manager")


def load_saved_account() -> str:
    value = _preferences().value(_ACCOUNT_KEY, "")
    account = value.strip() if isinstance(value, str) else ""
    return account.upper() if account.upper().startswith("DU") else ""


def save_paper_account(account: str) -> None:
    account = account.strip().upper()
    if not account.startswith("DU"):
        raise ValueError("A paper account ID starting with DU is required")
    settings = _preferences()
    settings.setValue(_ACCOUNT_KEY, account)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError("Could not save the paper account ID")


def load_layer_defaults() -> LayerDefaults:
    raw = _preferences().value(_LAYER_DEFAULTS_KEY, "")
    if not isinstance(raw, str) or not raw:
        return LayerDefaults()
    try:
        targets, stops, ranges = json.loads(raw)
        if not all(isinstance(value, str) for value in (targets, stops)):
            return LayerDefaults()
        if not isinstance(ranges, list):
            return LayerDefaults()
        rows: list[PresetRow] = []
        for row in ranges:
            if (
                not isinstance(row, list)
                or len(row) != 4
                or not all(isinstance(value, str) for value in row)
            ):
                return LayerDefaults()
            rows.append((row[0], row[1], row[2], row[3]))
        return validate_defaults(targets, stops, tuple(rows))
    except (TypeError, ValueError):
        return LayerDefaults()


def save_layer_defaults(defaults: LayerDefaults) -> None:
    settings = _preferences()
    settings.setValue(
        _LAYER_DEFAULTS_KEY,
        json.dumps(
            [
                defaults.targets,
                defaults.stops,
                [preset.fields() for preset in defaults.ranges],
            ]
        ),
    )
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError("Could not save layer defaults")


def load_history_collection() -> bool:
    return _preferences().value(_HISTORY_COLLECTION_KEY, False, type=bool) is True


def save_history_collection(enabled: bool) -> None:
    settings = _preferences()
    settings.setValue(_HISTORY_COLLECTION_KEY, enabled)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError("Could not save the price history setting")
