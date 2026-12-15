"""Deterministic industrial material-waste & byproduct valorization engine.

Evaluates turning industrial waste or process byproducts into recipient
feedstocks across Second-Law exergy, entropy, moisture/drying, transport
break-even radius, emissions, and net economics. Works with both the curated
18-pathway industrial catalog AND arbitrary chemical formulas / live PubChem or
OPTIMADE-resolved compounds.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from .szargut_elements import analyze_chemical_formula

_KELVIN_OFFSET = 273.15
_MJ_PER_MWH = 3600.0
_WATER_LATENT_MJ_PER_KG = 2.26
_DEFAULT_DRYER_EXERGY_FX = 0.25  # ~120 C drying heat Carnot factor at T0 = 20 C
# Heavy-duty freight exergy & cost factors (MWh_ex per tonne-km, USD per tonne-km)
_TRANSPORT_FACTORS: dict[str, tuple[float, float, float]] = {
    "truck": (0.00035, 0.12, 0.000095),  # (MWh_ex/t-km, USD/t-km, tCO2e/t-km)
    "rail": (0.00009, 0.04, 0.000025),
    "barge": (0.00006, 0.025, 0.000018),
    "pipeline": (0.00003, 0.015, 0.000008),
}


@dataclass(frozen=True)
class ByproductPathway:
    """Curated F1 screening profile for an industrial waste -> feedstock route."""

    id: str
    family: str
    waste_name: str
    donor_sector: str
    recipient_application: str
    representative_formula: str
    default_moisture_frac: float
    waste_chem_exergy_mwh_per_t: float
    upgrading_exergy_mwh_per_t: float
    displaced_virgin_exergy_mwh_per_t: float
    avoided_disposal_exergy_mwh_per_t: float
    displaced_co2_t_per_t: float
    displaced_feedstock_usd_per_t: float
    upgrading_cost_usd_per_t: float
    avoided_tipping_fee_usd_per_t: float
    mass_yield_ratio: float
    source_note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


BYPRODUCT_CATALOG: tuple[ByproductPathway, ...] = (
    # Mineral & Metallurgical
    ByproductPathway(
        "ggbfs_slag_cement",
        "mineral_metallurgical",
        "Blast-furnace slag (GGBFS)",
        "iron_and_steel",
        "Portland clinker substitution (SCM)",
        "Ca2Al2SiO7",
        0.08,
        0.22,
        0.14,
        1.35,
        0.03,
        0.78,
        85.0,
        28.0,
        30.0,
        0.92,
        "USGS/IEA Cement Roadmap F1 screening",
    ),
    ByproductPathway(
        "coal_fly_ash_geopolymer",
        "mineral_metallurgical",
        "Coal fly ash (Class F)",
        "coal_power",
        "Supplementary cementitious / geopolymer binder",
        "Al2Si2O7",
        0.05,
        0.15,
        0.18,
        1.15,
        0.04,
        0.65,
        70.0,
        32.0,
        35.0,
        0.90,
        "EPA/USGS fly ash utilization F1 screening",
    ),
    ByproductPathway(
        "steel_bof_slag_aggregate",
        "mineral_metallurgical",
        "Steel BOF/EAF slag",
        "steelmaking",
        "Carbonated construction aggregate / road base",
        "Ca2SiO4",
        0.04,
        0.20,
        0.08,
        0.32,
        0.03,
        0.14,
        24.0,
        12.0,
        25.0,
        0.95,
        "USGS slag & mineral carbonation F1 screening",
    ),
    ByproductPathway(
        "red_mud_iron_alumina",
        "mineral_metallurgical",
        "Bauxite residue (red mud)",
        "alumina_refining",
        "Iron/alumina recovery & cementitious brick",
        "Fe2O3",
        0.30,
        0.18,
        0.55,
        1.10,
        0.08,
        0.42,
        65.0,
        52.0,
        45.0,
        0.65,
        "IAI bauxite residue valorization F1 screening",
    ),
    ByproductPathway(
        "fgd_phosphogypsum_wallboard",
        "mineral_metallurgical",
        "FGD / phosphogypsum",
        "power_and_fertilizer",
        "Gypsum wallboard & cement retarder",
        "CaSO4",
        0.12,
        0.06,
        0.12,
        0.48,
        0.03,
        0.18,
        36.0,
        18.0,
        28.0,
        0.88,
        "USGS gypsum & EPA FGD F1 screening",
    ),
    # Chemical & Industrial Process
    ByproductPathway(
        "chlor_alkali_h2_ammonia",
        "chemical_industrial",
        "Chlor-alkali byproduct H2",
        "chlor_alkali",
        "Clean H2 feedstock for ammonia / hydrotreating",
        "H2",
        0.0,
        32.8,
        1.8,
        46.5,
        0.2,
        9.5,
        2200.0,
        350.0,
        0.0,
        0.96,
        "DOE H2A / Szargut chemical exergy F1 screening",
    ),
    ByproductPathway(
        "point_source_co2_emethanol",
        "chemical_industrial",
        "Industrial point-source CO2",
        "fermentation_cement_ammonia",
        "e-Methanol / mineralization feedstock",
        "CO2",
        0.02,
        0.125,
        0.35,
        1.45,
        0.05,
        0.72,
        95.0,
        55.0,
        0.0,
        0.95,
        "IEA CCUS point-source capture vs DAC F1 screening",
    ),
    ByproductPathway(
        "crude_glycerol_pg",
        "chemical_industrial",
        "Crude glycerol (biodiesel byproduct)",
        "biodiesel_refining",
        "Propylene glycol / renewable chemical upgrading",
        "C3H8O3",
        0.15,
        5.15,
        1.25,
        8.40,
        0.08,
        1.85,
        620.0,
        290.0,
        55.0,
        0.78,
        "NREL biodiesel glycerol upgrading F1 screening",
    ),
    ByproductPathway(
        "spent_pickle_liquor_coagulant",
        "chemical_industrial",
        "Spent steel pickle liquor (FeCl2)",
        "steel_finishing",
        "Wastewater ferric/ferrous coagulant & acid recovery",
        "FeCl2",
        0.65,
        0.45,
        0.30,
        1.20,
        0.12,
        0.55,
        145.0,
        68.0,
        110.0,
        0.80,
        "EPA metal-finishing acid regeneration F1 screening",
    ),
    ByproductPathway(
        "desal_brine_mg_caustic",
        "chemical_industrial",
        "Desalination / geothermal brine",
        "desalination_geothermal",
        "Mg(OH)2, NaOH/HCl & Li recovery",
        "MgCl2",
        0.85,
        0.12,
        0.65,
        1.40,
        0.05,
        0.48,
        180.0,
        115.0,
        20.0,
        0.15,
        "MIT/NREL brine mining F1 screening",
    ),
    # Bio-Process, Organic & Polymer
    ByproductPathway(
        "kraft_black_liquor_lignin",
        "bio_organic_polymer",
        "Kraft black liquor / lignin",
        "pulp_and_paper",
        "Bio-aromatics / carbon-fiber precursor / CHP",
        "C9H10O3",
        0.30,
        4.30,
        0.95,
        7.20,
        0.05,
        1.60,
        480.0,
        210.0,
        25.0,
        0.70,
        "NREL/IEA Bioenergy lignin valorization F1 screening",
    ),
    ByproductPathway(
        "uco_hefa_saf",
        "bio_organic_polymer",
        "Used cooking oil (UCO) & tallow",
        "food_service_rendering",
        "HEFA sustainable aviation fuel / renewable diesel",
        "C57H104O6",
        0.03,
        11.1,
        1.60,
        12.6,
        0.06,
        2.55,
        1150.0,
        420.0,
        40.0,
        0.85,
        "ICAO CORSIA / GREET UCO-HEFA F1 screening",
    ),
    ByproductPathway(
        "rice_husk_ash_biogenic_silica",
        "bio_organic_polymer",
        "Rice husk ash (biogenic SiO2)",
        "grain_milling_biopower",
        "Precipitated silica for tires / battery anode",
        "SiO2",
        0.04,
        0.08,
        0.55,
        2.80,
        0.04,
        1.10,
        420.0,
        145.0,
        30.0,
        0.85,
        "Biogenic silica literature F1 screening",
    ),
    ByproductPathway(
        "brewery_spent_grain_biogas",
        "bio_organic_polymer",
        "Brewery / food spent grain",
        "food_and_beverage",
        "Anaerobic digestion biomethane + protein feed",
        "C6H10O5",
        0.72,
        1.35,
        0.22,
        1.65,
        0.08,
        0.48,
        115.0,
        48.0,
        65.0,
        0.60,
        "EPA AgSTAR / food-waste AD F1 screening",
    ),
    ByproductPathway(
        "post_consumer_pet_glycolysis",
        "bio_organic_polymer",
        "Post-consumer PET waste",
        "municipal_packaging",
        "Chemical glycolysis / bottle-to-bottle rPET",
        "C10H8O4",
        0.03,
        6.40,
        1.90,
        10.8,
        0.07,
        1.95,
        980.0,
        460.0,
        75.0,
        0.88,
        "NREL BOTTLE PET recycling F1 screening",
    ),
    # Clean-Tech End-of-Life
    ByproductPathway(
        "eol_pv_module_recovery",
        "cleantech_eol",
        "End-of-life silicon PV modules",
        "solar_pv",
        "Glass, Al frame, Cu, Ag & Si kerf recovery",
        "Si",
        0.0,
        2.20,
        0.85,
        5.10,
        0.08,
        1.35,
        420.0,
        230.0,
        85.0,
        0.85,
        "IEA PVPS Task 12 EoL PV F1 screening",
    ),
    ByproductPathway(
        "wind_blade_gfrp_coprocessing",
        "cleantech_eol",
        "Decommissioned wind blade (GFRP)",
        "wind_power",
        "Cement kiln mineral + fuel co-processing",
        "SiO2",
        0.02,
        2.80,
        0.35,
        2.60,
        0.06,
        0.72,
        140.0,
        95.0,
        140.0,
        0.90,
        "NREL/ETIPWind blade co-processing F1 screening",
    ),
    ByproductPathway(
        "spent_pgm_catalyst_recovery",
        "cleantech_eol",
        "Spent automotive / hydrotreating catalyst",
        "refining_and_automotive",
        "Pt/Pd/Rh/Mo/Ni hydrometallurgical recovery",
        "Pt",
        0.02,
        0.40,
        1.80,
        18.5,
        0.15,
        4.80,
        3200.0,
        850.0,
        220.0,
        0.92,
        "USGS PGM recycling F1 screening",
    ),
)

_BYPRODUCT_BY_ID: dict[str, ByproductPathway] = {p.id: p for p in BYPRODUCT_CATALOG}


def list_byproduct_catalog(family: str | None = None) -> list[dict[str, Any]]:
    """List curated industrial material-waste & byproduct valorization pathways."""
    if not family:
        return [p.to_dict() for p in BYPRODUCT_CATALOG]
    fam = family.strip().lower()
    return [p.to_dict() for p in BYPRODUCT_CATALOG if p.family == fam]


def screen_byproduct_valorization(
    *,
    pathway_id: str | None = None,
    mass_tonnes: float = 1000.0,
    formula: str | None = None,
    waste_name: str | None = None,
    moisture_fraction: float | None = None,
    dry_before_use: bool = False,
    transport_distance_km: float = 50.0,
    transport_mode: str = "truck",
    transport_exergy_mwh_ex_per_t_km: float | None = None,
    transport_cost_usd_per_t_km: float | None = None,
    transport_emissions_tco2e_per_t_km: float | None = None,
    upgrading_exergy_mwh_per_t: float | None = None,
    displaced_virgin_exergy_mwh_per_t: float | None = None,
    avoided_disposal_exergy_mwh_per_t: float | None = None,
    displaced_co2_t_per_t: float | None = None,
    displaced_feedstock_usd_per_t: float | None = None,
    upgrading_cost_usd_per_t: float | None = None,
    avoided_tipping_fee_usd_per_t: float | None = None,
    ambient_temp_c: float = 20.0,
) -> dict[str, Any]:
    """Screen counterfactual exergy leverage, transport break-even, emissions and net value."""
    mass = float(mass_tonnes)
    if mass <= 0.0 or not math.isfinite(mass):
        raise ValueError("mass_tonnes must be > 0.")
    dist_km = max(0.0, float(transport_distance_km))
    tmode = transport_mode.strip().lower()
    if tmode not in _TRANSPORT_FACTORS:
        raise ValueError(f"transport_mode must be one of {sorted(_TRANSPORT_FACTORS)}.")
    supplied_rates = (
        transport_exergy_mwh_ex_per_t_km,
        transport_cost_usd_per_t_km,
        transport_emissions_tco2e_per_t_km,
    )
    use_supplied_rates = any(rate is not None for rate in supplied_rates)
    if use_supplied_rates:
        if any(
            rate is None
            or isinstance(rate, bool)
            or not isinstance(rate, (int, float))
            or not math.isfinite(rate)
            or rate < 0
            for rate in supplied_rates
        ):
            raise ValueError(
                "Supply all three transport rates as finite, nonnegative numbers."
            )
        tr_ex_per_tkm, tr_usd_per_tkm, tr_co2_per_tkm = supplied_rates
    else:
        tr_ex_per_tkm, tr_usd_per_tkm, tr_co2_per_tkm = _TRANSPORT_FACTORS[tmode]

    preset = _BYPRODUCT_BY_ID.get(pathway_id.strip().lower()) if pathway_id else None
    if pathway_id and preset is None:
        raise ValueError(
            f"Unknown pathway_id {pathway_id!r}; call inspect_catalog(kind='byproducts') to list presets."
        )

    eff_formula = formula or (preset.representative_formula if preset else None)
    formula_thermo = (
        analyze_chemical_formula(eff_formula, ambient_temp_c=ambient_temp_c)
        if eff_formula
        else None
    )

    moist = (
        float(moisture_fraction)
        if moisture_fraction is not None
        else (preset.default_moisture_frac if preset else 0.0)
    )
    if not 0.0 <= moist < 1.0:
        raise ValueError("moisture_fraction must be in [0, 1).")

    chem_ex = (
        preset.waste_chem_exergy_mwh_per_t
        if (preset and formula is None)
        else (
            formula_thermo["standard_chemical_exergy_mwh_ex_per_t"] * (1.0 - moist)
            if formula_thermo
            else 0.0
        )
    )
    upg_ex = (
        float(upgrading_exergy_mwh_per_t)
        if upgrading_exergy_mwh_per_t is not None
        else (preset.upgrading_exergy_mwh_per_t if preset else max(0.1, 0.25 * chem_ex))
    )
    disp_ex = (
        float(displaced_virgin_exergy_mwh_per_t)
        if displaced_virgin_exergy_mwh_per_t is not None
        else (preset.displaced_virgin_exergy_mwh_per_t if preset else chem_ex)
    )
    avoid_disp_ex = (
        float(avoided_disposal_exergy_mwh_per_t)
        if avoided_disposal_exergy_mwh_per_t is not None
        else (preset.avoided_disposal_exergy_mwh_per_t if preset else 0.03)
    )

    # Thermal drying exergy penalty if wet stream must be dried before valorization
    drying_ex = (
        (moist * 1000.0 * _WATER_LATENT_MJ_PER_KG / _MJ_PER_MWH)
        * _DEFAULT_DRYER_EXERGY_FX
        if dry_before_use and moist > 0.0
        else 0.0
    )
    transport_ex = dist_km * tr_ex_per_tkm
    pre_transport_net_ex = (disp_ex + avoid_disp_ex) - (upg_ex + drying_ex)
    net_ex_per_t = pre_transport_net_ex - transport_ex
    breakeven_km = (
        max(0.0, pre_transport_net_ex / tr_ex_per_tkm) if tr_ex_per_tkm > 0.0 else None
    )

    total_net_ex = net_ex_per_t * mass
    t0_k = float(ambient_temp_c) + _KELVIN_OFFSET
    entropy_avoided_mj_k = total_net_ex * _MJ_PER_MWH / t0_k
    total_input_ex = max(1e-9, chem_ex + upg_ex + drying_ex + transport_ex)
    leverage = round(disp_ex / total_input_ex, 4)

    disp_co2 = (
        float(displaced_co2_t_per_t)
        if displaced_co2_t_per_t is not None
        else (preset.displaced_co2_t_per_t if preset else 0.0)
    )
    net_co2_per_t = disp_co2 - dist_km * tr_co2_per_tkm

    val_usd = (
        float(displaced_feedstock_usd_per_t)
        if displaced_feedstock_usd_per_t is not None
        else (preset.displaced_feedstock_usd_per_t if preset else 0.0)
    )
    upg_usd = (
        float(upgrading_cost_usd_per_t)
        if upgrading_cost_usd_per_t is not None
        else (preset.upgrading_cost_usd_per_t if preset else 0.0)
    )
    tip_usd = (
        float(avoided_tipping_fee_usd_per_t)
        if avoided_tipping_fee_usd_per_t is not None
        else (preset.avoided_tipping_fee_usd_per_t if preset else 0.0)
    )
    transport_usd = dist_km * tr_usd_per_tkm
    net_usd_per_t = (val_usd + tip_usd) - (upg_usd + transport_usd)

    return {
        "schema_version": "1.0",
        "ok": True,
        "mode": "byproduct",
        "pathway_id": preset.id if preset else "custom_byproduct",
        "waste_name": waste_name
        or (preset.waste_name if preset else (eff_formula or "custom_waste")),
        "family": preset.family if preset else "custom",
        "recipient_application": preset.recipient_application
        if preset
        else "custom_feedstock",
        "formula": eff_formula,
        "mass_tonnes": mass,
        "moisture_fraction": round(moist, 4),
        "ambient_temp_c": float(ambient_temp_c),
        "transport_mode": tmode,
        "transport_distance_km": dist_km,
        "waste_chemical_exergy_mwh_ex_per_t": round(chem_ex, 4),
        "upgrading_exergy_mwh_ex_per_t": round(upg_ex, 4),
        "drying_exergy_mwh_ex_per_t": round(drying_ex, 4),
        "transport_exergy_mwh_ex_per_t": round(transport_ex, 5),
        "displaced_virgin_exergy_mwh_ex_per_t": round(disp_ex, 4),
        "avoided_disposal_exergy_mwh_ex_per_t": round(avoid_disp_ex, 4),
        "net_exergy_saved_mwh_ex_per_t": round(net_ex_per_t, 4),
        "total_exergy_saved_mwh_ex": round(total_net_ex, 3),
        "entropy_avoided_mj_per_k": round(entropy_avoided_mj_k, 2),
        "counterfactual_exergy_leverage_ratio": leverage,
        "valorization_exergy_efficiency": leverage,
        "transport_exergy_breakeven_km": round(breakeven_km, 1)
        if breakeven_km is not None
        else None,
        "thermodynamically_favorable": net_ex_per_t > 0.0,
        "net_emissions_avoided_tco2e_per_t": round(net_co2_per_t, 4),
        "total_emissions_avoided_tco2e": round(net_co2_per_t * mass, 2),
        "net_economic_value_usd_per_t": round(net_usd_per_t, 2),
        "total_net_economic_value_usd": round(net_usd_per_t * mass, 2),
        "formula_thermodynamics": formula_thermo,
        "fidelity_tier": "F1",
        "warnings": [
            "valorization_exergy_efficiency is deprecated; use counterfactual_exergy_leverage_ratio. "
            "This compares displaced virgin-production exergy with local input exergy, "
            "can exceed 1, and is not a Second-Law efficiency.",
            *(
                [
                    "Used caller-supplied transport rates: "
                    f"{tr_ex_per_tkm:.8g} MWh_ex/t-km, {tr_usd_per_tkm:.8g} USD/t-km, "
                    f"{tr_co2_per_tkm:.8g} tCO2e/t-km."
                ]
                if use_supplied_rates
                else []
            ),
        ],
    }
