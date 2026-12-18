import io
import json
from pathlib import Path

import pytest

from exergy_imperative import __version__
from exergy_imperative.cli import main as cli_main
from exergy_imperative.mcp_server import create_mcp_server


def _rpc(server, method: str, params: dict | None = None, req_id: int = 1) -> dict:
    response = server.handle_message(
        {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    )
    assert response is not None
    assert "result" in response, response
    return response["result"]


def _call_tool(server, name: str, arguments: dict | None = None) -> dict:
    raw = _rpc(server, "tools/call", {"name": name, "arguments": arguments or {}})
    assert raw["isError"] is False, raw
    return json.loads(raw["content"][0]["text"])


def test_mcp_server_discovers_exact_18_tools_and_calls_core_tools():
    server = create_mcp_server()
    init = _rpc(server, "initialize")
    assert init["serverInfo"]["name"] == "exergy-imperative"
    assert init["serverInfo"]["version"] == __version__
    assert "tools" in init["capabilities"]

    listed = _rpc(server, "tools/list")
    tool_names = {tool["name"] for tool in listed["tools"]}
    expected_tools = {
        "capabilities",
        "run_workflow",
        "inspect_catalog",
        "calculate_exergy",
        "assess_process",
        "screen_impacts",
        "estimate_public_health_benefits",
        "evaluate_project_economics",
        "analyze_system",
        "analyze_material_balance",
        "optimize_exergy_matching_tool",
        "screen_material_circularity_tool",
        "assess_biosphere_impact_tool",
        "screen_restoration_option_tool",
        "evaluate_stranded_asset_tool",
        "optimize_material_design",
        "optimize_thermal_pinch",
        "optimize_system_design",
    }
    assert len(listed["tools"]) == 18
    assert tool_names == expected_tools

    result = _call_tool(
        server,
        "calculate_exergy",
        {
            "inputs": {"technology": "air-source heat pump"},
            "mode": "dry-run",
        },
    )
    assert result["ok"] is True
    assert result["result"]["tier"] == "F1"

    searched = _call_tool(
        server,
        "inspect_catalog",
        {"kind": "search", "query": "ground source heat pump"},
    )
    assert any(item["kind"] == "pack" for item in searched["matches"])

    workflow_desc = _call_tool(
        server, "inspect_catalog", {"kind": "workflow", "name": "assessment"}
    )
    assert workflow_desc["ok"] is True
    assert workflow_desc["workflow"]["id"] == "assessment"

    health = _call_tool(
        server,
        "estimate_public_health_benefits",
        {
            "inputs": {
                "region": "Rocky Mountains",
                "project_type": "Uniform EE",
                "energy": 1,
            },
            "mode": "dry-run",
        },
    )
    assert health["ok"] is True
    assert health["result"]["monetized_benefit"]["low"] == pytest.approx(18.0)

    health_factors = _call_tool(
        server,
        "inspect_catalog",
        {
            "kind": "health_factors",
            "region": "Texas",
            "include_unavailable": False,
        },
    )
    assert health_factors["ok"] is True
    assert len(health_factors["factors"]) == 7


def test_mcp_tools_return_recoverable_domain_errors():
    server = create_mcp_server()
    result = _call_tool(
        server,
        "screen_impacts",
        {"inputs": {"gases_kg": {"CO2": 1}}},
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "MISSING_ENERGY_BASIS"


def test_mcp_normalization_via_run_workflow_without_artifacts(tmp_path):
    server = create_mcp_server()
    normalized = _call_tool(
        server,
        "run_workflow",
        {
            "recipe": {
                "schema_version": "1.0",
                "workflow": "normalize-records",
                "inputs": {
                    "records": [{"Energy (kWh)": 1000, "Fuel": "natural gas"}],
                    "include_records": True,
                },
            },
            "mode": "execute",
        },
    )
    assert normalized["ok"] is True
    assert normalized["result"]["records"][0]["energy"] == 1

    output = tmp_path / "mcp-assessment.json"
    reported = _call_tool(
        server,
        "run_workflow",
        {
            "recipe": {
                "workflow": "assessment",
                "inputs": {"technology": "air-source heat pump"},
            },
            "outputs": {"json": str(output)},
        },
    )
    assert reported["ok"] is False
    assert reported["error"]["code"] == "UNSUPPORTED_OUTPUT"
    assert not output.exists()


def test_mcp_capabilities_and_inspect_catalog_are_machine_readable():
    server = create_mcp_server()
    capabilities = _call_tool(server, "capabilities")
    assert capabilities["contract"] == "exergy-agent-capabilities"
    assert capabilities["workflows"]

    profiles = _call_tool(
        server, "inspect_catalog", {"kind": "profiles", "category": "carrier"}
    )
    assert profiles["ok"] is True
    assert profiles["profiles"]

    datasets = _call_tool(server, "inspect_catalog", {"kind": "datasets"})
    tool_ids = {item["id"] for item in datasets["datasets"]}
    assert tool_ids >= {"world-bank-wdi", "era5-land", "edgar", "egrid"}

    packs = _call_tool(server, "inspect_catalog", {"kind": "technology_packs"})
    assert {item["id"] for item in packs["packs"]} >= {
        "buildings",
        "oil-gas",
        "power",
    }

    coverage = _call_tool(
        server,
        "inspect_catalog",
        {"kind": "pack_coverage", "pack": "emerging-energy"},
    )
    assert coverage["automatic_estimate_count"] == 15

    materials = _call_tool(
        server, "inspect_catalog", {"kind": "materials", "category": "electrochemical"}
    )
    assert materials["ok"] is True
    assert len(materials["materials"]) >= 6

    sys_models = _call_tool(
        server,
        "inspect_catalog",
        {"kind": "system_models", "domain": "synthetic_biofuels"},
    )
    assert sys_models["ok"] is True
    assert len(sys_models["models"]) == 9


def test_mcp_design_optimization_and_domain_tools():
    server = create_mcp_server()
    mat = _call_tool(
        server,
        "optimize_material_design",
        {
            "mode": "selection",
            "objective": "heat_spreader",
            "category": "electronics_thermal",
        },
    )
    assert mat["ok"] is True
    assert mat["best_performance_id"] == "cvd_diamond"

    pinch = _call_tool(
        server,
        "optimize_thermal_pinch",
        {
            "streams": [
                {"name": "H1", "t_in_c": 170, "t_out_c": 60, "cp_kw_per_k": 3.0},
                {"name": "H2", "t_in_c": 150, "t_out_c": 30, "cp_kw_per_k": 1.5},
                {"name": "C1", "t_in_c": 20, "t_out_c": 135, "cp_kw_per_k": 2.0},
                {"name": "C2", "t_in_c": 80, "t_out_c": 140, "cp_kw_per_k": 4.0},
            ],
            "delta_t_min_c": 10.0,
        },
    )
    assert pinch["ok"] is True
    assert pinch["q_hot_utility_min_kw"] == pytest.approx(20.0, abs=1e-3)
    assert pinch["q_cold_utility_min_kw"] == pytest.approx(60.0, abs=1e-3)

    sys_opt = _call_tool(
        server,
        "optimize_system_design",
        {
            "mode": "parametric",
            "model": "power_to_methanol",
            "param_grid": {
                "electrolyzer_exergy_eff": [0.62, 0.72],
                "co2_capture_exergy_mj_per_kg": [2.2, 5.5],
            },
        },
    )
    assert sys_opt["ok"] is True
    assert (
        sys_opt["best_efficiency_design"]["params"]["electrolyzer_exergy_eff"] == 0.72
    )
    assert (
        sys_opt["best_efficiency_design"]["params"]["co2_capture_exergy_mj_per_kg"]
        == 2.2
    )

    restoration = _call_tool(
        server,
        "screen_restoration_option_tool",
        {
            "intervention_type": "direct_air_capture",
            "target_quantity": 1000.0,
            "theoretical_min_mwh_ex_per_unit": 0.125,
            "empirical_mwh_ex_per_unit": 1.75,
            "unit_label": "tCO2",
            "capex_usd": 600_000.0,
            "opex_usd_per_yr": 80_000.0,
        },
    )
    assert restoration["second_law_efficiency"] == pytest.approx(0.125 / 1.75)

    stranded = _call_tool(
        server,
        "evaluate_stranded_asset_tool",
        {
            "capital_cost": 10_000_000.0,
            "commissioning_year": 2020,
            "retirement_year": 2030,
            "planned_life_years": 20,
            "decommissioning_cost": 500_000.0,
        },
    )
    assert stranded["ok"] is True
    assert stranded["net_stranded_cost"] == pytest.approx(5_500_000.0)


def test_mcp_stdio_roundtrip_unknown_tool_cli_mcp_and_server_json(monkeypatch):
    server = create_mcp_server()
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "no_such_tool", "arguments": {}},
        },
    ]
    stdin = io.BytesIO(
        b"".join(json.dumps(msg).encode("utf-8") + b"\n" for msg in messages)
    )
    stdout = io.BytesIO()
    assert server.run_stdio(stdin=stdin, stdout=stdout) == 0
    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line]
    assert lines[0] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert lines[1]["id"] == 2
    assert lines[1]["error"]["code"] == -32601

    from exergy_imperative import mcp_server

    called: dict[str, object] = {}

    def _fake_mcp_main(argv=None):
        called["argv"] = list(argv or [])
        return 0

    monkeypatch.setattr(mcp_server, "main", _fake_mcp_main)
    assert cli_main(["mcp"]) == 0
    assert called["argv"] == ["--transport", "stdio"]

    manifest = json.loads(
        (Path(__file__).resolve().parents[1] / "server.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["version"] == __version__
    pkg = manifest["packages"][0]
    assert pkg["version"] == __version__
    assert pkg["runtimeHint"] == "uvx"
    assert pkg["packageArguments"][0]["value"] == "mcp"
