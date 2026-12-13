"""Biosphere impact and restoration engineering in physical units.

This module reports physical consequences only: thermal plume rise against a
receiving-water limit, entropy exported to the environment, the exergy needed
to restore emitted CO2, and the solar exergy a disturbed biome can no longer
capture. It deliberately contains no valuation policy, no dollar offsets, and
no weighting between these quantities; those belong to a decision layer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .formulas import thermal_exergy_factor_c

_KELVIN_OFFSET = 273.15
_MJ_PER_MWH = 3600.0
_WATER_DENSITY_KG_PER_M3 = 1000.0
_WATER_HEAT_CAPACITY_KJ_PER_KG_K = 4.186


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


def _kelvin(celsius: Any, name: str) -> float:
    value = _number(celsius, name)
    if value + _KELVIN_OFFSET <= 0.0:
        raise ValueError(f"{name} must be above absolute zero")
    return value + _KELVIN_OFFSET


@dataclass(frozen=True)
class BiosphereImpactResult:
    """Physical burden of an industrial discharge on the local biosphere."""

    ambient_temp_c: float
    receiving_water_temp_c: float
    receiving_water_limit_c: float
    water_flow_m3_per_s: float | None
    thermal_reject_mwh: float
    reject_temp_c: float | None
    plume_delta_t_c: float | None
    receiving_water_temp_after_c: float | None
    thermal_limit_exceeded: bool | None
    thermal_limit_headroom_c: float | None
    thermal_assessment_status: str
    exergy_exported_mwh: float
    entropy_exported_mj_per_k: float
    co2_emitted_tonnes: float
    co2_restoration_mwh_ex: float
    land_disturbed_km2: float
    biome_solar_npp_mwh_ex_per_km2_yr: float | None
    displaced_solar_exergy_mwh_ex_per_yr: float | None
    fidelity_tier: str
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            name: (list(value) if isinstance(value, tuple) else value)
            for name, value in self.__dict__.items()
        }

    def to_dict(self) -> dict[str, Any]:
        """Alias for as_dict so recipe serialization stays uniform."""

        return self.as_dict()


def assess_biosphere_impact(
    *,
    thermal_reject_mwh: float = 0.0,
    reject_temp_c: float | None = None,
    receiving_water_temp_c: float = 15.0,
    receiving_water_limit_c: float = 25.0,
    water_flow_m3_per_s: float | None = None,
    co2_emitted_tonnes: float = 0.0,
    restoration_dac_mwh_ex_per_tco2: float = 1.5,
    land_disturbed_km2: float = 0.0,
    biome_solar_npp_mwh_ex_per_km2_yr: float | None = None,
    ambient_temp_c: float = 20.0,
) -> BiosphereImpactResult:
    """Assess a discharge physically, leaving unmeasured states unassessed.

    The thermal plume rise assumes one well-mixed stream and one hour of
    rejection, dT = Q_MWh / (flow_m3_per_s * 4.186), because
    1 MWh = 3.6e6 kJ and 1 m3/s of water carries 3.6e6 kg/h with
    cp = 4.186 kJ/kg/K. When the flow (or the reject temperature) is unknown,
    the plume is reported as not assessed rather than guessed.
    """

    reject = _nonnegative(thermal_reject_mwh, "thermal_reject_mwh")
    co2 = _nonnegative(co2_emitted_tonnes, "co2_emitted_tonnes")
    restoration_intensity = _nonnegative(
        restoration_dac_mwh_ex_per_tco2, "restoration_dac_mwh_ex_per_tco2"
    )
    land = _nonnegative(land_disturbed_km2, "land_disturbed_km2")
    t0_k = _kelvin(ambient_temp_c, "ambient_temp_c")
    water_c = _number(receiving_water_temp_c, "receiving_water_temp_c")
    limit_c = _number(receiving_water_limit_c, "receiving_water_limit_c")
    flow = (
        _nonnegative(water_flow_m3_per_s, "water_flow_m3_per_s")
        if water_flow_m3_per_s is not None
        else None
    )
    if flow is not None and flow == 0.0:
        raise ValueError("water_flow_m3_per_s must be greater than zero")
    notes: list[str] = []

    plume: float | None = None
    after: float | None = None
    exceeded: bool | None = None
    headroom: float | None = None
    if reject == 0.0:
        status = "no_thermal_reject"
        plume, after = 0.0, water_c
        exceeded = water_c > limit_c
        headroom = limit_c - water_c
    elif flow is None:
        status = "not_assessed_missing_water_flow"
        notes.append(
            "Water flow was not supplied, so the receiving-water plume rise is "
            "unassessed (F0) rather than assumed."
        )
    else:
        status = "assessed"
        plume = reject / (flow * _WATER_HEAT_CAPACITY_KJ_PER_KG_K)
        after = water_c + plume
        exceeded = after > limit_c
        headroom = limit_c - after
        if exceeded:
            notes.append(
                f"Receiving-water temperature {after:.2f} C exceeds the "
                f"{limit_c:.2f} C thermal limit by {-headroom:.2f} K."
            )

    if reject > 0.0:
        if reject_temp_c is not None:
            discharge_c = _number(reject_temp_c, "reject_temp_c")
        elif after is not None:
            discharge_c = after
            notes.append(
                "Reject temperature was not supplied; entropy uses the mixed "
                "receiving-water temperature."
            )
        else:
            discharge_c = ambient_temp_c
        # A stream at or below the reference carries no heat exergy; only the
        # part above ambient can be converted to work in this environment.
        exported_mwh = (
            reject * thermal_exergy_factor_c(discharge_c, ambient_temp_c)
            if discharge_c > ambient_temp_c
            else 0.0
        )
        if discharge_c <= ambient_temp_c:
            notes.append(
                f"Discharge temperature {discharge_c:.2f} C is at or below the "
                f"{ambient_temp_c:.2f} C reference, so heat exergy exported is zero."
            )
    else:
        exported_mwh = 0.0
    entropy = exported_mwh * _MJ_PER_MWH / t0_k
    restoration = co2 * restoration_intensity

    displaced: float | None = None
    if biome_solar_npp_mwh_ex_per_km2_yr is not None:
        npp = _nonnegative(
            biome_solar_npp_mwh_ex_per_km2_yr, "biome_solar_npp_mwh_ex_per_km2_yr"
        )
        displaced = land * npp
    elif land > 0.0:
        notes.append(
            "Biome solar exergy capture was not supplied, so displaced living-system "
            "exergy remains unassessed (F0)."
        )

    tier = "F1" if status == "assessed" else "F0"
    if displaced is None and land > 0.0:
        tier = "F0"
    return BiosphereImpactResult(
        ambient_temp_c=ambient_temp_c,
        receiving_water_temp_c=water_c,
        receiving_water_limit_c=limit_c,
        water_flow_m3_per_s=flow,
        thermal_reject_mwh=reject,
        reject_temp_c=reject_temp_c,
        plume_delta_t_c=plume,
        receiving_water_temp_after_c=after,
        thermal_limit_exceeded=exceeded,
        thermal_limit_headroom_c=headroom,
        thermal_assessment_status=status,
        exergy_exported_mwh=exported_mwh,
        entropy_exported_mj_per_k=entropy,
        co2_emitted_tonnes=co2,
        co2_restoration_mwh_ex=restoration,
        land_disturbed_km2=land,
        biome_solar_npp_mwh_ex_per_km2_yr=biome_solar_npp_mwh_ex_per_km2_yr,
        displaced_solar_exergy_mwh_ex_per_yr=displaced,
        fidelity_tier=tier,
        notes=tuple(notes),
    )


@dataclass(frozen=True)
class RestorationScreeningResult:
    """Second-Law efficiency and cost of one restoration intervention."""

    intervention_type: str
    target_quantity: float
    unit_label: str
    theoretical_min_mwh_ex: float
    empirical_mwh_ex: float
    second_law_efficiency: float
    exergy_destroyed_mwh_ex: float
    exergy_destroyed_mwh_ex_per_unit: float
    entropy_generated_mj_per_k: float
    capex_usd: float
    opex_usd_per_yr: float
    capex_usd_per_unit: float | None
    annual_opex_usd_per_unit: float | None
    ambient_temp_c: float
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            name: (list(value) if isinstance(value, tuple) else value)
            for name, value in self.__dict__.items()
        }

    def to_dict(self) -> dict[str, Any]:
        """Alias for as_dict so recipe serialization stays uniform."""

        return self.as_dict()


def screen_restoration_option(
    intervention_type: str,
    target_quantity: float,
    *,
    theoretical_min_mwh_ex_per_unit: float,
    empirical_mwh_ex_per_unit: float,
    unit_label: str,
    capex_usd: float = 0.0,
    opex_usd_per_yr: float = 0.0,
    ambient_temp_c: float = 20.0,
) -> RestorationScreeningResult:
    """Compare a restoration floor with its empirical exergy demand.

    Empirical demand below the reversible floor is rejected: no real process
    restores a concentrated state with less exergy than the minimum
    separation or conversion work requires.
    """

    kind = str(intervention_type).strip()
    if not kind:
        raise ValueError("intervention_type must not be empty")
    label = str(unit_label).strip()
    if not label:
        raise ValueError("unit_label must not be empty")
    quantity = _nonnegative(target_quantity, "target_quantity")
    if quantity == 0.0:
        raise ValueError("target_quantity must be greater than zero")
    floor = _nonnegative(
        theoretical_min_mwh_ex_per_unit, "theoretical_min_mwh_ex_per_unit"
    )
    empirical = _nonnegative(empirical_mwh_ex_per_unit, "empirical_mwh_ex_per_unit")
    if empirical <= 0.0:
        raise ValueError("empirical_mwh_ex_per_unit must be greater than zero")
    tolerance = 1e-9 * max(1.0, empirical)
    if empirical + tolerance < floor:
        raise ValueError(
            "empirical_mwh_ex_per_unit violates the Second Law: it is below the "
            f"reversible floor of {floor:.6f} MWh_ex per {label}"
        )
    capex = _nonnegative(capex_usd, "capex_usd")
    opex = _nonnegative(opex_usd_per_yr, "opex_usd_per_yr")
    t0_k = _kelvin(ambient_temp_c, "ambient_temp_c")
    theoretical = floor * quantity
    empirical_total = empirical * quantity
    destroyed = max(0.0, empirical_total - theoretical)
    notes: list[str] = []
    if floor == 0.0:
        notes.append(
            "A zero theoretical floor means no reversible minimum was supplied; "
            "the efficiency ratio is then not a Second-Law efficiency."
        )
    return RestorationScreeningResult(
        intervention_type=kind,
        target_quantity=quantity,
        unit_label=label,
        theoretical_min_mwh_ex=theoretical,
        empirical_mwh_ex=empirical_total,
        second_law_efficiency=(theoretical / empirical_total if floor > 0.0 else 0.0),
        exergy_destroyed_mwh_ex=destroyed,
        exergy_destroyed_mwh_ex_per_unit=destroyed / quantity,
        entropy_generated_mj_per_k=destroyed * _MJ_PER_MWH / t0_k,
        capex_usd=capex,
        opex_usd_per_yr=opex,
        capex_usd_per_unit=capex / quantity if capex else None,
        annual_opex_usd_per_unit=opex / quantity if opex else None,
        ambient_temp_c=ambient_temp_c,
        notes=tuple(notes),
    )
