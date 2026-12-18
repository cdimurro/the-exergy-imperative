"""Deterministic physics & invariant tests for material design, pinch, and system design."""

from __future__ import annotations

import pytest

from exergy_imperative import (
    ALL_SYSTEM_MODELS,
    ASHBY_OBJECTIVES,
    MATERIAL_CATALOG,
    list_material_catalog,
    list_system_design_models,
    optimize_material_design,
    optimize_system_design,
    optimize_thermal_pinch,
)


def test_material_catalog_and_ashby_selection_constraints():
    assert len(MATERIAL_CATALOG) >= 30
    assert len(list_material_catalog(category="electrochemical")) >= 6
    assert "stiff_beam" in ASHBY_OBJECTIVES

    # Structural stiff-beam selection excluding difficult_recycling removes CFRP/GFRP
    res = optimize_material_design(
        mode="selection",
        objective="stiff_beam",
        category="structural_metal",
        constraints={
            "min_service_temp_c": 150.0,
            "min_yield_strength_mpa": 200.0,
            "exclude_hazard_flags": ["flammable_dust"],
        },
        recycled_content_fraction=0.60,
    )
    assert res["ok"] is True
    assert res["feasible_count"] >= 4
    ids = {row["id"] for row in res["ranked_candidates"]}
    assert "mg_az31b" not in ids
    assert "al_6061_t6" in ids
    assert res["pareto_frontier_ids"]

    # Battery cathode selection rejecting cobalt thermal-runaway hazard leaves LFP & Na-ion
    cathodes = optimize_material_design(
        mode="selection",
        objective="specific_energy_electrode",
        category="electrochemical",
        constraints={"exclude_hazard_flags": ["critical_cobalt_thermal_runaway"]},
    )
    cathode_ids = [r["id"] for r in cathodes["ranked_candidates"]]
    assert "nmc811_cathode" not in cathode_ids
    assert "lfp_cathode" in cathode_ids
    assert "na_ion_cathode" in cathode_ids


def test_material_composite_bounds_and_electronics_thermal_stack():
    comp = optimize_material_design(
        mode="composite",
        matrix={"material_id": "al_6061_t6"},
        reinforcement={"material_id": "sic_4h"},
        volume_fractions=[0.0, 0.25, 0.5, 1.0],
        halpin_tsai_xi=2.0,
    )
    assert comp["ok"] is True
    for pt in comp["sweep"]:
        assert pt["modulus_reuss_gpa"] <= pt["modulus_halpin_tsai_gpa"] + 1e-6
        assert pt["modulus_halpin_tsai_gpa"] <= pt["modulus_voigt_gpa"] + 1e-6
        assert pt["thermal_k_reuss_w_mk"] <= pt["thermal_k_halpin_tsai_w_mk"] + 1e-6
        assert pt["thermal_k_halpin_tsai_w_mk"] <= pt["thermal_k_voigt_w_mk"] + 1e-6

    # SiC die -> graphite TIM -> AlN substrate -> Cu spreader thermal stack
    stack = optimize_material_design(
        mode="thermal_stack",
        layers=[
            {"material_id": "sic_4h", "thickness_m": 0.0005, "name": "die"},
            {"material_id": "graphite_tim", "thickness_m": 0.0002, "name": "tim"},
            {"material_id": "aln_ceramic", "thickness_m": 0.001, "name": "substrate"},
            {"material_id": "cu_c11000", "thickness_m": 0.003, "name": "spreader"},
        ],
        heat_load_w=250.0,
        area_m2=0.0025,
        ambient_temp_c=25.0,
        convection_h_w_m2k=2500.0,
        max_hot_temp_c=150.0,
    )
    assert stack["ok"] is True
    assert stack["within_temp_limit"] is True
    assert stack["hot_face_temp_c"] > 25.0
    assert stack["total_exergy_destruction_w"] > 0.0
    assert all(layer["exergy_destruction_w"] > 0.0 for layer in stack["layers"])


def test_thermal_pinch_exact_textbook_four_stream_benchmark():
    # Classic Linnhoff 4-stream problem (delta_T_min = 10 C):
    # H1: 170 -> 60 C, CP = 3 kW/K (330 kW); H2: 150 -> 30 C, CP = 1.5 kW/K (180 kW)
    # C1: 20 -> 135 C, CP = 2 kW/K (230 kW); C2: 80 -> 140 C, CP = 4 kW/K (240 kW)
    # Exact analytical solution: Q_H_min = 20 kW, Q_C_min = 60 kW, Pinch shifted = 85 C (90/80 C)
    streams = [
        {"name": "H1", "t_in_c": 170.0, "t_out_c": 60.0, "cp_kw_per_k": 3.0},
        {"name": "H2", "t_in_c": 150.0, "t_out_c": 30.0, "cp_kw_per_k": 1.5},
        {"name": "C1", "t_in_c": 20.0, "t_out_c": 135.0, "cp_kw_per_k": 2.0},
        {"name": "C2", "t_in_c": 80.0, "t_out_c": 140.0, "cp_kw_per_k": 4.0},
    ]
    res = optimize_thermal_pinch(
        streams,
        delta_t_min_c=10.0,
        delta_t_min_sweep_c=[5.0, 10.0, 20.0],
    )
    assert res["ok"] is True
    assert res["q_hot_utility_min_kw"] == pytest.approx(20.0, abs=1e-4)
    assert res["q_cold_utility_min_kw"] == pytest.approx(60.0, abs=1e-4)
    assert res["pinch_temp_shifted_c"] == pytest.approx(85.0, abs=1e-4)
    assert res["pinch_hot_temp_c"] == pytest.approx(90.0, abs=1e-4)
    assert res["pinch_cold_temp_c"] == pytest.approx(80.0, abs=1e-4)
    assert res["q_heat_recovery_max_kw"] == pytest.approx(450.0, abs=1e-4)
    assert res["exergy_destruction_kw"] > 0.0
    assert res["across_pinch_heat_pump"]["recommended"] is True

    sweep = res["delta_t_min_sweep"]
    assert len(sweep) == 3
    assert (
        sweep[0]["q_hot_utility_min_kw"]
        <= sweep[1]["q_hot_utility_min_kw"]
        <= sweep[2]["q_hot_utility_min_kw"]
    )


@pytest.mark.parametrize("model_name", sorted(ALL_SYSTEM_MODELS.keys()))
def test_all_18_system_design_models_satisfy_second_law_invariants(model_name: str):
    res = optimize_system_design(mode="parametric", model=model_name)
    assert res["ok"] is True
    base = res["baseline"]
    assert 0.0 <= base["exergetic_efficiency"] <= 1.0
    assert base["exergy_in_kw"] == pytest.approx(
        base["exergy_out_kw"] + base["exergy_destruction_kw"], rel=1e-3, abs=1e-2
    )
    assert base["exergy_destruction_kw"] == pytest.approx(
        base["unavoidable_destruction_kw"] + base["avoidable_destruction_kw"],
        rel=1e-3,
        abs=1e-2,
    )
    assert res["sensitivities"]


def test_system_design_parametric_sweeps_and_flowsheet_diagnose():
    assert len(list_system_design_models(domain="synthetic_biofuels")) == 9
    assert len(list_system_design_models(domain="electrochemical_electronics")) == 4
    assert len(list_system_design_models(domain="industrial_thermal_power")) == 8

    # Multistage compressor: 3 stages must beat 1 stage in Second-Law efficiency
    comp = optimize_system_design(
        mode="parametric",
        model="multistage_compressor",
        param_grid={"stages": [1, 2, 3], "isentropic_eff": [0.75, 0.85]},
        constraints={"max_max_discharge_temp_c": 220.0},
    )
    assert comp["ok"] is True
    assert comp["best_efficiency_design"]["params"]["stages"] == 3
    assert comp["best_efficiency_design"]["params"]["isentropic_eff"] == 0.85

    # Synthetic fuel sweep: higher electrolyzer efficiency & heat integration improve e-SAF
    esaf = optimize_system_design(
        mode="parametric",
        model="fischer_tropsch_esaf",
        param_grid={
            "electrolyzer_exergy_eff": [0.62, 0.74],
            "heat_integration_fraction": [0.30, 0.75],
        },
    )
    assert esaf["ok"] is True
    assert esaf["best_efficiency_design"]["params"]["electrolyzer_exergy_eff"] == 0.74
    assert esaf["best_efficiency_design"]["params"]["heat_integration_fraction"] == 0.75
    assert esaf["pareto_frontier_count"] >= 1

    # Connected flowsheet Tsatsaronis / Van Gool bottleneck diagnosis
    diag = optimize_system_design(
        mode="diagnose",
        components=[
            {
                "id": "boiler",
                "exergy_in": 1000.0,
                "exergy_product": 420.0,
                "exergy_loss": 80.0,
                "best_available_efficiency": 0.65,
            },
            {
                "id": "turbine",
                "exergy_in": 420.0,
                "exergy_product": 355.0,
                "exergy_loss": 10.0,
                "best_available_efficiency": 0.90,
            },
        ],
    )
    assert diag["ok"] is True
    assert diag["top_bottleneck_id"] == "boiler"
    assert (
        diag["ranked_components"][0]["avoidable_destruction"]
        > diag["ranked_components"][1]["avoidable_destruction"]
    )
