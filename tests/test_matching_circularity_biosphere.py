import json
import math

import pytest

import exergy_imperative as xi
from exergy_imperative.biosphere import (
    assess_biosphere_impact,
    screen_restoration_option,
)
from exergy_imperative.circularity import (
    screen_material_circularity,
    separation_work_mwh_ex_per_t,
)
from exergy_imperative.formulas import (
    UNIVERSAL_GAS_CONSTANT,
    thermal_exergy_factor,
)
from exergy_imperative.interop import (
    from_exergy_ledger_biosphere,
    from_exergy_ledger_material,
)
from exergy_imperative.matching import (
    SupplyCandidate,
    optimize_exergy_matching,
)
from exergy_imperative.mcp_server import create_mcp_server

T0_K = 293.15


# --- Exergy Matching -------------------------------------------------------


def test_matching_ranks_by_lowest_destroyed_exergy_and_reports_exact_avoided():
    plan = optimize_exergy_matching(1_000.0, 120.0)
    destroyed = [option.exergy_destroyed_mwh for option in plan.options]
    assert destroyed == sorted(destroyed)
    assert plan.best_option_name == plan.options[0].name
    assert plan.baseline_name == plan.options[-1].name
    baseline = plan.options[-1]
    assert baseline.exergy_destruction_avoided_mwh == pytest.approx(0.0)
    assert baseline.entropy_avoided_mj_per_k == pytest.approx(0.0)
    best = plan.options[0]
    assert best.exergy_destruction_avoided_mwh == pytest.approx(
        baseline.exergy_destroyed_mwh - best.exergy_destroyed_mwh
    )
    assert best.entropy_avoided_mj_per_k == pytest.approx(
        baseline.entropy_generated_mj_per_k - best.entropy_generated_mj_per_k
    )
    assert plan.demand_fx == pytest.approx(thermal_exergy_factor(393.15, T0_K))


def test_matching_gouy_stodola_identity_and_first_law_balance():
    plan = optimize_exergy_matching(500.0, 90.0, ambient_temp_c=20.0)
    for option in plan.options:
        assert option.entropy_generated_mj_per_k == pytest.approx(
            option.exergy_destroyed_mwh * 3600.0 / T0_K
        )
        assert option.exergy_destroyed_mwh == pytest.approx(
            option.source_exergy_mwh - option.demand_exergy_mwh
        )
        assert option.demand_exergy_mwh == pytest.approx(500.0 * plan.demand_fx)


def test_matching_sensible_heat_demand_uses_log_mean_factor():
    plan = optimize_exergy_matching(1_000.0, 90.0, return_temp_c=60.0)
    expected = 1 - T0_K * math.log(363.15 / 333.15) / (363.15 - 333.15)
    assert plan.demand_fx == pytest.approx(expected)


def test_matching_rejects_impossible_cop():
    with pytest.raises(ValueError, match="violates the Second Law"):
        optimize_exergy_matching(
            100.0,
            80.0,
            [SupplyCandidate("hp", "electricity", 1.0, cop=50.0)],
        )


def test_matching_heat_pump_beats_boiler_on_entropy_at_low_lift():
    plan = optimize_exergy_matching(
        100.0,
        60.0,
        [
            SupplyCandidate(
                "boiler",
                "natural-gas",
                1.04,
                first_law_efficiency=0.85,
            ),
            SupplyCandidate("heat-pump", "electricity", 1.0, cop=4.0),
        ],
        baseline_name="boiler",
    )
    heat_pump = next(o for o in plan.options if o.name == "heat-pump")
    boiler = next(o for o in plan.options if o.name == "boiler")
    assert heat_pump.entropy_generated_mj_per_k < boiler.entropy_generated_mj_per_k
    assert heat_pump.entropy_avoided_mj_per_k == pytest.approx(
        boiler.entropy_generated_mj_per_k - heat_pump.entropy_generated_mj_per_k
    )
    assert plan.best_option_name == "heat-pump"


def test_matching_emissions_and_cost_stay_separate_columns():
    plan = optimize_exergy_matching(
        100.0,
        80.0,
        [
            SupplyCandidate(
                "gas",
                "natural-gas",
                1.04,
                first_law_efficiency=0.9,
                emission_factor_tco2e_per_mwh=0.2,
                unit_cost_usd_per_mwh=40.0,
            )
        ],
    )
    option = plan.options[0]
    assert option.emissions_tco2e == pytest.approx(0.2 * 100 / 0.9)
    assert option.annual_cost_usd == pytest.approx(40.0 * 100 / 0.9)


def test_matching_serialization_and_input_validation():
    plan = optimize_exergy_matching(10.0, 80.0)
    payload = plan.as_dict()
    assert json.loads(json.dumps(payload))["best_option_name"] == plan.best_option_name
    assert plan.to_dict() == payload
    assert payload["options"][0] == plan.options[0].as_dict()
    with pytest.raises(ValueError, match="must be nonnegative"):
        optimize_exergy_matching(-1.0, 80.0)
    with pytest.raises(ValueError, match="unique"):
        optimize_exergy_matching(
            1.0,
            80.0,
            [SupplyCandidate("a", "gas", 1.0), SupplyCandidate("a", "gas", 1.0)],
        )
    with pytest.raises(ValueError, match="not one of the supplied candidates"):
        optimize_exergy_matching(1.0, 80.0, baseline_name="missing")


# --- Material circularity --------------------------------------------------


def test_separation_work_matches_exact_ideal_mixing_exergy():
    grade, molar = 22.0, 63.546
    x = grade / 100.0
    target_moles = 1.0e6 / molar
    feed_moles = target_moles / x
    expected_j = (
        -UNIVERSAL_GAS_CONSTANT
        * T0_K
        * feed_moles
        * (x * math.log(x) + (1.0 - x) * math.log(1.0 - x))
    )
    assert separation_work_mwh_ex_per_t(grade, molar) == pytest.approx(
        expected_j / 3.6e9, rel=1e-12
    )


def test_circularity_secondary_grade_reduces_floor_and_saves_exergy():
    result = screen_material_circularity(
        "Cu",
        1_000.0,
        virgin_grade_wt_pct=0.5,
        secondary_grade_wt_pct=22.0,
        molar_mass_g_per_mol=63.546,
    )
    assert result.virgin_min_mwh_ex_per_t > result.secondary_min_mwh_ex_per_t
    assert result.virgin_empirical_mwh_ex_per_t == pytest.approx(
        result.virgin_min_mwh_ex_per_t / 0.10
    )
    assert result.secondary_empirical_mwh_ex_per_t == pytest.approx(
        result.secondary_min_mwh_ex_per_t / 0.25
    )
    assert result.total_exergy_saved_mwh_ex == pytest.approx(
        (result.virgin_empirical_mwh_ex_per_t - result.secondary_empirical_mwh_ex_per_t)
        * 1_000.0
    )
    assert result.entropy_avoided_mj_per_k == pytest.approx(
        result.total_exergy_saved_mwh_ex * 3600.0 / T0_K
    )
    assert result.tailings_avoided_tonnes == pytest.approx(1000.0 * 0.995 / 0.005)
    payload = result.as_dict()
    assert payload["exergy_saved_mwh_ex_per_t"] == pytest.approx(
        result.total_exergy_saved_mwh_ex / 1_000.0
    )
    assert result.to_dict() == payload


def test_circularity_reduction_gibbs_adds_to_both_routes():
    base = screen_material_circularity(
        "Li",
        10.0,
        virgin_grade_wt_pct=0.1,
        secondary_grade_wt_pct=3.5,
        molar_mass_g_per_mol=6.94,
    )
    with_reduction = screen_material_circularity(
        "Li",
        10.0,
        virgin_grade_wt_pct=0.1,
        secondary_grade_wt_pct=3.5,
        molar_mass_g_per_mol=6.94,
        reduction_gibbs_mj_per_kg=30.0,
    )
    assert with_reduction.virgin_min_mwh_ex_per_t == pytest.approx(
        base.virgin_min_mwh_ex_per_t + 30.0 * 1000.0 / 3600.0
    )


def test_circularity_validation():
    with pytest.raises(ValueError, match="material_code"):
        screen_material_circularity(
            " ",
            1.0,
            virgin_grade_wt_pct=1,
            secondary_grade_wt_pct=1,
            molar_mass_g_per_mol=1,
        )
    with pytest.raises(ValueError, match="mass_tonnes"):
        screen_material_circularity(
            "Cu",
            0.0,
            virgin_grade_wt_pct=1,
            secondary_grade_wt_pct=1,
            molar_mass_g_per_mol=1,
        )
    with pytest.raises(ValueError, match="virgin_second_law_eff"):
        screen_material_circularity(
            "Cu",
            1.0,
            virgin_grade_wt_pct=1,
            secondary_grade_wt_pct=1,
            molar_mass_g_per_mol=1,
            virgin_second_law_eff=1.5,
        )


# --- Biosphere -------------------------------------------------------------


def test_biosphere_plume_against_watershed_limit():
    result = assess_biosphere_impact(
        thermal_reject_mwh=50.0,
        reject_temp_c=40.0,
        water_flow_m3_per_s=1.0,
    )
    rise = 50.0 / 4.186
    assert result.plume_delta_t_c == pytest.approx(rise)
    assert result.receiving_water_temp_after_c == pytest.approx(15.0 + rise)
    assert result.thermal_limit_exceeded is True
    assert result.thermal_limit_headroom_c == pytest.approx(25.0 - (15.0 + rise))
    assert result.thermal_assessment_status == "assessed"
    assert result.exergy_exported_mwh == pytest.approx(
        50.0 * thermal_exergy_factor(313.15, T0_K)
    )
    assert result.entropy_exported_mj_per_k == pytest.approx(
        result.exergy_exported_mwh * 3600.0 / T0_K
    )
    assert any("exceeds" in note for note in result.notes)


def test_biosphere_plume_within_limit_reports_headroom():
    result = assess_biosphere_impact(thermal_reject_mwh=36.0, water_flow_m3_per_s=1.0)
    assert result.thermal_limit_exceeded is False
    assert result.thermal_limit_headroom_c == pytest.approx(
        25.0 - (15.0 + 36.0 / 4.186)
    )


def test_biosphere_missing_flow_stays_unassessed():
    result = assess_biosphere_impact(thermal_reject_mwh=10.0)
    assert result.plume_delta_t_c is None
    assert result.thermal_limit_exceeded is None
    assert result.thermal_assessment_status == "not_assessed_missing_water_flow"
    assert result.fidelity_tier == "F0"
    assert any("unassessed" in note for note in result.notes)


def test_biosphere_co2_restoration_and_displaced_solar_exergy():
    result = assess_biosphere_impact(
        co2_emitted_tonnes=100.0,
        restoration_dac_mwh_ex_per_tco2=2.0,
        land_disturbed_km2=2.0,
        biome_solar_npp_mwh_ex_per_km2_yr=500.0,
    )
    assert result.co2_restoration_mwh_ex == pytest.approx(200.0)
    assert result.displaced_solar_exergy_mwh_ex_per_yr == pytest.approx(1_000.0)
    payload = result.as_dict()
    assert payload["co2_restoration_mwh_ex"] == pytest.approx(200.0)
    assert result.to_dict() == payload


def test_biosphere_unmeasured_biome_stays_unassessed():
    result = assess_biosphere_impact(land_disturbed_km2=1.0)
    assert result.displaced_solar_exergy_mwh_ex_per_yr is None
    assert result.fidelity_tier == "F0"
    assert any("unassessed" in note for note in result.notes)


def test_biosphere_has_no_valuation_fields():
    payload = assess_biosphere_impact(thermal_reject_mwh=1.0, water_flow_m3_per_s=1.0)
    assert not any("usd" in key for key in payload.as_dict())


def test_restoration_screening_efficiency_and_cost():
    result = screen_restoration_option(
        "direct_air_capture",
        10.0,
        theoretical_min_mwh_ex_per_unit=0.5,
        empirical_mwh_ex_per_unit=2.0,
        unit_label="tCO2",
        capex_usd=1_000.0,
        opex_usd_per_yr=100.0,
    )
    assert result.theoretical_min_mwh_ex == pytest.approx(5.0)
    assert result.empirical_mwh_ex == pytest.approx(20.0)
    assert result.second_law_efficiency == pytest.approx(0.25)
    assert result.exergy_destroyed_mwh_ex == pytest.approx(15.0)
    assert result.exergy_destroyed_mwh_ex_per_unit == pytest.approx(1.5)
    assert result.entropy_generated_mj_per_k == pytest.approx(15.0 * 3600.0 / T0_K)
    assert result.capex_usd_per_unit == pytest.approx(100.0)
    assert result.annual_opex_usd_per_unit == pytest.approx(10.0)


def test_restoration_rejects_below_floor():
    with pytest.raises(ValueError, match="violates the Second Law"):
        screen_restoration_option(
            "desalination",
            1.0,
            theoretical_min_mwh_ex_per_unit=2.0,
            empirical_mwh_ex_per_unit=1.0,
            unit_label="m3",
        )


# --- Ledger interop --------------------------------------------------------


def test_from_exergy_ledger_material_preserves_provenance():
    row = {
        "stream_id": "MS-1",
        "material_code": "Cu",
        "stream_class": "e_waste_pcb",
        "geo_code": "USA",
        "year": 2022,
        "mass_kt_per_yr": 10.0,
        "grade_wt_pct": 22.0,
        "molar_mass_g_per_mol": 63.546,
        "min_reduction_mwh_ex_per_t": 2.0,
        "ambient_sink_c": 20.0,
        "source_id": "SRC-USGS",
        "license": "CC0-1.0",
        "fidelity_tier": "F2",
    }
    result = from_exergy_ledger_material(row)
    assert isinstance(result, xi.MaterialCircularityResult)
    assert result.mass_tonnes == pytest.approx(10_000.0)
    assert result.virgin_grade_wt_pct == pytest.approx(22.0)
    assert any(
        "geo_code=USA" in note and "source_id=SRC-USGS" in note for note in result.notes
    )


def test_from_exergy_ledger_material_rejects_below_floor_and_missing_fields():
    with pytest.raises(ValueError, match="below the thermodynamic floor"):
        from_exergy_ledger_material(
            {
                "material_code": "Cu",
                "mass_tonnes": 1.0,
                "grade_wt_pct": 22.0,
                "molar_mass_g_per_mol": 63.546,
                "empirical_recovery_mwh_ex_per_t": 1e-9,
            }
        )
    with pytest.raises(ValueError, match="molar_mass_g_per_mol"):
        from_exergy_ledger_material(
            {"material_code": "Cu", "mass_tonnes": 1.0, "grade_wt_pct": 22.0}
        )
    with pytest.raises(ValueError, match="mass"):
        from_exergy_ledger_material(
            {"material_code": "Cu", "grade_wt_pct": 22.0, "molar_mass_g_per_mol": 63.5}
        )


def test_from_exergy_ledger_biosphere_stock_and_restoration():
    stock = from_exergy_ledger_biosphere(
        {
            "stock_id": "BS-1",
            "biome_type": "mangrove",
            "geo_code": "BRA",
            "area_km2": 120.0,
            "net_primary_productivity_mwh_ex_per_km2_yr": 900.0,
            "watershed_thermal_limit_c": 28.0,
            "ambient_sink_c": 25.0,
        }
    )
    assert isinstance(stock, xi.BiosphereImpactResult)
    assert stock.displaced_solar_exergy_mwh_ex_per_yr == pytest.approx(108_000.0)
    assert stock.receiving_water_limit_c == pytest.approx(28.0)
    assert any("geo_code=BRA" in note for note in stock.notes)

    restoration = from_exergy_ledger_biosphere(
        {
            "restoration_id": "RB-1",
            "intervention_type": "direct_air_capture",
            "theoretical_min_mwh_ex_per_unit": 0.5,
            "empirical_mwh_ex_per_unit": 2.0,
            "unit_label": "tCO2",
            "ambient_sink_c": 20.0,
        }
    )
    assert isinstance(restoration, xi.RestorationScreeningResult)
    assert restoration.second_law_efficiency == pytest.approx(0.25)
    assert any(
        "restoration_id" not in note and "geo_code" not in note
        for note in restoration.notes
    )
    with pytest.raises(ValueError, match="empirical_mwh_ex_per_unit"):
        from_exergy_ledger_biosphere(
            {"intervention_type": "dac", "theoretical_min_mwh_ex_per_unit": 0.5}
        )


def test_public_exports_include_new_surfaces():
    for name in (
        "optimize_exergy_matching",
        "screen_material_circularity",
        "assess_biosphere_impact",
        "screen_restoration_option",
        "from_exergy_ledger_material",
        "from_exergy_ledger_biosphere",
        "SupplyCandidate",
        "ExergyMatchingPlan",
        "MaterialCircularityResult",
        "BiosphereImpactResult",
        "RestorationScreeningResult",
    ):
        assert hasattr(xi, name)
        assert name in xi.__all__


# --- MCP -------------------------------------------------------------------


def _call_tool(server, name, arguments):
    raw = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    result = raw["result"]
    return result["isError"], json.loads(result["content"][0]["text"])


def test_mcp_exposes_matching_circularity_and_biosphere_tools():
    server = create_mcp_server()
    listed = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[
        "result"
    ]["tools"]
    names = {tool["name"] for tool in listed}
    assert {
        "optimize_exergy_matching_tool",
        "screen_material_circularity_tool",
        "assess_biosphere_impact_tool",
    } <= names

    is_error, plan = _call_tool(
        server,
        "optimize_exergy_matching_tool",
        {"demand_energy_mwh": 1_000.0, "demand_temp_c": 120.0},
    )
    assert is_error is False
    assert plan["best_option_name"] == plan["options"][0]["name"]

    is_error, material = _call_tool(
        server,
        "screen_material_circularity_tool",
        {
            "material_code": "Cu",
            "mass_tonnes": 1_000.0,
            "virgin_grade_wt_pct": 0.5,
            "secondary_grade_wt_pct": 22.0,
            "molar_mass_g_per_mol": 63.546,
        },
    )
    assert is_error is False
    assert material["total_exergy_saved_mwh_ex"] > 0

    is_error, biosphere = _call_tool(
        server,
        "assess_biosphere_impact_tool",
        {"thermal_reject_mwh": 10.0, "water_flow_m3_per_s": 1.0},
    )
    assert is_error is False
    assert biosphere["thermal_assessment_status"] == "assessed"


def test_mcp_matching_tool_returns_recoverable_error_for_impossible_cop():
    server = create_mcp_server()
    is_error, payload = _call_tool(
        server,
        "optimize_exergy_matching_tool",
        {
            "demand_energy_mwh": 100.0,
            "demand_temp_c": 80.0,
            "candidates": [
                {"name": "hp", "carrier": "electricity", "source_fx": 1.0, "cop": 50.0}
            ],
        },
    )
    assert is_error is False
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_INPUT"
    assert "Second Law" in payload["error"]["message"]


def test_agent_workflows_registered_and_contract_version_unchanged():
    from exergy_imperative.agent import (
        AGENT_CONTRACT_VERSION,
        describe_workflow,
        list_capabilities,
    )

    assert AGENT_CONTRACT_VERSION == "1.0"
    caps = list_capabilities()
    ids = {workflow["id"] for workflow in caps["workflows"]}
    assert {
        "exergy-matching",
        "material-circularity",
        "biosphere-impact",
        "restoration-screening",
    } <= ids
    assert caps["package_version"] == xi.__version__
    spec = describe_workflow("exergy-matching")
    assert spec["id"] == "exergy-matching"
