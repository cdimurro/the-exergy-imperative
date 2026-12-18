"""Tests for exergy-imperative 0.12.0 upgrades: 12 new system models, phase-change pinch + HEN, combustion exergy."""

from __future__ import annotations

import json

import pytest

import exergy_imperative as ei
from exergy_imperative import (
    ALL_SYSTEM_MODELS,
    analyze_combustion_exergy,
    list_system_design_models,
    optimize_system_design,
    optimize_thermal_pinch,
)
from exergy_imperative.mcp_server import create_mcp_server

NEW_MODELS = (
    "datacenter_liquid_cooling",
    "hvac_psychrometric_ahu",
    "hydrogen_compression_liquefaction",
    "direct_air_capture_ccs",
    "high_temp_steam_heat_pump",
    "carnot_battery_ptes",
    "solar_pv_system",
    "grid_energy_storage",
    "power_to_methane_sabatier",
    "saf_alcohol_to_jet",
    "electric_arc_furnace_steel",
    "cement_kiln_clinker",
)


def test_version_and_exact_18_mcp_tools() -> None:
    assert ei.__version__ == "0.12.0"
    server = create_mcp_server()
    tools = server.tool_discovery()
    assert len(tools) == 18


def test_all_30_system_design_models_registered() -> None:
    assert len(ALL_SYSTEM_MODELS) == 30
    catalog = list_system_design_models()
    names = {row["model"] for row in catalog}
    for model in NEW_MODELS:
        assert model in names


@pytest.mark.parametrize("model_name", NEW_MODELS)
def test_every_new_system_model_evaluates_cleanly(model_name: str) -> None:
    res = optimize_system_design(
        mode="parametric", model=model_name, ambient_temp_c=20.0
    )
    assert res["ok"] is True
    assert res["model"] == model_name
    base = res["baseline"]
    assert 0.0 <= base["exergetic_efficiency"] <= 1.0
    assert base["exergy_destruction_kw"] >= 0.0
    assert base["capex_proxy_usd"] >= 0.0
    assert isinstance(res["sensitivities"], list)


def test_datacenter_liquid_cooling_grid_sweep() -> None:
    res = optimize_system_design(
        mode="parametric",
        model="datacenter_liquid_cooling",
        params={"it_load_kw": 2000.0},
        param_grid={"coolant_supply_temp_c": [25.0, 35.0, 45.0]},
        ambient_temp_c=20.0,
    )
    assert res["evaluated_count"] == 3
    assert res["feasible_count"] == 3
    assert res["pareto_frontier_count"] >= 1


def test_piecewise_and_phase_change_pinch_with_hen_matches() -> None:
    streams = [
        {
            "name": "CondensingSteam",
            "t_in_c": 180.0,
            "t_out_c": 100.0,
            "phase_change_temp_c": 150.0,
            "latent_duty_kw": 600.0,
            "cp_kw_per_k": 2.0,
        },
        {
            "name": "HotProcess",
            "segments": [
                {"t_in_c": 220.0, "t_out_c": 140.0, "cp_kw_per_k": 3.0},
                {"t_in_c": 140.0, "t_out_c": 60.0, "cp_kw_per_k": 4.0},
            ],
        },
        {"name": "ColdFeed", "t_in_c": 40.0, "t_out_c": 200.0, "cp_kw_per_k": 5.0},
        {"name": "ColdReboiler", "t_in_c": 110.0, "t_out_c": 155.0, "duty_kw": 450.0},
    ]
    res = optimize_thermal_pinch(streams, delta_t_min_c=10.0, ambient_temp_c=20.0)
    assert res["ok"] is True
    assert res["stream_count"] >= 6
    assert res["q_heat_recovery_max_kw"] > 500.0
    assert isinstance(res["hen_matches"], list)
    assert len(res["hen_matches"]) >= 1
    first = res["hen_matches"][0]
    assert first["region"] in ("above_pinch", "below_pinch")
    assert first["duty_kw"] > 0.0
    assert first["estimated_area_m2"] > 0.0


def test_reactive_combustion_exergy_and_mcp_mode() -> None:
    res = analyze_combustion_exergy(
        "methane",
        fuel_mass_flow_kg_s=0.5,
        excess_air_fraction=0.15,
        flue_exit_temp_c=180.0,
        heat_delivery_temp_c=300.0,
        ambient_temp_c=20.0,
    )
    assert res["ok"] is True
    assert res["combustion_exergy_destruction_kw"] > 0.0
    assert res["heat_transfer_exergy_destruction_kw"] > 0.0
    assert res["first_law_efficiency"] > res["second_law_efficiency"]
    assert 0.25 <= res["second_law_efficiency"] <= 0.65

    with pytest.raises(ValueError, match="adiabatic flame temperature"):
        analyze_combustion_exergy("methane", heat_delivery_temp_c=2500.0)

    # Also verify MCP server exposes combustion mode through optimize_system_design
    server = create_mcp_server()
    reply = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "optimize_system_design",
                "arguments": {
                    "mode": "combustion",
                    "params": {
                        "fuel": "hydrogen",
                        "fuel_mass_flow_kg_s": 0.1,
                        "heat_delivery_temp_c": 400.0,
                    },
                    "ambient_temp_c": 20.0,
                },
            },
        }
    )
    structured = json.loads(reply["result"]["content"][0]["text"])
    assert structured["ok"] is True
    assert structured["mode"] == "combustion"
    assert structured["fuel"] == "hydrogen"
    assert structured["co2_mass_flow_kg_s"] == 0.0
