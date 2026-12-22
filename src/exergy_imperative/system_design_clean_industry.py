"""Second-Law system design models for Solar PV, Grid Storage, Syn/Bio Fuels, and Heavy Industry."""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .system_design_models import _K0, _pack

_T_SUN_K = 5778.0


def _petela_fx(t0_k: float) -> float:
    r = t0_k / _T_SUN_K
    return max(0.0, 1.0 - (4.0 / 3.0) * r + (1.0 / 3.0) * (r**4))


def _solar_pv_system(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Single-junction / tandem Solar PV or hybrid PV-Thermal array (Petela radiative exergy)."""
    irradiance_w_m2 = max(100.0, float(p.get("irradiance_w_m2", 850.0)))
    area_m2 = max(1.0, float(p.get("array_area_m2", 5000.0)))
    stc_eff = min(max(float(p.get("module_stc_efficiency", 0.22)), 0.08), 0.48)
    cell_temp_c = float(p.get("cell_temp_c", 48.0))
    temp_coeff_per_c = float(p.get("temp_coeff_per_c", -0.0035))
    inverter_eff = min(max(float(p.get("inverter_bos_efficiency", 0.96)), 0.70), 0.995)
    pvt_thermal_eff = min(max(float(p.get("pvt_thermal_recovery_eff", 0.0)), 0.0), 0.55)

    q_solar_kw = (irradiance_w_m2 * area_m2) / 1000.0
    ex_solar_kw = q_solar_kw * _petela_fx(t0_k)
    eff_actual = max(0.02, stc_eff * (1.0 + temp_coeff_per_c * (cell_temp_c - 25.0)))
    p_dc_kw = q_solar_kw * eff_actual
    p_ac_kw = p_dc_kw * inverter_eff
    q_pvt_kw = q_solar_kw * pvt_thermal_eff
    ex_pvt_kw = q_pvt_kw * max(0.0, 1.0 - t0_k / max(cell_temp_c - 5.0 + _K0, t0_k))
    return _pack(
        model="solar_pv_system",
        domain="solar_storage",
        ex_in_kw=ex_solar_kw,
        ex_out_kw=min(p_ac_kw + ex_pvt_kw, ex_solar_kw),
        best_available_eta2=0.42,
        capex_proxy_usd=(area_m2 * stc_eff) * (780.0 + 320.0 * pvt_thermal_eff),
        emissions_proxy_kgco2_hr=0.0,
        metrics={
            "solar_irradiance_kw": round(q_solar_kw, 2),
            "ac_electric_output_kw": round(p_ac_kw, 2),
            "net_ac_efficiency": round(p_ac_kw / q_solar_kw, 4),
            "pvt_thermal_output_kw": round(q_pvt_kw, 2),
            "petela_exergy_factor": round(_petela_fx(t0_k), 4),
        },
        components=[
            {
                "id": "bandgap_thermalization_and_recombination",
                "exergy_destruction_kw": round(
                    max(0.0, ex_solar_kw - p_dc_kw - ex_pvt_kw), 3
                ),
            },
            {
                "id": "inverter_and_bos_losses",
                "exergy_destruction_kw": round(max(0.0, p_dc_kw - p_ac_kw), 3),
            },
        ],
    )


def _grid_energy_storage(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Utility-scale grid storage (LFP BESS, Redox Flow, Pumped Hydro, or CAES)."""
    power_kw = max(50.0, float(p.get("discharge_power_kw", 10_000.0)))
    dc_rte = min(max(float(p.get("dc_round_trip_eff", 0.91)), 0.45), 0.99)
    pcs_one_way = min(max(float(p.get("pcs_inverter_eff", 0.975)), 0.80), 0.995)
    aux_frac = min(max(float(p.get("auxiliary_hvac_fraction", 0.025)), 0.0), 0.15)
    self_discharge_frac = min(
        max(float(p.get("cycle_self_discharge_fraction", 0.005)), 0.0), 0.15
    )

    ac_rte = dc_rte * (pcs_one_way**2) * (1.0 - self_discharge_frac) * (1.0 - aux_frac)
    charge_in_kw = power_kw / max(ac_rte, 0.10)
    loss_pcs = charge_in_kw * (1.0 - pcs_one_way**2)
    loss_cell = charge_in_kw * (pcs_one_way**2) * (1.0 - dc_rte)
    loss_aux = max(0.0, charge_in_kw - power_kw - loss_pcs - loss_cell)
    return _pack(
        model="grid_energy_storage",
        domain="solar_storage",
        ex_in_kw=charge_in_kw,
        ex_out_kw=power_kw,
        best_available_eta2=0.92,
        capex_proxy_usd=power_kw * 1150.0,
        emissions_proxy_kgco2_hr=(charge_in_kw - power_kw) * 0.25,
        metrics={
            "ac_round_trip_efficiency": round(ac_rte, 4),
            "charge_input_kw": round(charge_in_kw, 2),
            "discharge_output_kw": round(power_kw, 2),
            "round_trip_exergy_loss_kw": round(charge_in_kw - power_kw, 2),
        },
        components=[
            {
                "id": "cell_or_mechanical_hysteresis",
                "exergy_destruction_kw": round(loss_cell, 3),
            },
            {
                "id": "pcs_bidirectional_inverter",
                "exergy_destruction_kw": round(loss_pcs, 3),
            },
            {
                "id": "hvac_aux_and_self_discharge",
                "exergy_destruction_kw": round(loss_aux, 3),
            },
        ],
    )


def _power_to_methane_sabatier(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Power-to-Methane (electrolysis + CO2 Sabatier methanation with exothermic heat recovery)."""
    ch4_kg_hr = max(10.0, float(p.get("methane_output_kg_hr", 500.0)))
    elec_eta2 = min(max(float(p.get("electrolyzer_exergy_eff", 0.68)), 0.40), 0.90)
    co2_cap_mj_kg = max(0.5, float(p.get("co2_capture_exergy_mj_per_kg", 2.0)))
    heat_rec_frac = min(
        max(float(p.get("sabatier_heat_recovery_fraction", 0.60)), 0.0), 0.90
    )

    # CH4 chemical exergy ~51.8 MJ/kg; needs 0.5 kg H2 and 2.74 kg CO2 per kg CH4
    ex_ch4_kw = (ch4_kg_hr * 51.8) / 3.6
    ex_h2_needed = (ch4_kg_hr * 0.50 * 118.0) / 3.6
    w_elec = ex_h2_needed / elec_eta2
    ex_co2_cap = (ch4_kg_hr * 2.74 * co2_cap_mj_kg) / 3.6
    # Sabatier exothermic reaction heat (~10.3 MJ/kg CH4 at ~300 C)
    q_sabatier_kw = (ch4_kg_hr * 10.3) / 3.6
    ex_heat_rec = q_sabatier_kw * heat_rec_frac * max(0.0, 1.0 - t0_k / (280.0 + _K0))
    ex_in = w_elec + ex_co2_cap
    return _pack(
        model="power_to_methane_sabatier",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=min(ex_ch4_kw + ex_heat_rec, ex_in),
        best_available_eta2=0.68,
        capex_proxy_usd=w_elec * 1450.0,
        emissions_proxy_kgco2_hr=w_elec * 0.08,
        metrics={
            "sng_chemical_exergy_kw": round(ex_ch4_kw, 2),
            "electrolyzer_power_kw": round(w_elec, 2),
            "sabatier_heat_recovered_exergy_kw": round(ex_heat_rec, 2),
        },
        components=[
            {
                "id": "water_electrolysis",
                "exergy_destruction_kw": round(max(0.0, w_elec - ex_h2_needed), 3),
            },
            {
                "id": "sabatier_reactor_and_co2_capture",
                "exergy_destruction_kw": round(
                    max(0.0, ex_h2_needed + ex_co2_cap - ex_ch4_kw - ex_heat_rec), 3
                ),
            },
        ],
    )


def _saf_alcohol_to_jet(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Alcohol-to-Jet (ATJ) bio-SAF pathway (ethanol dehydration, oligomerization, hydrotreating)."""
    ethanol_kg_hr = max(50.0, float(p.get("ethanol_feed_kg_hr", 2000.0)))
    mass_yield = min(max(float(p.get("saf_mass_yield", 0.56)), 0.35), 0.65)
    h2_kg_per_kg_etoh = max(0.005, float(p.get("h2_kg_per_kg_ethanol", 0.015)))
    heat_int_frac = min(max(float(p.get("heat_integration_fraction", 0.55)), 0.0), 0.85)

    # Ethanol e_ch ~29.5 MJ/kg, SAF e_ch ~45.8 MJ/kg
    ex_etoh_kw = (ethanol_kg_hr * 29.5) / 3.6
    ex_h2_kw = (ethanol_kg_hr * h2_kg_per_kg_etoh * 118.0) / 3.6
    q_proc_kw = (ethanol_kg_hr * 3.8 * (1.0 - 0.5 * heat_int_frac)) / 3.6
    ex_proc_kw = q_proc_kw * max(0.0, 1.0 - t0_k / (350.0 + _K0))
    ex_saf_kw = (ethanol_kg_hr * mass_yield * 45.8) / 3.6
    ex_in = ex_etoh_kw + ex_h2_kw + ex_proc_kw
    return _pack(
        model="saf_alcohol_to_jet",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=min(ex_saf_kw, ex_in),
        best_available_eta2=0.84,
        capex_proxy_usd=ethanol_kg_hr * 1850.0,
        emissions_proxy_kgco2_hr=q_proc_kw * 0.18,
        metrics={
            "saf_output_kg_hr": round(ethanol_kg_hr * mass_yield, 2),
            "saf_chemical_exergy_kw": round(ex_saf_kw, 2),
            "process_heat_kw": round(q_proc_kw, 2),
        },
        components=[
            {
                "id": "dehydration_and_oligomerization",
                "exergy_destruction_kw": round(max(0.0, ex_in - ex_saf_kw) * 0.7, 3),
            },
            {
                "id": "hydrotreating_and_fractionation",
                "exergy_destruction_kw": round(max(0.0, ex_in - ex_saf_kw) * 0.3, 3),
            },
        ],
    )


def _electric_arc_furnace_steel(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Secondary scrap Electric Arc Furnace (EAF) steelmaking with off-gas scrap preheating."""
    steel_t_hr = max(1.0, float(p.get("steel_output_t_hr", 80.0)))
    elec_kwh_per_t = max(250.0, float(p.get("electric_kwh_per_t_steel", 410.0)))
    chem_kwh_per_t = max(0.0, float(p.get("chemical_fuel_kwh_per_t", 120.0)))
    preheat_frac = min(
        max(float(p.get("scrap_preheat_recovery_fraction", 0.30)), 0.0), 0.70
    )

    # Minimum thermodynamic enthalpy/exergy to melt scrap steel to 1600 C (~360 kWh/t, Carnot weighted ~275 kWh_ex/t)
    ex_liquid_steel_kw = steel_t_hr * 275.0
    w_elec_kw = steel_t_hr * elec_kwh_per_t * (1.0 - 0.18 * preheat_frac)
    ex_chem_kw = steel_t_hr * chem_kwh_per_t * 1.04
    ex_in = w_elec_kw + ex_chem_kw
    return _pack(
        model="electric_arc_furnace_steel",
        domain="industrial_processes",
        ex_in_kw=ex_in,
        ex_out_kw=min(ex_liquid_steel_kw, ex_in),
        best_available_eta2=0.68,
        capex_proxy_usd=steel_t_hr * 1_450_000.0 * (1.0 + 0.12 * preheat_frac),
        emissions_proxy_kgco2_hr=w_elec_kw * 0.25 + ex_chem_kw * 0.24,
        metrics={
            "specific_electric_kwh_per_t": round(w_elec_kw / steel_t_hr, 1),
            "total_exergy_input_kw": round(ex_in, 1),
            "liquid_steel_thermal_exergy_kw": round(ex_liquid_steel_kw, 1),
        },
        components=[
            {
                "id": "arc_and_slag_irreversibility",
                "exergy_destruction_kw": round(
                    max(0.0, ex_in - ex_liquid_steel_kw) * 0.62, 2
                ),
            },
            {
                "id": "offgas_and_cooling_water_loss",
                "exergy_destruction_kw": round(
                    max(0.0, ex_in - ex_liquid_steel_kw) * 0.38, 2
                ),
            },
        ],
    )


def _cement_kiln_clinker(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    """Dry-process preheater/precalciner cement kiln with clinker-cooler ORC waste-heat recovery."""
    clinker_t_hr = max(5.0, float(p.get("clinker_output_t_hr", 120.0)))
    fuel_mj_per_kg = max(2.6, float(p.get("specific_thermal_mj_per_kg_clinker", 3.3)))
    whr_orc_frac = min(max(float(p.get("cooler_whr_orc_fraction", 0.35)), 0.0), 0.85)
    alt_fuel_share = min(max(float(p.get("alternative_fuel_share", 0.20)), 0.0), 0.80)

    # Theoretical minimum clinker reaction exergy (calcination + clinkering ~1.76 MJ/kg -> ~1.55 MJ_ex/kg)
    ex_clinker_kw = (clinker_t_hr * 1000.0 * 1.55) / 3.6
    ex_fuel_kw = (clinker_t_hr * 1000.0 * fuel_mj_per_kg * 1.05) / 3.6
    # Cooler + preheater exhaust waste heat (~0.65 MJ/kg) recovered via ORC at ~18% net efficiency
    w_whr_kw = ((clinker_t_hr * 1000.0 * 0.65) / 3.6) * whr_orc_frac * 0.18
    # Combustion CO2 (~0.30 t/t reduced by biomass/alt share) + process calcination CO2 (~0.52 t/t)
    co2_hr = clinker_t_hr * 1000.0 * (0.52 + 0.30 * (1.0 - 0.6 * alt_fuel_share))
    return _pack(
        model="cement_kiln_clinker",
        domain="industrial_processes",
        ex_in_kw=ex_fuel_kw,
        ex_out_kw=min(ex_clinker_kw + w_whr_kw, ex_fuel_kw),
        best_available_eta2=0.62,
        capex_proxy_usd=clinker_t_hr * (1_900_000.0 + 95_000.0 * whr_orc_frac),
        emissions_proxy_kgco2_hr=co2_hr,
        metrics={
            "clinker_reaction_exergy_kw": round(ex_clinker_kw, 1),
            "fuel_exergy_input_kw": round(ex_fuel_kw, 1),
            "whr_orc_power_kw": round(w_whr_kw, 1),
            "co2_intensity_kg_per_t_clinker": round(co2_hr / clinker_t_hr, 1),
        },
        components=[
            {
                "id": "kiln_combustion_and_calcination",
                "exergy_destruction_kw": round(
                    max(0.0, ex_fuel_kw - ex_clinker_kw - w_whr_kw) * 0.72, 2
                ),
            },
            {
                "id": "cooler_and_preheater_exhaust",
                "exergy_destruction_kw": round(
                    max(0.0, ex_fuel_kw - ex_clinker_kw - w_whr_kw) * 0.28, 2
                ),
            },
        ],
    )


CLEAN_INDUSTRY_SYSTEM_MODELS: dict[
    str,
    tuple[
        str,
        str,
        dict[str, float],
        Callable[[Mapping[str, float], float], dict[str, Any]],
    ],
] = {
    "solar_pv_system": (
        "solar_storage",
        "Solar PV / hybrid PV-Thermal array (Petela radiative exergy + thermal derating)",
        {
            "irradiance_w_m2": 850.0,
            "array_area_m2": 5000.0,
            "module_stc_efficiency": 0.22,
            "cell_temp_c": 48.0,
            "temp_coeff_per_c": -0.0035,
            "inverter_bos_efficiency": 0.96,
            "pvt_thermal_recovery_eff": 0.0,
        },
        _solar_pv_system,
    ),
    "grid_energy_storage": (
        "solar_storage",
        "Utility grid energy storage (LFP BESS / Flow / Pumped Hydro / CAES round-trip exergy)",
        {
            "discharge_power_kw": 10_000.0,
            "dc_round_trip_eff": 0.91,
            "pcs_inverter_eff": 0.975,
            "auxiliary_hvac_fraction": 0.025,
            "cycle_self_discharge_fraction": 0.005,
        },
        _grid_energy_storage,
    ),
    "power_to_methane_sabatier": (
        "synthetic_biofuels",
        "Power-to-Methane (electrolysis + CO2 Sabatier methanation with heat integration)",
        {
            "methane_output_kg_hr": 500.0,
            "electrolyzer_exergy_eff": 0.68,
            "co2_capture_exergy_mj_per_kg": 2.0,
            "sabatier_heat_recovery_fraction": 0.60,
        },
        _power_to_methane_sabatier,
    ),
    "saf_alcohol_to_jet": (
        "synthetic_biofuels",
        "Alcohol-to-Jet (ATJ) bio-SAF pathway (dehydration + oligomerization + hydrotreating)",
        {
            "ethanol_feed_kg_hr": 2000.0,
            "saf_mass_yield": 0.56,
            "h2_kg_per_kg_ethanol": 0.015,
            "heat_integration_fraction": 0.55,
        },
        _saf_alcohol_to_jet,
    ),
    "electric_arc_furnace_steel": (
        "industrial_processes",
        "Electric Arc Furnace (EAF) secondary steelmaking with scrap preheating",
        {
            "steel_output_t_hr": 80.0,
            "electric_kwh_per_t_steel": 410.0,
            "chemical_fuel_kwh_per_t": 120.0,
            "scrap_preheat_recovery_fraction": 0.30,
        },
        _electric_arc_furnace_steel,
    ),
    "cement_kiln_clinker": (
        "industrial_processes",
        "Dry-process precalciner cement kiln with clinker-cooler ORC waste-heat recovery",
        {
            "clinker_output_t_hr": 120.0,
            "specific_thermal_mj_per_kg_clinker": 3.3,
            "cooler_whr_orc_fraction": 0.35,
            "alternative_fuel_share": 0.20,
        },
        _cement_kiln_clinker,
    ),
}
