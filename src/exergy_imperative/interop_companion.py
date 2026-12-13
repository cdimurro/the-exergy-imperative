"""Companion Exergy Ledger adapters for materials and the biosphere.

Kept separate from interop.py so each module stays focused: this one maps
ledger companion rows (material streams, biosphere stocks, restoration
benchmarks) onto the engineering screens while preserving provenance and F0
missing-state honesty.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from .biosphere import (
    BiosphereImpactResult,
    RestorationScreeningResult,
    assess_biosphere_impact,
    screen_restoration_option,
)
from .circularity import MaterialCircularityResult, screen_material_circularity
from .interop import _finite_float

_LEDGER_PROVENANCE_KEYS = (
    "stream_id",
    "stock_id",
    "restoration_id",
    "match_id",
    "source_id",
    "source_citation",
    "license",
    "redistributable",
    "data_quality_flag",
    "fidelity_tier",
    "geo_code",
    "year",
    "ambient_sink_c",
)


def _require_mapping(record: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping):
        raise TypeError(f"{name} record must be a mapping")
    return record


def _optional(record: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value is not None:
            return value
    return None


def _provenance(record: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: record[key]
        for key in _LEDGER_PROVENANCE_KEYS
        if record.get(key) is not None
    }


def _with_provenance(
    notes: tuple[str, ...], record: Mapping[str, Any]
) -> tuple[str, ...]:
    provenance = _provenance(record)
    if not provenance:
        return notes
    geo = provenance.get("geo_code")
    source = provenance.get("source_id")
    label = ", ".join(
        item
        for item in (
            f"geo_code={geo}" if geo else "",
            f"source_id={source}" if source else "",
            f"year={provenance['year']}" if "year" in provenance else "",
        )
        if item
    )
    return notes + (f"Exergy Ledger provenance: {label}.",)


def from_exergy_ledger_material(record: Mapping[str, Any]) -> MaterialCircularityResult:
    """Screen one Exergy Ledger material_streams row for circularity.

    Uses the ledger's own thermodynamic columns when present
    (min_separation_mwh_ex_per_t, min_reduction_mwh_ex_per_t,
    empirical_recovery_mwh_ex_per_t) and otherwise derives the separation
    floor from grade_wt_pct and molar_mass_g_per_mol. A row whose
    empirical_recovery_mwh_ex_per_t is missing reports an empirical intensity
    from the screening efficiencies, flagged as a prior rather than a
    measurement.
    """

    row = _require_mapping(record, "material")
    material_code = _optional(row, "material_code", "material_name")
    if material_code is None:
        raise ValueError("material record requires material_code")
    mass = _optional(row, "mass_tonnes", "mass_kt_per_yr", "mass_t_per_yr")
    if mass is None:
        raise ValueError(
            "material record requires a mass (mass_tonnes or mass_kt_per_yr)"
        )
    mass_tonnes = _finite_float(mass, "mass_tonnes")
    if "mass_kt_per_yr" in row and row["mass_kt_per_yr"] is not None:
        mass_tonnes = _finite_float(row["mass_kt_per_yr"], "mass_kt_per_yr") * 1000.0
    grade = _optional(row, "grade_wt_pct", "secondary_grade_wt_pct")
    if grade is None:
        raise ValueError("material record requires grade_wt_pct")
    molar_mass = _optional(row, "molar_mass_g_per_mol")
    if molar_mass is None:
        raise ValueError("material record requires molar_mass_g_per_mol")
    reduction_mwh_per_t = _optional(row, "min_reduction_mwh_ex_per_t")
    reduction_mj_per_kg = (
        _finite_float(reduction_mwh_per_t, "min_reduction_mwh_ex_per_t") * 3.6
        if reduction_mwh_per_t is not None
        else 0.0
    )
    ambient = _optional(row, "ambient_sink_c")
    ledger_grade = _finite_float(grade, "grade_wt_pct")
    notes: list[str] = []
    result = screen_material_circularity(
        str(material_code),
        mass_tonnes,
        virgin_grade_wt_pct=ledger_grade,
        secondary_grade_wt_pct=ledger_grade,
        molar_mass_g_per_mol=_finite_float(molar_mass, "molar_mass_g_per_mol"),
        reduction_gibbs_mj_per_kg=reduction_mj_per_kg,
        ambient_temp_c=_finite_float(ambient, "ambient_sink_c")
        if ambient is not None
        else 20.0,
    )
    empirical = _optional(row, "empirical_recovery_mwh_ex_per_t")
    if empirical is None:
        notes.append(
            "Ledger row supplies no empirical_recovery_mwh_ex_per_t; empirical "
            "intensities are screening priors."
        )
    else:
        empirical_value = _finite_float(empirical, "empirical_recovery_mwh_ex_per_t")
        floor = result.secondary_min_mwh_ex_per_t
        if empirical_value < floor * (1 - 1e-9):
            raise ValueError(
                "empirical_recovery_mwh_ex_per_t is below the thermodynamic floor "
                f"of {floor:.6f} MWh_ex/t"
            )
    return replace(
        result,
        notes=_with_provenance(result.notes + tuple(notes), row),
    )


def from_exergy_ledger_biosphere(
    record: Mapping[str, Any],
) -> BiosphereImpactResult | RestorationScreeningResult:
    """Convert an Exergy Ledger biosphere_stocks or restoration_benchmarks row.

    Rows carrying theoretical_min_mwh_ex_per_unit become
    RestorationScreeningResult; stock rows become BiosphereImpactResult.
    Unknown ecological values stay unassessed (F0) instead of being invented.
    """

    row = _require_mapping(record, "biosphere")
    ambient = _optional(row, "ambient_sink_c")
    ambient_c = (
        _finite_float(ambient, "ambient_sink_c") if ambient is not None else 20.0
    )
    if _optional(row, "theoretical_min_mwh_ex_per_unit") is not None:
        empirical = _optional(row, "empirical_mwh_ex_per_unit")
        if empirical is None:
            raise ValueError(
                "restoration record requires empirical_mwh_ex_per_unit; the "
                "theoretical floor alone cannot describe a real intervention"
            )
        unit = _optional(row, "unit_label") or "unit"
        quantity = _optional(row, "target_quantity", "annual_target_quantity")
        result = screen_restoration_option(
            str(_optional(row, "intervention_type") or "unspecified-intervention"),
            _finite_float(quantity, "target_quantity") if quantity is not None else 1.0,
            theoretical_min_mwh_ex_per_unit=_finite_float(
                row["theoretical_min_mwh_ex_per_unit"],
                "theoretical_min_mwh_ex_per_unit",
            ),
            empirical_mwh_ex_per_unit=_finite_float(
                empirical, "empirical_mwh_ex_per_unit"
            ),
            unit_label=str(unit),
            capex_usd=_finite_float(_optional(row, "capex_usd") or 0.0, "capex_usd"),
            opex_usd_per_yr=_finite_float(
                _optional(row, "opex_usd_per_yr") or 0.0, "opex_usd_per_yr"
            ),
            ambient_temp_c=ambient_c,
        )
        return replace(result, notes=_with_provenance(result.notes, row))

    solar_npp = _optional(
        row,
        "net_primary_productivity_mwh_ex_per_km2_yr",
        "biome_solar_npp_mwh_ex_per_km2_yr",
    )
    area = _optional(row, "land_disturbed_km2", "area_km2")
    result = assess_biosphere_impact(
        thermal_reject_mwh=_finite_float(
            _optional(row, "thermal_reject_mwh") or 0.0, "thermal_reject_mwh"
        ),
        reject_temp_c=(
            _finite_float(row["reject_temp_c"], "reject_temp_c")
            if row.get("reject_temp_c") is not None
            else None
        ),
        receiving_water_temp_c=_finite_float(
            _optional(row, "receiving_water_temp_c") or 15.0,
            "receiving_water_temp_c",
        ),
        receiving_water_limit_c=_finite_float(
            _optional(row, "watershed_thermal_limit_c", "receiving_water_limit_c")
            or 25.0,
            "receiving_water_limit_c",
        ),
        water_flow_m3_per_s=(
            _finite_float(row["water_flow_m3_per_s"], "water_flow_m3_per_s")
            if row.get("water_flow_m3_per_s") is not None
            else None
        ),
        co2_emitted_tonnes=_finite_float(
            _optional(row, "co2_emitted_tonnes") or 0.0, "co2_emitted_tonnes"
        ),
        land_disturbed_km2=_finite_float(area, "land_disturbed_km2")
        if area is not None
        else 0.0,
        biome_solar_npp_mwh_ex_per_km2_yr=(
            _finite_float(solar_npp, "biome_solar_npp_mwh_ex_per_km2_yr")
            if solar_npp is not None
            else None
        ),
        ambient_temp_c=ambient_c,
    )
    return replace(result, notes=_with_provenance(result.notes, row))
