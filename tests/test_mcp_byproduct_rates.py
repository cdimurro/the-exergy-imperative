import json

import jsonschema
import pytest

from exergy_imperative.mcp_server import create_mcp_server

RATES = {
    "transport_exergy_mwh_ex_per_t_km": 0.8 / 3600,
    "transport_cost_usd_per_t_km": 0.1,
    "transport_emissions_tco2e_per_t_km": 0.08 / 1000,
}


def rpc(server, method, **params):
    return server.handle_message(
        {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
    )["result"]


@pytest.mark.parametrize("protocol", ["2024-11-05", "2025-11-25"])
@pytest.mark.parametrize(
    "distance, credit, displaced_co2, displaced_ex, usd, co2, exergy",
    [
        (150, 15, 120, 1100, 0, 810, 7350 / 3.6),
        (4000, 425, 280, 2300, 187500, -300, -6750 / 3.6),
    ],
)
def test_rate_sheet_controls_physical_and_economic_results(
    protocol,
    distance,
    credit,
    displaced_co2,
    displaced_ex,
    usd,
    co2,
    exergy,
):
    server = create_mcp_server()
    assert (
        rpc(server, "initialize", protocolVersion=protocol)["protocolVersion"]
        == protocol
    )
    tool = next(
        t
        for t in rpc(server, "tools/list")["tools"]
        if t["name"] == "screen_material_circularity_tool"
    )
    arguments = {
        "mode": "byproduct",
        "mass_tonnes": 7500,
        "transport_distance_km": distance,
        "displaced_feedstock_usd_per_t": credit,
        "displaced_co2_t_per_t": displaced_co2 / 1000,
        "displaced_virgin_exergy_mwh_per_t": displaced_ex / 3600,
        "upgrading_exergy_mwh_per_t": 0,
        "avoided_disposal_exergy_mwh_per_t": 0,
        **RATES,
    }
    assert RATES.keys() <= tool["inputSchema"]["properties"].keys()
    jsonschema.validate(arguments, tool["inputSchema"])
    reply = rpc(server, "tools/call", name=tool["name"], arguments=arguments)
    body = json.loads(reply["content"][0]["text"])
    if protocol == "2025-11-25":
        assert reply["structuredContent"] == body
        jsonschema.validate(body, tool["outputSchema"])
    assert body["total_net_economic_value_usd"] == pytest.approx(usd)
    assert body["total_emissions_avoided_tco2e"] == pytest.approx(co2)
    assert body["total_exergy_saved_mwh_ex"] == pytest.approx(exergy, abs=0.001)
    assert any("caller-supplied transport rates" in note for note in body["warnings"])


@pytest.mark.parametrize(
    "rates",
    [
        {"transport_cost_usd_per_t_km": 0.10},
        {**RATES, "transport_cost_usd_per_t_km": -1},
    ],
)
def test_incomplete_or_invalid_rates_do_not_use_presets(rates):
    reply = rpc(
        create_mcp_server(),
        "tools/call",
        name="screen_material_circularity_tool",
        arguments={"mode": "byproduct", **rates},
    )
    body = json.loads(reply["content"][0]["text"])
    assert body["ok"] is False
    assert "all three transport rates" in body["error"]["message"]
