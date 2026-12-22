"""Second-Law system design models for AI data centers, HVAC, H2/CCS, HTHP, and Carnot batteries."""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping

from .system_design_models import _K0, _pack

_R_GAS = 8.314462618


def _datacenter_liquid_cooling(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Direct-to-chip / immersion CDU cooling loop with dry-cooler vs chiller & district heat reuse."""
    it_load_kw = max(10.0, float(p.get("it_load_kw", 1000.0)))
    t_supply_c = float(p.get("coolant_supply_temp_c", 35.0))
    dt_rack_c = max(2.0, float(p.get("rack_delta_t_c", 12.0)))
    cdu_approach_c = max(1.0, float(p.get("cdu_approach_c", 4.0)))
    pump_frac = min(max(float(p.get("pump_fan_power_fraction", 0.04)), 0.005), 0.25)
    chiller_cop = max(1.5, float(p.get("chiller_cop", 4.5)))
    heat_reuse_frac = min(
        max(float(p.get("waste_heat_reuse_fraction", 0.30)), 0.0), 0.90
    )

    t_return_c = t_supply_c + dt_rack_c
    t_secondary_c = t_return_c - cdu_approach_c
    t0_c = t0_k - _K0
    # Free dry-cooling whenever secondary fluid exceeds ambient + 5 C approach; else trim chiller
    free_cooling_margin = t_secondary_c - (t0_c + 5.0)
    chiller_frac = (
        0.0 if free_cooling_margin >= 0.0 else min(1.0, abs(free_cooling_margin) / 15.0)
    )
    w_chiller = (it_load_kw * chiller_frac) / chiller_cop
    w_pump_fan = it_load_kw * pump_frac
    w_cooling_total = w_chiller + w_pump_fan
    pue = 1.0 + w_cooling_total / it_load_kw

    t_chip_k = (t_return_c + 20.0) + _K0
    t_lm_sec_k = ((t_secondary_c + _K0) - (t_supply_c + _K0)) / math.log(
        max((t_secondary_c + _K0) / max(t_supply_c + _K0, 1.0), 1.0001)
    )
    ex_it_heat = it_load_kw * max(0.0, 1.0 - t0_k / t_chip_k)
    ex_cdu_out = it_load_kw * max(0.0, 1.0 - t0_k / t_lm_sec_k)
    ex_reused = ex_cdu_out * heat_reuse_frac
    ex_in = ex_it_heat + w_cooling_total
    return _pack(
        model="datacenter_liquid_cooling",
        domain="datacenter_hvac",
        ex_in_kw=ex_in,
        ex_out_kw=ex_reused,
        best_available_eta2=0.68,
        capex_proxy_usd=it_load_kw
        * (420.0 + 180.0 * chiller_frac + 140.0 * heat_reuse_frac),
        emissions_proxy_kgco2_hr=w_cooling_total * 0.35,
        metrics={
            "pue": round(pue, 4),
            "coolant_return_temp_c": round(t_return_c, 2),
            "cooling_power_kw": round(w_cooling_total, 2),
            "free_cooling_fraction": round(1.0 - chiller_frac, 3),
            "recoverable_heat_kw": round(it_load_kw * heat_reuse_frac, 2),
        },
        components=[
            {
                "id": "cold_plate_and_cdu_approach",
                "exergy_destruction_kw": round(max(0.0, ex_it_heat - ex_cdu_out), 3),
            },
            {
                "id": "chiller_and_pumps",
                "exergy_destruction_kw": round(w_cooling_total, 3),
            },
            {
                "id": "unrecovered_heat_rejection",
                "exergy_destruction_kw": round(max(0.0, ex_cdu_out - ex_reused), 3),
            },
        ],
    )


def _hvac_psychrometric_ahu(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Air Handling Unit cooling, dehumidification, economizer/ERV recovery, and fan power."""
    airflow_kg_s = max(0.5, float(p.get("airflow_kg_s", 10.0)))
    t_oa_c = float(p.get("outdoor_temp_c", 32.0))
    t_sa_c = float(p.get("supply_temp_c", 14.0))
    latent_ratio = min(max(float(p.get("latent_load_fraction", 0.30)), 0.0), 0.70)
    erv_eff = min(max(float(p.get("erv_effectiveness", 0.65)), 0.0), 0.90)
    chiller_cop = max(1.8, float(p.get("chiller_cop", 4.2)))
    fan_sfp_kw_per_kg_s = max(0.2, float(p.get("fan_specific_power_kw_per_kg_s", 1.2)))

    t_oa_eff_c = t_oa_c - erv_eff * max(0.0, t_oa_c - 24.0)
    q_sensible = airflow_kg_s * 1.006 * max(0.0, t_oa_eff_c - t_sa_c)
    q_total = q_sensible / max(1.0 - latent_ratio, 0.25)
    w_chiller = q_total / chiller_cop
    w_fan = airflow_kg_s * fan_sfp_kw_per_kg_s
    w_total = w_chiller + w_fan

    t_cold_k = t_sa_c + _K0
    ex_cooling_service = q_total * max(0.0, t0_k / t_cold_k - 1.0)
    return _pack(
        model="hvac_psychrometric_ahu",
        domain="datacenter_hvac",
        ex_in_kw=w_total,
        ex_out_kw=min(ex_cooling_service, w_total),
        best_available_eta2=0.55,
        capex_proxy_usd=airflow_kg_s * (2800.0 + 1600.0 * erv_eff),
        emissions_proxy_kgco2_hr=w_total * 0.35,
        metrics={
            "cooling_coil_duty_kw": round(q_total, 2),
            "sensible_duty_kw": round(q_sensible, 2),
            "latent_duty_kw": round(q_total - q_sensible, 2),
            "chiller_power_kw": round(w_chiller, 2),
            "fan_power_kw": round(w_fan, 2),
            "cooling_exergy_service_kw": round(ex_cooling_service, 2),
        },
        components=[
            {
                "id": "chiller_and_coil_approach",
                "exergy_destruction_kw": round(
                    max(0.0, w_chiller - ex_cooling_service), 3
                ),
            },
            {"id": "supply_return_fans", "exergy_destruction_kw": round(w_fan, 3)},
        ],
    )


def _hydrogen_compression_liquefaction(
    p: Mapping[str, float], t0_k: float
) -> dict[str, Any]:
    """Green H2 conditioning: 700-bar multistage compression or 20 K cryogenic LH2 liquefaction."""
    h2_kg_hr = max(1.0, float(p.get("h2_mass_flow_kg_hr", 200.0)))
    p_in_bar = max(1.0, float(p.get("inlet_pressure_bar", 30.0)))
    p_out_bar = max(p_in_bar, float(p.get("outlet_pressure_bar", 700.0)))
    liquefy = float(p.get("liquefaction_mode", 0.0)) >= 0.5
    comp_eta_s = min(max(float(p.get("compressor_isentropic_eff", 0.78)), 0.4), 0.95)
    liq_fom = min(max(float(p.get("liquefier_figure_of_merit", 0.42)), 0.15), 0.80)

    m_dot = h2_kg_hr / 3600.0
    r_h2_kj_kg_k = _R_GAS / 2.01588  # kJ/(kg*K)
    # Ideal isothermal compression exergy from p_in to p_out
    w_min_comp_kw = (
        m_dot * r_h2_kj_kg_k * t0_k * math.log(max(p_out_bar / p_in_bar, 1.0001))
    )
    if liquefy:
        # Ideal minimum liquefaction work for normal->para H2 from 30 bar, 293 K to 20 K (~3.25 kWh/kg)
        w_min_liq_kwh_kg = 3.25 * (t0_k / 293.15)
        ex_gain_kw = h2_kg_hr * w_min_liq_kwh_kg
        w_actual_kw = ex_gain_kw / liq_fom
        specific_kwh_kg = w_actual_kw / h2_kg_hr
        capex = h2_kg_hr * 28_000.0
        comp_id = "cryogenic_liquefier_irreversibility"
    else:
        ex_gain_kw = w_min_comp_kw
        # Multistage compression penalty relative to isothermal minimum
        w_actual_kw = w_min_comp_kw / (comp_eta_s * 0.82)
        specific_kwh_kg = w_actual_kw / h2_kg_hr
        capex = h2_kg_hr * 4200.0 * (p_out_bar / 350.0) ** 0.35
        comp_id = "multistage_compression_and_aftercooling"

    return _pack(
        model="hydrogen_compression_liquefaction",
        domain="hydrogen_ccs",
        ex_in_kw=w_actual_kw,
        ex_out_kw=min(ex_gain_kw, w_actual_kw),
        best_available_eta2=0.65 if not liquefy else 0.55,
        capex_proxy_usd=capex,
        emissions_proxy_kgco2_hr=w_actual_kw * 0.25,
        metrics={
            "mode": "cryogenic_lh2" if liquefy else "compressed_gh2",
            "specific_work_kwh_per_kg_h2": round(specific_kwh_kg, 3),
            "ideal_minimum_work_kw": round(ex_gain_kw, 2),
            "actual_electric_work_kw": round(w_actual_kw, 2),
        },
        components=[
            {
                "id": comp_id,
                "exergy_destruction_kw": round(max(0.0, w_actual_kw - ex_gain_kw), 3),
            },
        ],
    )


def _direct_air_capture_ccs(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """DAC (400 ppm) or post-combustion amine CCS comparing Gibbs separation floor vs actual exergy."""
    co2_kg_hr = max(10.0, float(p.get("co2_capture_kg_hr", 1000.0)))
    x_co2 = min(max(float(p.get("inlet_co2_mole_fraction", 0.00042)), 1e-4), 0.50)
    regen_temp_c = float(p.get("regeneration_temp_c", 100.0))
    thermal_mj_per_kg = max(0.5, float(p.get("thermal_energy_mj_per_kg_co2", 5.5)))
    elec_kwh_per_t = max(20.0, float(p.get("electric_work_kwh_per_t_co2", 350.0)))

    # Reversible minimum separation work W_min = -R*T0*ln(x_co2) + compression to 110 bar (~0.10 kWh/kg)
    n_co2_mol_s = (co2_kg_hr / 3600.0) * 1000.0 / 44.0095
    w_min_sep_kw = (-_R_GAS * t0_k * math.log(x_co2) * n_co2_mol_s) / 1000.0
    w_min_comp_kw = (
        co2_kg_hr / 1000.0
    ) * 95.0  # ~95 kWh/t ideal isothermal compression to 110 bar
    ex_product_kw = w_min_sep_kw + w_min_comp_kw

    q_regen_kw = (co2_kg_hr * thermal_mj_per_kg) / 3.6
    fx_regen = max(0.0, 1.0 - t0_k / (regen_temp_c + _K0))
    ex_thermal_in = q_regen_kw * fx_regen
    w_elec_in = (co2_kg_hr / 1000.0) * elec_kwh_per_t
    ex_in = ex_thermal_in + w_elec_in
    return _pack(
        model="direct_air_capture_ccs",
        domain="hydrogen_ccs",
        ex_in_kw=ex_in,
        ex_out_kw=min(ex_product_kw, ex_in),
        best_available_eta2=0.35 if x_co2 < 0.01 else 0.50,
        capex_proxy_usd=(co2_kg_hr / 1000.0)
        * (1_800_000.0 if x_co2 < 0.01 else 450_000.0),
        emissions_proxy_kgco2_hr=w_elec_in * 0.25 + q_regen_kw * 0.18,
        metrics={
            "gibbs_min_separation_kwh_per_t": round(
                w_min_sep_kw * 1000.0 / co2_kg_hr, 2
            ),
            "thermal_exergy_input_kw": round(ex_thermal_in, 2),
            "electric_input_kw": round(w_elec_in, 2),
            "total_thermal_duty_kw": round(q_regen_kw, 2),
        },
        components=[
            {
                "id": "sorbent_desorption_and_approach",
                "exergy_destruction_kw": round(
                    max(0.0, ex_thermal_in - w_min_sep_kw), 3
                ),
            },
            {
                "id": "blower_and_co2_compression",
                "exergy_destruction_kw": round(max(0.0, w_elec_in - w_min_comp_kw), 3),
            },
        ],
    )


def _high_temp_steam_heat_pump(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """100-200 C industrial steam-generating cascade / MVR high-temperature heat pump."""
    steam_kw = max(50.0, float(p.get("steam_demand_kw", 2000.0)))
    t_source_c = float(p.get("waste_heat_source_c", 70.0))
    t_steam_c = max(t_source_c + 15.0, float(p.get("steam_delivery_temp_c", 150.0)))
    hx_pinch_c = max(2.0, float(p.get("hx_pinch_c", 6.0)))
    eta_carnot = min(max(float(p.get("carnot_efficiency_fraction", 0.50)), 0.25), 0.72)

    t_cond_k = t_steam_c + hx_pinch_c + _K0
    t_evap_k = max(t0_k - 10.0, t_source_c - hx_pinch_c + _K0)
    cop_carnot = t_cond_k / max(t_cond_k - t_evap_k, 1.0)
    cop_actual = max(1.05, cop_carnot * eta_carnot)
    w_comp_kw = steam_kw / cop_actual
    q_source_kw = steam_kw - w_comp_kw

    ex_steam = steam_kw * max(0.0, 1.0 - t0_k / (t_steam_c + _K0))
    ex_source = q_source_kw * max(0.0, 1.0 - t0_k / (t_source_c + _K0))
    ex_in = w_comp_kw + ex_source
    return _pack(
        model="high_temp_steam_heat_pump",
        domain="industrial_thermal_power",
        ex_in_kw=ex_in,
        ex_out_kw=min(ex_steam, ex_in),
        best_available_eta2=0.72,
        capex_proxy_usd=steam_kw * (580.0 + 3.5 * max(0.0, t_steam_c - 100.0)),
        emissions_proxy_kgco2_hr=w_comp_kw * 0.25,
        metrics={
            "cop_actual": round(cop_actual, 3),
            "cop_carnot": round(cop_carnot, 3),
            "temperature_lift_c": round(t_steam_c - t_source_c, 2),
            "compressor_work_kw": round(w_comp_kw, 2),
            "waste_heat_absorbed_kw": round(q_source_kw, 2),
        },
        components=[
            {
                "id": "compressor_and_mvr_stage",
                "exergy_destruction_kw": round(
                    max(0.0, (w_comp_kw + ex_source - ex_steam) * 0.65), 3
                ),
            },
            {
                "id": "evaporator_and_condenser_pinch",
                "exergy_destruction_kw": round(
                    max(0.0, (w_comp_kw + ex_source - ex_steam) * 0.35), 3
                ),
            },
        ],
    )


def _carnot_battery_ptes(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Pumped Thermal Energy Storage / Carnot Battery (heat-pump charge + thermal store + heat engine)."""
    charge_kw = max(100.0, float(p.get("charge_power_kw", 5000.0)))
    t_hot_c = float(p.get("hot_store_temp_c", 550.0))
    t_cold_c = float(p.get("cold_store_temp_c", 20.0))
    cop_charge = max(1.0, float(p.get("charge_cop", 1.35)))
    storage_loss_frac = min(
        max(float(p.get("storage_thermal_loss_fraction", 0.04)), 0.0), 0.30
    )
    engine_carnot_frac = min(
        max(float(p.get("discharge_carnot_fraction", 0.65)), 0.30), 0.85
    )
    chp_heat_frac = min(max(float(p.get("chp_heat_recovery_fraction", 0.0)), 0.0), 0.60)

    q_stored = charge_kw * cop_charge * (1.0 - storage_loss_frac)
    t_hot_k = t_hot_c + _K0
    t_cold_k = max(t0_k - 30.0, t_cold_c + _K0)
    eta_carnot = max(0.05, 1.0 - t_cold_k / t_hot_k)
    eta_engine = eta_carnot * engine_carnot_frac
    w_discharge = q_stored * eta_engine
    q_reject = q_stored - w_discharge
    ex_chp = q_reject * chp_heat_frac * max(0.0, 1.0 - t0_k / (90.0 + _K0))
    rte = w_discharge / charge_kw
    return _pack(
        model="carnot_battery_ptes",
        domain="energy_storage",
        ex_in_kw=charge_kw,
        ex_out_kw=min(w_discharge + ex_chp, charge_kw),
        best_available_eta2=0.72,
        capex_proxy_usd=charge_kw * (950.0 + 1.1 * t_hot_c),
        emissions_proxy_kgco2_hr=(charge_kw - w_discharge) * 0.15,
        metrics={
            "round_trip_electric_efficiency": round(rte, 4),
            "discharge_power_kw": round(w_discharge, 2),
            "discharge_thermal_efficiency": round(eta_engine, 4),
            "stored_thermal_power_kw": round(q_stored, 2),
        },
        components=[
            {
                "id": "charge_heat_pump_or_heater",
                "exergy_destruction_kw": round(
                    max(0.0, charge_kw - q_stored * (1.0 - t0_k / t_hot_k)), 3
                ),
            },
            {
                "id": "thermal_store_standby_loss",
                "exergy_destruction_kw": round(
                    charge_kw * cop_charge * storage_loss_frac * (1.0 - t0_k / t_hot_k),
                    3,
                ),
            },
            {
                "id": "discharge_power_cycle",
                "exergy_destruction_kw": round(
                    max(0.0, q_stored * (1.0 - t0_k / t_hot_k) - w_discharge - ex_chp),
                    3,
                ),
            },
        ],
    )


INFRASTRUCTURE_SYSTEM_MODELS: dict[
    str,
    tuple[
        str,
        str,
        dict[str, float],
        Callable[[Mapping[str, float], float], dict[str, Any]],
    ],
] = {
    "datacenter_liquid_cooling": (
        "datacenter_hvac",
        "AI Data Center direct-to-chip / immersion CDU cooling & heat reuse",
        {
            "it_load_kw": 1000.0,
            "coolant_supply_temp_c": 35.0,
            "rack_delta_t_c": 12.0,
            "cdu_approach_c": 4.0,
            "pump_fan_power_fraction": 0.04,
            "chiller_cop": 4.5,
            "waste_heat_reuse_fraction": 0.30,
        },
        _datacenter_liquid_cooling,
    ),
    "hvac_psychrometric_ahu": (
        "datacenter_hvac",
        "Commercial / industrial HVAC psychrometric AHU with ERV & dehumidification",
        {
            "airflow_kg_s": 10.0,
            "outdoor_temp_c": 32.0,
            "supply_temp_c": 14.0,
            "latent_load_fraction": 0.30,
            "erv_effectiveness": 0.65,
            "chiller_cop": 4.2,
            "fan_specific_power_kw_per_kg_s": 1.2,
        },
        _hvac_psychrometric_ahu,
    ),
    "hydrogen_compression_liquefaction": (
        "hydrogen_ccs",
        "Green H2 700-bar multistage compression or 20 K cryogenic LH2 liquefaction",
        {
            "h2_mass_flow_kg_hr": 200.0,
            "inlet_pressure_bar": 30.0,
            "outlet_pressure_bar": 700.0,
            "liquefaction_mode": 0.0,
            "compressor_isentropic_eff": 0.78,
            "liquefier_figure_of_merit": 0.42,
        },
        _hydrogen_compression_liquefaction,
    ),
    "direct_air_capture_ccs": (
        "hydrogen_ccs",
        "Direct Air Capture (DAC) or post-combustion amine CCS vs Gibbs separation floor",
        {
            "co2_capture_kg_hr": 1000.0,
            "inlet_co2_mole_fraction": 0.00042,
            "regeneration_temp_c": 100.0,
            "thermal_energy_mj_per_kg_co2": 5.5,
            "electric_work_kwh_per_t_co2": 350.0,
        },
        _direct_air_capture_ccs,
    ),
    "high_temp_steam_heat_pump": (
        "industrial_thermal_power",
        "100-200 C steam-generating industrial high-temperature heat pump (MVR/cascade)",
        {
            "steam_demand_kw": 2000.0,
            "waste_heat_source_c": 70.0,
            "steam_delivery_temp_c": 150.0,
            "hx_pinch_c": 6.0,
            "carnot_efficiency_fraction": 0.50,
        },
        _high_temp_steam_heat_pump,
    ),
    "carnot_battery_ptes": (
        "energy_storage",
        "Carnot Battery / Pumped Thermal Energy Storage (PTES)",
        {
            "charge_power_kw": 5000.0,
            "hot_store_temp_c": 550.0,
            "cold_store_temp_c": 20.0,
            "charge_cop": 1.35,
            "storage_thermal_loss_fraction": 0.04,
            "discharge_carnot_fraction": 0.65,
            "chp_heat_recovery_fraction": 0.0,
        },
        _carnot_battery_ptes,
    ),
}
