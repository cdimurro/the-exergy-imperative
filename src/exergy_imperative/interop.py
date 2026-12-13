"""Small adapters for quantity-and-quality and exergy-ledger records."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from .assessment import assess
from .models import AssessmentResult, Estimate, FidelityTier

_LEDGER_CARRIER_MAP: dict[str, str] = {
    "electricity": "electricity",
    "natural_gas": "natural-gas",
    "coal": "coal",
    "crude_oil": "crude-oil",
    "diesel": "diesel",
    "gasoline": "gasoline",
    "fuel_oil": "fuel-oil",
    "biomass": "biomass",
    "hydrogen": "hydrogen",
    "district_heat": "district-heating",
    "hot_water": "hot-water",
    "steam": "steam",
    "chilled_water": "chilled-water",
}

_LEDGER_META_KEYS = (
    "record_id",
    "chain_id",
    "source_id",
    "geo_code",
    "sector_code",
    "end_use",
    "stage",
    "carrier",
    "stream_type",
    "fidelity_tier",
    "exergy_method_id",
    "notation",
    "license",
)


def _finite_float(value: Any, name: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{name} must be finite")
    return parsed


def from_quantity_quality(record: Mapping[str, Any]) -> AssessmentResult:
    """Create an assessment from the companion project's public record shape."""

    quantity = record.get("quantity", record.get("energy"))
    normalized = record.get("normalized")
    if normalized is not None and not isinstance(normalized, bool):
        raise TypeError("normalized interoperability metadata must be boolean")
    if normalized is False and quantity is None:
        raise ValueError("an absolute interoperability record requires a quantity")

    def preserve_normalization(result: AssessmentResult) -> AssessmentResult:
        if normalized is None or result.normalized is normalized:
            return result
        request = dict(result.request)
        request["_normalized_override"] = normalized
        return replace(result, normalized=normalized, request=request)

    unit = str(record.get("unit", "MWh"))
    factor = record.get("exergy_factor", record.get("fx"))
    if factor is not None:
        return preserve_normalization(
            assess(energy=quantity, unit=unit, exergy_factor=float(factor))
        )
    source = record.get("source_c", record.get("Th_C"))
    sink = record.get("sink_c", record.get("T0_C"))
    return_ = record.get("return_c")
    if source is not None and sink is not None:
        return preserve_normalization(
            assess(
                service="district-heating",
                energy=quantity,
                unit=unit,
                source_temperature=float(source),
                return_temperature=float(return_) if return_ is not None else None,
                ambient_temperature=float(sink),
            )
        )
    reference_id = record.get("reference_id")
    carrier = record.get("carrier")
    if reference_id and "electric" in str(reference_id).lower():
        carrier = "electricity"
    return preserve_normalization(assess(energy=quantity, unit=unit, carrier=carrier))


def from_exergy_ledger(record: Mapping[str, Any]) -> AssessmentResult:
    """Create an assessment from an exergy-ledger row (SQLite, Parquet, or MCP).

    Preserves scalar ``fx``, bounded intervals (``fx_low`` / ``fx_high``),
    open-ended upper bins (``fx_high_open``), thermal state temperatures,
    fidelity tier, and ledger provenance metadata without fabricating unknown
    temperatures for F0 blind-energy rows.
    """

    if not isinstance(record, Mapping):
        raise TypeError("exergy-ledger record must be a mapping")

    raw_energy = record.get("energy_mwh")
    if raw_energy is None:
        raw_energy = record.get("energy", record.get("quantity"))
    energy: float | None = None
    if raw_energy is not None:
        energy = _finite_float(raw_energy, "energy_mwh")
        if energy < 0:
            raise ValueError("energy_mwh must be nonnegative")

    unit = str(record.get("unit") or "MWh")
    raw_carrier = record.get("carrier")
    mapped_carrier = (
        _LEDGER_CARRIER_MAP.get(str(raw_carrier).strip().lower())
        if raw_carrier is not None
        else None
    )
    warnings: list[str] = []
    fx_val = record.get("fx")
    fx_low_val = record.get("fx_low")
    fx_high_val = record.get("fx_high")
    fx_high_open = bool(record.get("fx_high_open"))

    if fx_val is not None:
        result = assess(
            energy=energy,
            unit=unit,
            exergy_factor=_finite_float(fx_val, "fx"),
        )
    elif fx_low_val is not None:
        fx_low = _finite_float(fx_low_val, "fx_low")
        if fx_high_val is not None:
            fx_high = _finite_float(fx_high_val, "fx_high")
            if fx_high < fx_low:
                raise ValueError("fx_high must be greater than or equal to fx_low")
            center_fx = 0.5 * (fx_low + fx_high)
            result = assess(
                energy=energy,
                unit=unit,
                exergy_factor=center_fx,
            )
            ex_low = record.get("accessible_exergy_mwh_low")
            ex_high = record.get("accessible_exergy_mwh_high")
            qty = (
                result.useful_energy.value
                if result.useful_energy is not None
                else (result.input_energy.value if result.input_energy else 1.0)
            )
            ex_unit = (
                result.useful_exergy.unit if result.useful_exergy else f"{unit}_ex"
            )
            low_ex = (
                _finite_float(ex_low, "accessible_exergy_mwh_low")
                if ex_low is not None
                else qty * fx_low
            )
            high_ex = (
                _finite_float(ex_high, "accessible_exergy_mwh_high")
                if ex_high is not None
                else qty * fx_high
            )
            result = replace(
                result,
                exergy_factor=Estimate(
                    value=center_fx,
                    unit="dimensionless",
                    low=fx_low,
                    high=fx_high,
                    confidence="bounded_interval",
                ),
                useful_exergy=Estimate(
                    value=qty * center_fx,
                    unit=ex_unit,
                    low=low_ex,
                    high=high_ex,
                    confidence="bounded_interval",
                ),
            )
            warnings.append(
                f"Exergy Ledger record supplies a bounded fx interval [{fx_low:.3f}, {fx_high:.3f}]; "
                "central value is the interval midpoint."
            )
        else:
            result = assess(
                energy=energy,
                unit=unit,
                exergy_factor=fx_low,
            )
            ex_low = record.get("accessible_exergy_mwh_low")
            qty = (
                result.useful_energy.value
                if result.useful_energy is not None
                else (result.input_energy.value if result.input_energy else 1.0)
            )
            ex_unit = (
                result.useful_exergy.unit if result.useful_exergy else f"{unit}_ex"
            )
            low_ex = (
                _finite_float(ex_low, "accessible_exergy_mwh_low")
                if ex_low is not None
                else qty * fx_low
            )
            result = replace(
                result,
                exergy_factor=Estimate(
                    value=fx_low,
                    unit="dimensionless",
                    low=fx_low,
                    high=None,
                    confidence="lower_bound_open" if fx_high_open else "lower_bound",
                ),
                useful_exergy=Estimate(
                    value=low_ex,
                    unit=ex_unit,
                    low=low_ex,
                    high=None,
                    confidence="lower_bound_open" if fx_high_open else "lower_bound",
                ),
            )
            warnings.append(
                f"Exergy Ledger record has an open-ended upper bound (fx >= {fx_low:.3f}); "
                "central value is the conservative lower bound."
            )
    elif record.get("source_c") is not None:
        source_c = _finite_float(record["source_c"], "source_c")
        sink_raw = record.get("sink_c", record.get("ambient_sink_c", 20.0))
        sink_c = _finite_float(sink_raw if sink_raw is not None else 20.0, "sink_c")
        ret_raw = record.get("return_c")
        ret_c = _finite_float(ret_raw, "return_c") if ret_raw is not None else None
        result = assess(
            service="district-heating",
            energy=energy,
            unit=unit,
            source_temperature=source_c,
            return_temperature=ret_c,
            ambient_temperature=sink_c,
        )
    elif mapped_carrier is not None and mapped_carrier in {
        "electricity",
        "natural-gas",
        "coal",
        "crude-oil",
        "diesel",
        "gasoline",
        "fuel-oil",
        "biomass",
        "hydrogen",
    }:
        result = assess(
            energy=energy,
            unit=unit,
            carrier=mapped_carrier,
        )
    else:
        raise ValueError(
            "Exergy Ledger record has no fx, fx_low, source_c, or directly assessable "
            "carrier (for F0 blind-energy thermal streams, supply a temperature state "
            "or exergy factor explicitly rather than fabricating one)."
        )

    ledger_meta = {
        key: record[key] for key in _LEDGER_META_KEYS if record.get(key) is not None
    }
    request = dict(result.request)
    if ledger_meta:
        request["exergy_ledger"] = ledger_meta

    tier = result.tier
    raw_tier = record.get("fidelity_tier")
    if isinstance(raw_tier, str) and raw_tier in {t.value for t in FidelityTier}:
        tier = FidelityTier(raw_tier)

    combined_warnings = tuple(result.warnings) + tuple(warnings)
    return replace(result, tier=tier, request=request, warnings=combined_warnings)


def to_quantity_quality(result: AssessmentResult) -> dict[str, Any]:
    """Export the stream-level portion of an assessment."""

    factor = result.exergy_factor.value if result.exergy_factor else None
    energy_estimate = result.useful_energy or result.input_energy
    energy = energy_estimate.value if energy_estimate is not None else None
    return {
        "quantity": energy,
        "unit": energy_estimate.unit if energy_estimate else None,
        "normalized": result.normalized,
        "exergy_factor": factor,
        "accessible_exergy": result.useful_exergy.value
        if result.useful_exergy
        else None,
        "accessible_exergy_unit": result.useful_exergy.unit
        if result.useful_exergy
        else None,
        "tier": result.tier.value,
        "method_id": result.method_id,
        "assumptions": {
            name: parameter.to_dict() for name, parameter in result.assumptions.items()
        },
    }


# Re-exported here so callers keep importing companion adapters from interop;
# the import stays at the bottom because interop_companion depends on this module.
from .interop_companion import (  # noqa: E402, F401
    from_exergy_ledger_biosphere,
    from_exergy_ledger_material,
)
