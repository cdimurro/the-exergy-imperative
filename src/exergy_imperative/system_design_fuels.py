"""Second-Law process design models for synthetic e-fuels and biofuels.

Chemical exergy values follow Szargut standard reference baselines (MJ_ex/kg):
H2=118.1, CH3OH=22.4, FT_eSAF=45.2, NH3=19.8, CH4=51.8, Ethanol=29.5,
dry lignocellulosic biomass=19.5, waste lipid oil=39.8.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping

from .system_design_models import _pack

_R_GAS = 8.314462618


def _power_to_methanol(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    prod_kg_hr = float(p.get("methanol_output_kg_hr", 1000.0))
    eta_elec = float(p.get("electrolyzer_exergy_eff", 0.66))
    co2_ex_mj_kg = float(
        p.get("co2_capture_exergy_mj_per_kg", 2.2)
    )  # ~2.2 point source, ~5.5 DAC
    h2_stoich_excess = float(p.get("h2_stoich_ratio", 1.04))
    heat_int = float(p.get("heat_integration_fraction", 0.50))
    grid_ef = float(p.get("grid_emission_kgco2_kwh", 0.04))
    # Stoichiometry: CO2 + 3 H2 -> CH3OH + H2O => 0.1887 kg H2 & 1.374 kg CO2 per kg CH3OH
    h2_kg_hr = prod_kg_hr * 0.1887 * h2_stoich_excess
    co2_kg_hr = prod_kg_hr * 1.374
    ex_h2_kw = h2_kg_hr * (118.1 / 3.6)
    w_elec_kw = ex_h2_kw / max(eta_elec, 0.25)
    ex_co2_kw = co2_kg_hr * (co2_ex_mj_kg / 3.6)
    w_comp_dist_kw = prod_kg_hr * (0.42 + 0.55 * (1.0 - min(max(heat_int, 0.0), 0.85)))
    ex_in = w_elec_kw + ex_co2_kw + w_comp_dist_kw
    ex_out = prod_kg_hr * (22.4 / 3.6)
    return _pack(
        model="power_to_methanol",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.64,
        capex_proxy_usd=w_elec_kw * 900.0 + prod_kg_hr * 1200.0,
        emissions_proxy_kgco2_hr=(w_elec_kw + w_comp_dist_kw) * grid_ef,
        metrics={
            "methanol_kg_hr": prod_kg_hr,
            "kwh_per_kg_methanol": ex_in / prod_kg_hr,
            "h2_kg_hr": h2_kg_hr,
        },
        components=[
            {
                "id": "water_electrolysis",
                "exergy_destruction_kw": round(max(0.0, w_elec_kw - ex_h2_kw), 3),
            },
            {"id": "co2_capture", "exergy_destruction_kw": round(ex_co2_kw, 3)},
            {
                "id": "synthesis_and_distillation",
                "exergy_destruction_kw": round(
                    max(0.0, ex_h2_kw + w_comp_dist_kw - ex_out), 3
                ),
            },
        ],
    )


def _fischer_tropsch_esaf(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    prod_kg_hr = float(p.get("esaf_output_kg_hr", 500.0))
    eta_elec = float(p.get("electrolyzer_exergy_eff", 0.68))
    co2_ex_mj_kg = float(p.get("co2_capture_exergy_mj_per_kg", 4.5))
    c5_selectivity = float(p.get("c5_plus_selectivity", 0.78))
    heat_int = float(p.get("heat_integration_fraction", 0.55))
    grid_ef = float(p.get("grid_emission_kgco2_kwh", 0.04))
    # Approx 0.43 kg H2 and 3.15 kg CO2 per kg liquid hydrocarbon at 100% selectivity
    h2_kg_hr = prod_kg_hr * (0.43 / max(c5_selectivity, 0.45))
    co2_kg_hr = prod_kg_hr * (3.15 / max(c5_selectivity, 0.45))
    ex_h2_kw = h2_kg_hr * (118.1 / 3.6)
    w_elec_kw = ex_h2_kw / max(eta_elec, 0.25)
    ex_co2_kw = co2_kg_hr * (co2_ex_mj_kg / 3.6)
    ex_rwgs_ft_aux = prod_kg_hr * (1.8 * (1.0 - 0.65 * min(max(heat_int, 0.0), 0.85)))
    ex_in = w_elec_kw + ex_co2_kw + ex_rwgs_ft_aux
    ex_out = prod_kg_hr * (45.2 / 3.6)
    return _pack(
        model="fischer_tropsch_esaf",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.55,
        capex_proxy_usd=w_elec_kw * 950.0 + prod_kg_hr * 3400.0,
        emissions_proxy_kgco2_hr=(w_elec_kw + ex_rwgs_ft_aux) * grid_ef,
        metrics={
            "esaf_kg_hr": prod_kg_hr,
            "kwh_per_kg_esaf": ex_in / prod_kg_hr,
            "c5_plus_selectivity": c5_selectivity,
        },
        components=[
            {
                "id": "water_electrolysis",
                "exergy_destruction_kw": round(max(0.0, w_elec_kw - ex_h2_kw), 3),
            },
            {"id": "co2_capture", "exergy_destruction_kw": round(ex_co2_kw, 3)},
            {
                "id": "rwgs_ft_hydrocracking",
                "exergy_destruction_kw": round(
                    max(0.0, ex_h2_kw + ex_rwgs_ft_aux - ex_out), 3
                ),
            },
        ],
    )


def _green_ammonia(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    prod_kg_hr = float(p.get("ammonia_output_kg_hr", 1000.0))
    eta_elec = float(p.get("electrolyzer_exergy_eff", 0.66))
    hb_comp_kwh_kg = float(p.get("hb_loop_work_kwh_per_kg", 0.70))
    asu_kwh_kg_n2 = float(p.get("asu_work_kwh_per_kg_n2", 0.18))
    grid_ef = float(p.get("grid_emission_kgco2_kwh", 0.04))
    # Stoichiometry: 0.1776 kg H2 + 0.8224 kg N2 -> 1 kg NH3
    h2_kg_hr = prod_kg_hr * 0.180
    n2_kg_hr = prod_kg_hr * 0.825
    ex_h2_kw = h2_kg_hr * (118.1 / 3.6)
    w_elec_kw = ex_h2_kw / max(eta_elec, 0.25)
    w_asu_kw = n2_kg_hr * asu_kwh_kg_n2
    w_hb_kw = prod_kg_hr * hb_comp_kwh_kg
    ex_in = w_elec_kw + w_asu_kw + w_hb_kw
    ex_out = prod_kg_hr * (19.8 / 3.6)
    return _pack(
        model="green_ammonia",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.66,
        capex_proxy_usd=w_elec_kw * 900.0 + prod_kg_hr * 1500.0,
        emissions_proxy_kgco2_hr=ex_in * grid_ef,
        metrics={
            "ammonia_kg_hr": prod_kg_hr,
            "kwh_per_kg_nh3": ex_in / prod_kg_hr,
            "gj_ex_per_t_nh3": (ex_in / prod_kg_hr) * 3.6,
        },
        components=[
            {
                "id": "water_electrolysis",
                "exergy_destruction_kw": round(max(0.0, w_elec_kw - ex_h2_kw), 3),
            },
            {
                "id": "asu_nitrogen_separation",
                "exergy_destruction_kw": round(w_asu_kw, 3),
            },
            {
                "id": "haber_bosch_synthesis_loop",
                "exergy_destruction_kw": round(
                    max(0.0, ex_h2_kw + w_hb_kw - ex_out), 3
                ),
            },
        ],
    )


def _biofuel_hefa(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    feed_kg_hr = float(p.get("lipid_feedstock_kg_hr", 1000.0))
    mass_yield = float(p.get("hydrocarbon_mass_yield", 0.82))
    h2_ratio = float(p.get("h2_kg_per_kg_feed", 0.038))
    heat_int = float(p.get("heat_integration_fraction", 0.50))
    ex_feed_kw = feed_kg_hr * (39.8 / 3.6)
    ex_h2_kw = feed_kg_hr * h2_ratio * (118.1 / 3.6) / 0.68
    ex_util_kw = feed_kg_hr * 0.45 * (1.0 - 0.5 * min(max(heat_int, 0.0), 0.85))
    prod_kg_hr = feed_kg_hr * mass_yield
    ex_in = ex_feed_kw + ex_h2_kw + ex_util_kw
    ex_out = prod_kg_hr * (45.2 / 3.6)
    return _pack(
        model="biofuel_hefa",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.84,
        capex_proxy_usd=feed_kg_hr * 1100.0,
        emissions_proxy_kgco2_hr=ex_util_kw * 0.20 + ex_h2_kw * 0.08,
        metrics={"renewable_diesel_saf_kg_hr": prod_kg_hr, "mass_yield": mass_yield},
        components=[
            {
                "id": "hydrogen_supply",
                "exergy_destruction_kw": round(ex_h2_kw * 0.32, 3),
            },
            {
                "id": "hydrodeoxygenation_isomerization",
                "exergy_destruction_kw": round(
                    max(0.0, ex_in - ex_out - ex_h2_kw * 0.32), 3
                ),
            },
        ],
    )


def _biofuel_ethanol(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    dry_bio_kg_hr = float(p.get("dry_biomass_kg_hr", 2000.0))
    conv_yield = float(p.get("ethanol_mass_yield", 0.26))
    dist_steam_mj_kg = float(p.get("distillation_steam_mj_per_kg_etoh", 9.0))
    lignin_chp_eff = float(p.get("lignin_chp_exergy_eff", 0.28))
    etoh_kg_hr = dry_bio_kg_hr * conv_yield
    ex_bio_kw = dry_bio_kg_hr * (19.5 / 3.6)
    ex_dist_kw = etoh_kg_hr * (dist_steam_mj_kg / 3.6) * 0.30
    ex_lignin_credit_kw = dry_bio_kg_hr * 0.25 * (24.0 / 3.6) * lignin_chp_eff
    ex_out = etoh_kg_hr * (29.5 / 3.6) + max(0.0, ex_lignin_credit_kw - ex_dist_kw)
    ex_ext_util = max(0.0, ex_dist_kw - ex_lignin_credit_kw)
    ex_in = ex_bio_kw + ex_ext_util
    return _pack(
        model="biofuel_ethanol",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.58,
        capex_proxy_usd=dry_bio_kg_hr * 950.0,
        emissions_proxy_kgco2_hr=ex_ext_util * 0.25,
        metrics={
            "ethanol_kg_hr": etoh_kg_hr,
            "distillation_exergy_kw": ex_dist_kw,
            "net_chp_credit_kw": max(0.0, ex_lignin_credit_kw - ex_dist_kw),
        },
        components=[
            {
                "id": "hydrolysis_and_fermentation",
                "exergy_destruction_kw": round(
                    max(0.0, ex_in - ex_out - ex_dist_kw), 3
                ),
            },
            {
                "id": "distillation_and_dehydration",
                "exergy_destruction_kw": round(ex_dist_kw, 3),
            },
        ],
    )


def _biofuel_btl_gasification(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    dry_bio_kg_hr = float(p.get("dry_biomass_kg_hr", 2000.0))
    moisture = min(max(float(p.get("moisture_fraction", 0.15)), 0.02), 0.55)
    cge = float(p.get("gasifier_cold_gas_eff", 0.74))
    ft_eff = float(p.get("synthesis_exergy_eff", 0.62))
    heat_rec = float(p.get("waste_heat_power_recovery_eff", 0.15))
    ex_bio_kw = dry_bio_kg_hr * (19.5 / 3.6)
    moisture_penalty = max(0.65, 1.0 - 0.35 * moisture)
    ex_syngas_kw = ex_bio_kw * cge * moisture_penalty
    ex_fuel_kw = ex_syngas_kw * ft_eff
    ex_chp_kw = max(0.0, (ex_bio_kw - ex_fuel_kw) * heat_rec * 0.45)
    return _pack(
        model="biofuel_btl_gasification",
        domain="synthetic_biofuels",
        ex_in_kw=ex_bio_kw,
        ex_out_kw=ex_fuel_kw + ex_chp_kw,
        best_available_eta2=0.58,
        capex_proxy_usd=dry_bio_kg_hr * 1850.0,
        emissions_proxy_kgco2_hr=dry_bio_kg_hr * 0.05,
        metrics={
            "btl_fuel_kg_hr": ex_fuel_kw / (45.2 / 3.6),
            "effective_cold_gas_eff": cge * moisture_penalty,
        },
        components=[
            {
                "id": "drying_and_gasification",
                "exergy_destruction_kw": round(max(0.0, ex_bio_kw - ex_syngas_kw), 3),
            },
            {
                "id": "syngas_cleanup_and_synthesis",
                "exergy_destruction_kw": round(
                    max(0.0, ex_syngas_kw - ex_fuel_kw - ex_chp_kw), 3
                ),
            },
        ],
    )


def _biomethane_upgrading(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    raw_nm3_hr = float(p.get("raw_biogas_nm3_hr", 500.0))
    ch4_frac = min(max(float(p.get("raw_ch4_mole_fraction", 0.60)), 0.35), 0.80)
    slip = min(max(float(p.get("methane_slip_fraction", 0.01)), 0.0), 0.10)
    upgrade_kwh_nm3 = float(p.get("upgrading_power_kwh_per_nm3", 0.25))
    # Exact ideal binary Gibbs separation work floor for CH4/CO2 at T0
    kmol_hr = raw_nm3_hr / 22.414
    w_sep_min_kw = (
        -kmol_hr
        * 1000.0
        * _R_GAS
        * t0_k
        * (ch4_frac * math.log(ch4_frac) + (1.0 - ch4_frac) * math.log(1.0 - ch4_frac))
        / 3.6e6
    )
    ch4_kg_hr = raw_nm3_hr * ch4_frac * 0.716
    ex_raw_kw = ch4_kg_hr * (51.8 / 3.6)
    w_upg_kw = raw_nm3_hr * upgrade_kwh_nm3
    ex_prod_kw = ex_raw_kw * (1.0 - slip)
    ex_in = ex_raw_kw + w_upg_kw
    return _pack(
        model="biomethane_upgrading",
        domain="synthetic_biofuels",
        ex_in_kw=ex_in,
        ex_out_kw=ex_prod_kw,
        best_available_eta2=0.96,
        capex_proxy_usd=raw_nm3_hr * 2400.0,
        emissions_proxy_kgco2_hr=ch4_kg_hr * slip * 28.0 + w_upg_kw * 0.25,
        metrics={
            "biomethane_kg_hr": ch4_kg_hr * (1.0 - slip),
            "gibbs_min_separation_kw": w_sep_min_kw,
            "separation_second_law_eff": min(1.0, w_sep_min_kw / max(w_upg_kw, 1e-6)),
        },
        components=[
            {
                "id": "co2_ch4_separation_irreversibility",
                "exergy_destruction_kw": round(max(0.0, w_upg_kw - w_sep_min_kw), 3),
            },
            {
                "id": "methane_slip_loss",
                "exergy_destruction_kw": round(ex_raw_kw * slip, 3),
            },
        ],
    )


FUEL_SYSTEM_MODELS: dict[
    str,
    tuple[
        str,
        str,
        dict[str, float],
        Callable[[Mapping[str, float], float], dict[str, Any]],
    ],
] = {
    "power_to_methanol": (
        "synthetic_biofuels",
        "Power-to-Methanol (electrolysis + CO2 hydrogenation)",
        {
            "methanol_output_kg_hr": 1000.0,
            "electrolyzer_exergy_eff": 0.66,
            "co2_capture_exergy_mj_per_kg": 2.2,
            "heat_integration_fraction": 0.50,
        },
        _power_to_methanol,
    ),
    "fischer_tropsch_esaf": (
        "synthetic_biofuels",
        "Fischer-Tropsch e-SAF / e-diesel (PtL)",
        {
            "esaf_output_kg_hr": 500.0,
            "electrolyzer_exergy_eff": 0.68,
            "co2_capture_exergy_mj_per_kg": 4.5,
            "c5_plus_selectivity": 0.78,
            "heat_integration_fraction": 0.55,
        },
        _fischer_tropsch_esaf,
    ),
    "green_ammonia": (
        "synthetic_biofuels",
        "Green Ammonia (electrolysis + ASU + Haber-Bosch)",
        {
            "ammonia_output_kg_hr": 1000.0,
            "electrolyzer_exergy_eff": 0.66,
            "hb_loop_work_kwh_per_kg": 0.70,
            "asu_work_kwh_per_kg_n2": 0.18,
        },
        _green_ammonia,
    ),
    "biofuel_hefa": (
        "synthetic_biofuels",
        "HEFA renewable diesel / SAF from waste lipids",
        {
            "lipid_feedstock_kg_hr": 1000.0,
            "hydrocarbon_mass_yield": 0.82,
            "h2_kg_per_kg_feed": 0.038,
            "heat_integration_fraction": 0.50,
        },
        _biofuel_hefa,
    ),
    "biofuel_ethanol": (
        "synthetic_biofuels",
        "Lignocellulosic bioethanol with lignin CHP",
        {
            "dry_biomass_kg_hr": 2000.0,
            "ethanol_mass_yield": 0.26,
            "distillation_steam_mj_per_kg_etoh": 9.0,
            "lignin_chp_exergy_eff": 0.28,
        },
        _biofuel_ethanol,
    ),
    "biofuel_btl_gasification": (
        "synthetic_biofuels",
        "Biomass-to-Liquid (gasification + FT synthesis)",
        {
            "dry_biomass_kg_hr": 2000.0,
            "moisture_fraction": 0.15,
            "gasifier_cold_gas_eff": 0.74,
            "synthesis_exergy_eff": 0.62,
        },
        _biofuel_btl_gasification,
    ),
    "biomethane_upgrading": (
        "synthetic_biofuels",
        "Anaerobic biogas upgrading to biomethane vs Gibbs floor",
        {
            "raw_biogas_nm3_hr": 500.0,
            "raw_ch4_mole_fraction": 0.60,
            "methane_slip_fraction": 0.01,
            "upgrading_power_kwh_per_nm3": 0.25,
        },
        _biomethane_upgrading,
    ),
}
