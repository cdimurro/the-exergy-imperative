import io
import json

import jsonschema
import pytest

from exergy_imperative import load_schema, run_recipe, screen_byproduct_valorization
from exergy_imperative.cli import main as cli_main
from exergy_imperative.mcp_server import create_mcp_server


def _rpc(server, method, **params):
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return server.handle_message(message)["result"]


def _call(server, tool, **arguments):
    raw = _rpc(server, "tools/call", name=tool, arguments=arguments)
    return json.loads(raw["content"][0]["text"])


@pytest.mark.parametrize("location", ["argument", "recipe", "both"])
def test_mcp_execute_cannot_write_artifacts(tmp_path, location):
    path = tmp_path / "artifacts" / "result.json"
    recipe = {
        "workflow": "assessment",
        "inputs": {"technology": "air-source heat pump"},
    }
    if location in {"recipe", "both"}:
        recipe["outputs"] = {"json": str(path)}
        recipe["mode"] = "execute"
    args = {"recipe": recipe}
    if location in {"argument", "both"}:
        args["outputs"] = {"json": str(path)}
    response = _call(create_mcp_server(), "run_workflow", **args)
    assert not path.parent.exists()
    assert response["ok"] is False
    assert response["error"]["code"] == (
        "INVALID_INPUT" if location == "both" else "UNSUPPORTED_OUTPUT"
    )
    assert "exergy run" in response["error"]["hint"]


def test_mcp_economics_correction_matches_discovery_and_retries():
    server = create_mcp_server()
    failure = _call(
        server,
        "evaluate_project_economics",
        inputs={"capital_cost": 1000, "annual_savings": 100},
    )
    assert failure["error"]["code"] == "UNKNOWN_INPUT_FIELD"
    assert "inspect_catalog" in failure["error"]["hint"]
    workflow = _call(server, "inspect_catalog", kind="workflow", name="economics")
    accepted = workflow["workflow"]["input_schema"]["properties"]
    assert "annual_savings" not in accepted
    suggested = failure["error"]["suggested_fields"]
    assert "annual_other_benefits" in suggested
    assert set(suggested) <= accepted.keys()
    retried = _call(
        server,
        "evaluate_project_economics",
        inputs={"capital_cost": 1000, "annual_other_benefits": 100, "discount_rate": 0},
    )
    assert retried["ok"] is True
    assert retried["result"]["npv"] == pytest.approx(1000)


def test_mcp_slag_structured_result_and_schema():
    server = create_mcp_server()
    assert (
        _rpc(server, "initialize", protocolVersion="2025-11-25")["protocolVersion"]
        == "2025-11-25"
    )
    tool = next(
        tool
        for tool in _rpc(server, "tools/list")["tools"]
        if tool["name"] == "screen_material_circularity_tool"
    )
    raw = _rpc(
        server,
        "tools/call",
        name=tool["name"],
        arguments={
            "mode": "byproduct",
            "pathway_id": "ggbfs_slag_cement",
            "mass_tonnes": 10_000,
            "transport_distance_km": 100,
        },
    )
    result = raw["structuredContent"]
    assert result == json.loads(raw["content"][0]["text"])
    jsonschema.validate(result, tool["outputSchema"])
    jsonschema.validate(result, load_schema("byproduct-valorization"))
    assert result["counterfactual_exergy_leverage_ratio"] == 3.4177
    assert result["valorization_exergy_efficiency"] == 3.4177
    assert any("not a Second-Law efficiency" in note for note in result["warnings"])
    assert result["total_exergy_saved_mwh_ex"] == 12_050
    assert result["total_emissions_avoided_tco2e"] == 7_705
    assert result["total_net_economic_value_usd"] == 750_000


@pytest.mark.parametrize("mode", ["validate-only", "dry-run"])
@pytest.mark.parametrize("location", ["argument", "recipe"])
def test_mcp_preflight_reports_suppressed_paths(tmp_path, mode, location):
    path = tmp_path / "result.json"
    outputs = {"json": str(path)}
    recipe = {
        "workflow": "assessment",
        "inputs": {"technology": "air-source heat pump"},
        "mode": mode,
    }
    args = {"recipe": recipe}
    (recipe if location == "recipe" else args)["outputs"] = outputs
    response = _call(create_mcp_server(), "run_workflow", **args)
    assert response["ok"]
    assert response["mode"] == mode and not response["artifacts"]
    assert response["plan"]["will_write_files"] is False
    assert response["plan"]["requested_outputs"] == outputs
    assert ("result" in response) == (mode == "dry-run")
    assert not path.exists()


def test_mcp_mode_override_cannot_turn_dry_run_paths_into_writes(tmp_path):
    path = tmp_path / "result.json"
    recipe = {
        "workflow": "assessment",
        "inputs": {"technology": "air-source heat pump"},
        "mode": "dry-run",
        "outputs": {"json": str(path)},
    }
    response = _call(create_mcp_server(), "run_workflow", recipe=recipe, mode="execute")
    assert response["error"]["code"] == "UNSUPPORTED_OUTPUT"
    assert not path.exists()


def test_local_python_and_cli_can_generate_slag_json_reports(tmp_path, capsys):
    args = {
        "pathway_id": "ggbfs_slag_cement",
        "mass_tonnes": 10_000,
        "transport_distance_km": 5000,
    }
    recipe = {"workflow": "byproduct-valorization", "inputs": args}
    direct = screen_byproduct_valorization(**args)
    assert direct["total_exergy_saved_mwh_ex"] == -5100
    assert direct["total_emissions_avoided_tco2e"] == 3050
    assert direct["total_net_economic_value_usd"] == -5_130_000
    assert direct["counterfactual_exergy_leverage_ratio"] == 0.6398
    python_report = tmp_path / "python-report.json"
    result = run_recipe({**recipe, "outputs": {"json": str(python_report)}})
    assert result.to_dict()["artifacts"] == [
        {"format": "json", "path": str(python_report)}
    ]
    cli_report = tmp_path / "cli-report.json"
    recipe_file = tmp_path / "recipe.json"
    recipe_file.write_text(
        json.dumps({**recipe, "outputs": {"json": str(cli_report)}}), encoding="utf-8"
    )
    assert cli_main(["run", str(recipe_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    for report in (python_report, cli_report):
        payload = json.loads(report.read_text(encoding="utf-8"))
        assert payload == direct
        jsonschema.validate(payload, load_schema("byproduct-valorization"))


@pytest.mark.parametrize(
    "protocol", ["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"]
)
def test_stdio_negotiates_text_and_structured_errors(protocol):
    messages = [
        ("initialize", {"protocolVersion": protocol}),
        ("tools/list", {}),
        (
            "tools/call",
            {"name": "evaluate_project_economics", "arguments": {"inputs": {}}},
        ),
    ]
    stdin = io.BytesIO(
        "".join(
            json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": n})
            + "\n"
            for n, (method, params) in enumerate(messages)
        ).encode()
    )
    stdout = io.BytesIO()
    assert create_mcp_server().run_stdio(stdin=stdin, stdout=stdout) == 0
    init, listing, error = (
        json.loads(line)["result"] for line in stdout.getvalue().splitlines()
    )
    assert init["protocolVersion"] == protocol
    assert init["serverInfo"]["version"] == "0.11.3"
    advertised = listing["tools"]
    assert len(advertised) == 18
    for tool in advertised:
        jsonschema.Draft202012Validator.check_schema(tool["inputSchema"])
        if "outputSchema" in tool:
            jsonschema.Draft202012Validator.check_schema(tool["outputSchema"])
    schemas = {
        tool["name"]: tool["outputSchema"]
        for tool in advertised
        if "outputSchema" in tool
    }
    body = json.loads(error["content"][0]["text"])
    assert body["error"]["code"] == "MISSING_INPUT"
    if protocol in {"2025-06-18", "2025-11-25"}:
        assert error["structuredContent"] == body and error["isError"]
        jsonschema.validate(body, schemas["evaluate_project_economics"])
    else:
        assert not schemas and "structuredContent" not in error and not error["isError"]


def test_discovery_reports_external_tools_and_no_artifact_exports(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "buildings").write_text("not a bundled pack", encoding="utf-8")
    server = create_mcp_server()
    capabilities = _call(server, "capabilities")
    assert capabilities["mcp"]["tools"] == _rpc(server, "tools/list")["tools"]
    assert capabilities["mcp"]["artifact_exports"] is False
    live = {
        tool["name"]
        for tool in capabilities["mcp"]["tools"]
        if tool["annotations"]["openWorldHint"]
    }
    assert live == {
        "inspect_catalog",
        "screen_material_circularity_tool",
        "optimize_material_design",
    }
    for tool in capabilities["mcp"]["tools"]:
        ann = tool["annotations"]
        for hint in (
            "readOnlyHint",
            "destructiveHint",
            "idempotentHint",
            "openWorldHint",
        ):
            assert isinstance(ann.get(hint), bool), (
                f"{tool['name']} missing bool {hint}"
            )
        assert ann["readOnlyHint"] == (tool["name"] not in live)
        assert ann["destructiveHint"] is False
        assert ann["idempotentHint"] is True
        if tool["name"] in live:
            assert "use_cache=false" in tool["description"]
    workflow = _call(server, "inspect_catalog", kind="workflow", name="assessment")[
        "workflow"
    ]
    assert not workflow["output_formats"] and "json" in workflow["local_export_formats"]
    coverage = _call(server, "inspect_catalog", kind="pack_coverage", pack="buildings")
    assert coverage["pack"]["id"] == "buildings"
    search = _call(server, "inspect_catalog", kind="search", query="economics")
    assert search["matches"][0]["next_action"] == (
        'inspect_catalog(kind="workflow", name="economics")'
    )


def test_mcp_preflights_but_does_not_read_local_pack(tmp_path):
    pack = tmp_path / "custom-pack.json"
    pack.write_text("invalid JSON", encoding="utf-8")
    server = create_mcp_server()
    recipe = {"workflow": "technology-pack-validation", "inputs": {"pack": str(pack)}}
    assert _call(server, "run_workflow", recipe=recipe, mode="validate-only")["ok"]
    failure = _call(server, "run_workflow", recipe=recipe, mode="dry-run")
    assert failure["error"]["code"] == "UNKNOWN_REFERENCE"
    assert "technology_packs" in failure["error"]["hint"]
    recipe["inputs"]["pack"] = "buildings"
    assert _call(server, "run_workflow", recipe=recipe, mode="dry-run")["ok"]
