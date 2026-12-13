"""Shared data types and numeric guards for Exergy Matching.

Kept in its own module so the optimizer, its screening defaults, and future
callers can share one definition without an import cycle.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

_KELVIN_OFFSET = 273.15


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _nonnegative(value: Any, name: str) -> float:
    result = _number(value, name)
    if result < 0.0:
        raise ValueError(f"{name} must be nonnegative")
    return result


def _positive(value: Any, name: str) -> float:
    result = _number(value, name)
    if result <= 0.0:
        raise ValueError(f"{name} must be greater than zero")
    return result


def _kelvin(celsius: Any, name: str) -> float:
    value = _number(celsius, name)
    if value + _KELVIN_OFFSET <= 0.0:
        raise ValueError(f"{name} must be above absolute zero")
    return value + _KELVIN_OFFSET


@dataclass(frozen=True)
class SupplyCandidate:
    """One way to meet a demand, with its own source quality and conversion."""

    name: str
    carrier: str
    source_fx: float
    first_law_efficiency: float = 1.0
    cop: float | None = None
    emission_factor_tco2e_per_mwh: float = 0.0
    unit_cost_usd_per_mwh: float | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "carrier": self.carrier,
            "source_fx": self.source_fx,
            "first_law_efficiency": self.first_law_efficiency,
            "cop": self.cop,
            "emission_factor_tco2e_per_mwh": self.emission_factor_tco2e_per_mwh,
            "unit_cost_usd_per_mwh": self.unit_cost_usd_per_mwh,
            "notes": self.notes,
        }
