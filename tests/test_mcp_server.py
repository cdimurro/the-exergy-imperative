import io
import json

import pytest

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


def test_mcp_server_discovers_and_calls_structured_tools():
    server = create_mcp_server()
    init = _rpc(server, "initialize")
    assert init["serverInfo"]["name"] == "exergy-imperative"
    assert "tools" in init["capabilities"]

    listed = _rpc(server, "tools/list")
    tool_names = {tool["name"] for tool in listed["tools"]}
    assert tool_names >= {
        "capabilities",
        "describe_workflow",
        "run_workflow",
        "calculate_exergy",
        "assess_process",
        "screen_impacts",
        "estimate_public_health_benefits",
        "public_health_benefit_factors",
        "evaluate_project_economics",
        "normalize_dataset",
        "generate_report",
        "list_profiles",
        "public_datasets",
        "search_capabilities",
        "analyze_system",
        "analyze_system_timeseries",
        "analyze_material_balance",
        "evaluate_technology_model",
        "estimate_technology_performance",
        "estimate_technology_intensity",
        "validate_technology_pack",
        "technology_pack_default_coverage",
        "technology_packs",
    }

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
        server, "search_capabilities", {"query": "ground source heat pump"}
    )
    assert any(item["kind"] == "pack" for item in searched["matches"])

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
        "public_health_benefit_factors",
        {"region": "Texas", "include_unavailable": False},
    )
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


def test_mcp_normalization_and_explicit_report_artifacts(tmp_path):
    server = create_mcp_server()
    normalized = _call_tool(
        server,
        "normalize_dataset",
        {"records": [{"Energy (kWh)": 1000, "Fuel": "natural gas"}]},
    )
    assert normalized["ok"] is True
    assert normalized["result"]["records"][0]["energy"] == 1

    output = tmp_path / "mcp-assessment.json"
    reported = _call_tool(
        server,
        "generate_report",
        {
            "recipe": {
                "workflow": "assessment",
                "inputs": {"technology": "air-source heat pump"},
            },
            "outputs": {"json": str(output)},
        },
    )
    assert reported["ok"] is True
    assert reported["artifacts"][0]["path"] == str(output)
    assert output.exists()


def test_mcp_capabilities_and_catalogs_are_machine_readable():
    server = create_mcp_server()
    capabilities = _call_tool(server, "capabilities")
    assert capabilities["contract"] == "exergy-agent-capabilities"
    assert capabilities["workflows"]

    datasets = _call_tool(server, "public_datasets")
    tool_ids = {item["id"] for item in datasets["datasets"]}
    assert tool_ids >= {"world-bank-wdi", "era5-land", "edgar", "egrid"}

    packs = _call_tool(server, "technology_packs")
    assert {item["id"] for item in packs["packs"]} >= {
        "buildings",
        "oil-gas",
        "power",
    }


def test_mcp_system_and_pack_tools_use_in_memory_contracts():
    server = create_mcp_server()
    system = _call_tool(
        server,
        "analyze_system",
        {
            "inputs": {
                "name": "converter",
                "components": [{"id": "c", "kind": "converter"}],
                "flows": [
                    {
                        "id": "input",
                        "energy": 10,
                        "target": "c",
                        "exergy_factor": 1,
                    },
                    {
                        "id": "product",
                        "energy": 8,
                        "source": "c",
                        "exergy_factor": 1,
                    },
                    {
                        "id": "loss",
                        "energy": 2,
                        "exergy": 0,
                        "source": "c",
                        "role": "loss",
                    },
                ],
            },
            "mode": "dry-run",
        },
    )
    assert system["ok"] is True
    assert system["result"]["exergy"]["exergetic_efficiency"] == pytest.approx(0.8)

    pack = _call_tool(server, "validate_technology_pack", {"pack": "buildings"})
    assert pack["result"]["valid"] is True

    coverage = _call_tool(
        server, "technology_pack_default_coverage", {"pack": "emerging-energy"}
    )
    assert coverage["automatic_estimate_count"] == 15

    performance = _call_tool(
        server,
        "estimate_technology_performance",
        {
            "inputs": {
                "pack": "power",
                "technology": "wind-turbine",
                "input_energy": 100,
            }
        },
    )
    assert performance["result"]["output_energy"]["value"] == pytest.approx(37.5)

    intensity = _call_tool(
        server,
        "estimate_technology_intensity",
        {
            "inputs": {
                "pack": "advanced-materials",
                "technology": "electric-arc-furnace-melting",
                "output_mass": 100,
            }
        },
    )
    assert intensity["result"]["input_energy"]["value"] == pytest.approx(48.45833333)

    materials = _call_tool(
        server,
        "analyze_material_balance",
        {
            "inputs": {
                "name": "split",
                "components": [{"id": "s", "kind": "reactor-separator"}],
                "streams": [
                    {"id": "feed", "mass": 10, "material": "x", "target": "s"},
                    {"id": "product", "mass": 10, "material": "x", "source": "s"},
                ],
            }
        },
    )
    assert materials["ok"] is True
    assert materials["result"]["balance"]["residual_mass"] == 0


def test_mcp_stdio_roundtrip_and_unknown_tool_error():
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
