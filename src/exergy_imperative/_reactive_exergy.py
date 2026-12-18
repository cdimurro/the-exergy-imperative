"""Stoichiometric combustion and reactive exergy balance using Szargut chemical exergies."""

from __future__ import annotations

import math
from typing import Any

_K0 = 273.15

# (LHV MJ/kg, Szargut chemical exergy MJ/kg, stoich O2 kg/kg fuel, stoich CO2 kg/kg fuel, stoich H2O kg/kg fuel, nominal adiabatic flame C)
_FUEL_TABLE: dict[str, tuple[float, float, float, float, float, float]] = {
    "methane": (50.0, 51.8, 3.99, 2.74, 2.25, 1950.0),
    "natural_gas": (48.0, 49.9, 3.85, 2.68, 2.15, 1940.0),
    "hydrogen": (120.0, 118.0, 7.94, 0.0, 8.94, 2110.0),
    "methanol": (19.9, 22.4, 1.50, 1.37, 1.12, 1870.0),
    "ethanol": (26.8, 29.5, 2.08, 1.91, 1.17, 1920.0),
    "propane": (46.3, 48.8, 3.63, 2.99, 1.63, 1980.0),
    "diesel": (42.8, 45.4, 3.42, 3.14, 1.28, 2020.0),
    "coal": (27.0, 28.6, 2.30, 2.65, 0.45, 2050.0),
    "biomass_wood": (16.5, 18.8, 1.38, 1.80, 0.58, 1720.0),
    "ammonia": (18.6, 19.8, 1.41, 0.0, 1.59, 1800.0),
}


def analyze_combustion_exergy(
    fuel: str,
    *,
    fuel_mass_flow_kg_s: float = 1.0,
    excess_air_fraction: float = 0.15,
    flue_exit_temp_c: float = 180.0,
    heat_delivery_temp_c: float | None = None,
    ambient_temp_c: float = 20.0,
) -> dict[str, Any]:
    """Close stoichiometric combustion mass, enthalpy, and Second-Law exergy balance.

    Explicitly separates intrinsic chemical-to-thermal combustion irreversibility
    (typically 25-35% of fuel exergy) from heat-transfer and stack exhaust losses.
    """

    key = fuel.strip().lower().replace("-", "_").replace(" ", "_")
    if key not in _FUEL_TABLE:
        raise ValueError(f"Unsupported fuel '{fuel}'. Available: {sorted(_FUEL_TABLE)}")
    m_fuel = float(fuel_mass_flow_kg_s)
    if m_fuel <= 0.0:
        raise ValueError("fuel_mass_flow_kg_s must be > 0")
    ea = max(0.0, float(excess_air_fraction))
    t0_k = float(ambient_temp_c) + _K0
    t_flue_k = float(flue_exit_temp_c) + _K0

    lhv_mj, ech_mj, o2_st, co2_st, h2o_st, t_ad_stoich_c = _FUEL_TABLE[key]
    air_stoich = o2_st / 0.232
    m_air = m_fuel * air_stoich * (1.0 + ea)
    m_flue = m_fuel + m_air
    m_co2 = m_fuel * co2_st
    m_h2o = m_fuel * h2o_st

    q_lhv_kw = m_fuel * lhv_mj * 1000.0
    ex_fuel_kw = m_fuel * ech_mj * 1000.0

    # Excess air dilutes adiabatic flame temperature proportionally to heat-capacity mass
    cp_flue_kj_kg_k = 1.15
    t_ad_k = t0_k + (t_ad_stoich_c + _K0 - t0_k) / (1.0 + 0.85 * ea)
    # Physical exergy of hot combustion products at T_ad (sensible log-mean from T_ad to T0)
    t_lm_ad = (t_ad_k - t0_k) / math.log(max(t_ad_k / t0_k, 1.0001))
    ex_flue_post_comb_kw = min(ex_fuel_kw, q_lhv_kw * (1.0 - t0_k / t_lm_ad))
    x_dest_combustion_kw = max(0.0, ex_fuel_kw - ex_flue_post_comb_kw)

    # Stack exhaust thermal loss
    q_stack_kw = m_flue * cp_flue_kj_kg_k * max(0.0, t_flue_k - t0_k)
    t_lm_stack = (
        (t_flue_k - t0_k) / math.log(max(t_flue_k / t0_k, 1.0001))
        if t_flue_k > t0_k + 1e-6
        else t0_k
    )
    ex_stack_kw = q_stack_kw * max(0.0, 1.0 - t0_k / t_lm_stack)
    q_transferred_kw = max(0.0, q_lhv_kw - q_stack_kw)

    t_prod_c = (
        heat_delivery_temp_c
        if heat_delivery_temp_c is not None
        else min(flue_exit_temp_c + 120.0, 450.0)
    )
    t_prod_k = float(t_prod_c) + _K0
    if t_prod_k >= t_ad_k:
        raise ValueError(
            f"heat_delivery_temp_c ({t_prod_c:.1f} C) must be below adiabatic flame temperature ({t_ad_k - _K0:.1f} C)"
        )
    ex_product_kw = q_transferred_kw * max(0.0, 1.0 - t0_k / t_prod_k)
    x_dest_hx_kw = max(0.0, ex_flue_post_comb_kw - ex_product_kw - ex_stack_kw)
    x_dest_total_kw = x_dest_combustion_kw + x_dest_hx_kw
    return {
        "ok": True,
        "fuel": key,
        "ambient_temp_c": ambient_temp_c,
        "fuel_mass_flow_kg_s": m_fuel,
        "air_mass_flow_kg_s": round(m_air, 4),
        "flue_mass_flow_kg_s": round(m_flue, 4),
        "co2_mass_flow_kg_s": round(m_co2, 4),
        "h2o_mass_flow_kg_s": round(m_h2o, 4),
        "adiabatic_flame_temp_c": round(t_ad_k - _K0, 1),
        "lhv_thermal_input_kw": round(q_lhv_kw, 2),
        "fuel_chemical_exergy_kw": round(ex_fuel_kw, 2),
        "heat_delivered_kw": round(q_transferred_kw, 2),
        "heat_delivery_temp_c": round(t_prod_c, 1),
        "product_thermal_exergy_kw": round(ex_product_kw, 2),
        "stack_thermal_loss_kw": round(q_stack_kw, 2),
        "stack_exergy_loss_kw": round(ex_stack_kw, 2),
        "combustion_exergy_destruction_kw": round(x_dest_combustion_kw, 2),
        "heat_transfer_exergy_destruction_kw": round(x_dest_hx_kw, 2),
        "total_exergy_destruction_kw": round(x_dest_total_kw, 2),
        "entropy_generation_kw_k": round(x_dest_total_kw / t0_k, 5),
        "first_law_efficiency": round(q_transferred_kw / q_lhv_kw, 4),
        "second_law_efficiency": round(ex_product_kw / ex_fuel_kw, 4),
    }
