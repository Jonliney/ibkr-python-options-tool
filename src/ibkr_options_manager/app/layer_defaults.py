"""Match draft layer defaults to an option's remaining calendar days."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from zoneinfo import ZoneInfo

type PresetRow = tuple[str, str, str, str]


def parse_percentages(raw: str, *, maximum: Decimal) -> tuple[Decimal, ...] | None:
    values: list[Decimal] = []
    for entry in raw.split(","):
        try:
            value = Decimal(entry.strip())
        except InvalidOperation:
            return None
        if not value.is_finite() or not 0 < value <= maximum:
            return None
        values.append(value)
    return tuple(values)


@dataclass(frozen=True, slots=True)
class DtePreset:
    minimum: int
    maximum: int
    targets: str
    stops: str

    def fields(self) -> PresetRow:
        return str(self.minimum), str(self.maximum), self.targets, self.stops


@dataclass(frozen=True, slots=True)
class LayerDefaults:
    targets: str = "20, 40, 60, 100"
    stops: str = "25"
    ranges: tuple[DtePreset, ...] = ()

    def for_dte(self, dte: int | None) -> tuple[str, str]:
        if dte is not None:
            for preset in self.ranges:
                if preset.minimum <= dte <= preset.maximum:
                    return preset.targets, preset.stops
        return self.targets, self.stops


DEFAULT_LAYER_SETTINGS = LayerDefaults()


def _validate_percentages(targets: str, stops: str, label: str) -> None:
    if parse_percentages(targets, maximum=Decimal(1000)) is None:
        raise ValueError(f"{label} needs LMT targets above 0% and up to 1,000%.")
    if parse_percentages(stops, maximum=Decimal(100)) is None:
        raise ValueError(f"{label} needs STP losses above 0% and up to 100%.")


def validate_defaults(
    targets: str, stops: str, rows: tuple[PresetRow, ...]
) -> LayerDefaults:
    _validate_percentages(targets, stops, "All DTE")
    ranges = []
    for index, (start, end, range_targets, range_stops) in enumerate(rows, start=1):
        label = f"DTE range {index}"
        if not start.isdecimal() or not end.isdecimal():
            raise ValueError(f"{label} needs two whole numbers, zero or greater.")
        try:
            minimum, maximum = int(start), int(end)
        except ValueError as error:
            raise ValueError(f"{label} contains an invalid day count.") from error
        if minimum > maximum:
            raise ValueError(f"{label} starts after it ends.")
        _validate_percentages(range_targets, range_stops, label)
        ranges.append(DtePreset(minimum, maximum, range_targets, range_stops))
    ranges.sort(key=lambda preset: preset.minimum)
    for left, right in pairwise(ranges):
        if left.maximum >= right.minimum:
            raise ValueError(
                f"DTE ranges {left.minimum} to {left.maximum} and "
                f"{right.minimum} to {right.maximum} overlap."
            )
    return LayerDefaults(targets, stops, tuple(ranges))


def days_to_expiry(expiry: str, *, today: date | None = None) -> int | None:
    """Calendar days to the verified contract expiry in the US market timezone."""
    if len(expiry) != 8 or not expiry.isascii() or not expiry.isdecimal():
        return None
    try:
        end = date.fromisoformat(expiry)
    except ValueError:
        return None
    current = (
        today
        if today is not None
        else datetime.now(ZoneInfo("America/New_York")).date()
    )
    remaining = (end - current).days
    return remaining if remaining >= 0 else None
