"""Material circularity screening: recovery floors versus virgin production.

Two exergy terms are combined for each route:

* separation work, the exact ideal binary mixing exergy
  -R*T0*sum(n_i*ln(x_i)) for the valuable constituent in its matrix;
* reduction work, the explicitly supplied Gibbs free energy of the chemical
  reduction per kilogram of product.

Their sum is a thermodynamic floor. Dividing by a Second-Law efficiency gives
an empirical primary-exergy estimate, which is a screening prior rather than a
measured plant intensity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .formulas import UNIVERSAL_GAS_CONSTANT

_KELVIN_OFFSET = 273.15
_MJ_PER_MWH = 3600.0
_KG_PER_TONNE = 1000.0
_GJ_PER_MJ = 0.001
_TIERS: tuple[tuple[str, str], ...] = (
    ("empirical", "F3"),
    ("proxy", "F2"),
    ("screening", "F1"),
)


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


def _fraction(value: Any, name: str) -> float:
    result = _number(value, name)
    if not 0.0 < result <= 100.0:
        raise ValueError(f"{name} must be in wt% between zero (exclusive) and 100")
    return result / 100.0


def _efficiency(value: Any, name: str) -> float:
    result = _number(value, name)
    if not 0.0 < result <= 1.0:
        raise ValueError(f"{name} must be in (0, 1]")
    return result


def _temperature_k(celsius: Any, name: str) -> float:
    value = _number(celsius, name)
    if value + _KELVIN_OFFSET <= 0.0:
        raise ValueError(f"{name} must be above absolute zero")
    return value + _KELVIN_OFFSET


def _molar_mass(value: Any, name: str) -> float:
    result = _number(value, name)
    if result <= 0.0:
        raise ValueError(f"{name} must be greater than zero")
    return result


def separation_work_mwh_ex_per_t(
    grade_wt_pct: float,
    molar_mass_g_per_mol: float,
    *,
    ambient_temp_c: float = 20.0,
) -> float:
    """Ideal binary-mixing separation exergy per tonne of pure recovered species.

    Matches quantity-and-quality minimum_separation_work_mwh_per_t at 100%
    recovery: W_min = -R*T0 * (1e6 / M) * [ln(x) + ((1 - x) / x) * ln(1 - x)]
    in Joules, divided by 3.6e9 J/MWh.
    """

    x = _fraction(grade_wt_pct, "grade_wt_pct")
    molar_mass = _molar_mass(molar_mass_g_per_mol, "molar_mass_g_per_mol")
    t0 = _temperature_k(ambient_temp_c, "ambient_temp_c")
    if x >= 1.0:
        return 0.0
    target_moles = 1.0e6 / molar_mass
    feed_moles = target_moles / x
    joules = (
        -UNIVERSAL_GAS_CONSTANT
        * t0
        * feed_moles
        * (x * math.log(x) + (1.0 - x) * math.log(1.0 - x))
    )
    return joules / (_MJ_PER_MWH * 1e6)


@dataclass(frozen=True)
class MaterialCircularityResult:
    """Virgin versus secondary recovery exergy, entropy, and emissions."""

    material_code: str
    mass_tonnes: float
    ambient_temp_c: float
    virgin_grade_wt_pct: float
    secondary_grade_wt_pct: float
    virgin_min_mwh_ex_per_t: float
    secondary_min_mwh_ex_per_t: float
    virgin_empirical_mwh_ex_per_t: float
    secondary_empirical_mwh_ex_per_t: float
    total_exergy_saved_mwh_ex: float
    entropy_avoided_mj_per_k: float
    emissions_avoided_tco2e: float
    tailings_avoided_tonnes: float
    fidelity_tier: str
    notes: tuple[str, ...] = ()

    @property
    def exergy_saved_mwh_ex_per_t(self) -> float:
        return self.total_exergy_saved_mwh_ex / self.mass_tonnes

    @property
    def entropy_avoided_mj_per_k_per_t(self) -> float:
        return self.entropy_avoided_mj_per_k / self.mass_tonnes

    def as_dict(self) -> dict[str, Any]:
        return {
            "material_code": self.material_code,
            "mass_tonnes": self.mass_tonnes,
            "ambient_temp_c": self.ambient_temp_c,
            "virgin_grade_wt_pct": self.virgin_grade_wt_pct,
            "secondary_grade_wt_pct": self.secondary_grade_wt_pct,
            "virgin_min_mwh_ex_per_t": self.virgin_min_mwh_ex_per_t,
            "secondary_min_mwh_ex_per_t": self.secondary_min_mwh_ex_per_t,
            "virgin_empirical_mwh_ex_per_t": self.virgin_empirical_mwh_ex_per_t,
            "secondary_empirical_mwh_ex_per_t": self.secondary_empirical_mwh_ex_per_t,
            "total_exergy_saved_mwh_ex": self.total_exergy_saved_mwh_ex,
            "exergy_saved_mwh_ex_per_t": self.exergy_saved_mwh_ex_per_t,
            "entropy_avoided_mj_per_k": self.entropy_avoided_mj_per_k,
            "entropy_avoided_mj_per_k_per_t": self.entropy_avoided_mj_per_k_per_t,
            "emissions_avoided_tco2e": self.emissions_avoided_tco2e,
            "tailings_avoided_tonnes": self.tailings_avoided_tonnes,
            "fidelity_tier": self.fidelity_tier,
            "notes": list(self.notes),
        }

    def to_dict(self) -> dict[str, Any]:
        """Alias for as_dict so recipe serialization stays uniform."""

        return self.as_dict()


def screen_material_circularity(
    material_code: str,
    mass_tonnes: float,
    *,
    virgin_grade_wt_pct: float,
    secondary_grade_wt_pct: float,
    molar_mass_g_per_mol: float,
    reduction_gibbs_mj_per_kg: float = 0.0,
    virgin_second_law_eff: float = 0.10,
    secondary_second_law_eff: float = 0.25,
    grid_emission_tco2e_per_mwh: float = 0.35,
    ambient_temp_c: float = 20.0,
) -> MaterialCircularityResult:
    """Compare refining virgin ore with recovering a secondary stream.

    reduction_gibbs_mj_per_kg is the Gibbs free energy of forming one kilogram
    of the product from its most stable oxide or mineral form; it is added to
    both routes because both must perform the same chemical reduction. Second
    Law efficiencies are screening priors (ore refining is typically far below
    a secondary smelter), not measured plant values.
    """

    code = str(material_code).strip()
    if not code:
        raise ValueError("material_code must not be empty")
    mass = _nonnegative(mass_tonnes, "mass_tonnes")
    if mass == 0.0:
        raise ValueError("mass_tonnes must be greater than zero")
    molar_mass = _molar_mass(molar_mass_g_per_mol, "molar_mass_g_per_mol")
    virgin_grade = _fraction(virgin_grade_wt_pct, "virgin_grade_wt_pct")
    secondary_grade = _fraction(secondary_grade_wt_pct, "secondary_grade_wt_pct")
    reduction = _nonnegative(reduction_gibbs_mj_per_kg, "reduction_gibbs_mj_per_kg")
    virgin_eff = _efficiency(virgin_second_law_eff, "virgin_second_law_eff")
    secondary_eff = _efficiency(secondary_second_law_eff, "secondary_second_law_eff")
    grid_factor = _nonnegative(
        grid_emission_tco2e_per_mwh, "grid_emission_tco2e_per_mwh"
    )
    t0 = _temperature_k(ambient_temp_c, "ambient_temp_c")

    def floor(grade_fraction: float) -> float:
        separation = separation_work_mwh_ex_per_t(
            grade_fraction * 100.0,
            molar_mass,
            ambient_temp_c=ambient_temp_c,
        )
        # 1 MJ/kg * 1000 kg/t / 3600 MJ/MWh = (reduction / 3.6) MWh/t
        return separation + reduction * _KG_PER_TONNE / _MJ_PER_MWH

    virgin_min = floor(virgin_grade)
    secondary_min = floor(secondary_grade)
    virgin_empirical = virgin_min / virgin_eff
    secondary_empirical = secondary_min / secondary_eff
    saved_per_t = virgin_empirical - secondary_empirical
    total_saved = saved_per_t * mass
    entropy_avoided = total_saved * _MJ_PER_MWH / t0
    emissions_avoided = total_saved * grid_factor
    tailings_avoided = mass * (1.0 - virgin_grade) / virgin_grade
    notes = [
        "Separation work is the ideal binary-mixing exergy for the stated grade "
        "and molar mass; real matrices are multi-component.",
        "Empirical intensities are floors divided by screening Second-Law "
        "efficiencies, not measured plant data.",
    ]
    if saved_per_t < 0.0:
        notes.append(
            "The secondary stream has a lower grade than the virgin ore, so this "
            "route saves no exergy under the supplied assumptions."
        )
    return MaterialCircularityResult(
        material_code=code,
        mass_tonnes=mass,
        ambient_temp_c=ambient_temp_c,
        virgin_grade_wt_pct=virgin_grade * 100.0,
        secondary_grade_wt_pct=secondary_grade * 100.0,
        virgin_min_mwh_ex_per_t=virgin_min,
        secondary_min_mwh_ex_per_t=secondary_min,
        virgin_empirical_mwh_ex_per_t=virgin_empirical,
        secondary_empirical_mwh_ex_per_t=secondary_empirical,
        total_exergy_saved_mwh_ex=total_saved,
        entropy_avoided_mj_per_k=entropy_avoided,
        emissions_avoided_tco2e=emissions_avoided,
        tailings_avoided_tonnes=tailings_avoided,
        fidelity_tier="F1",
        notes=tuple(notes),
    )
