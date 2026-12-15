"""Common fields of engineering tool results, independent of optional diagnostics."""

from typing import Any


def _shape(**fields: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "required": list(fields),
        "properties": {
            name: schema if isinstance(schema, dict) else {"type": schema}
            for name, schema in fields.items()
        },
    }


_ROWS = {"type": "array", "items": {"type": "object"}}
DESIGN_OUTPUT_SCHEMAS = {
    "inspect_catalog": _shape(kind="string"),
    "optimize_exergy_matching_tool": _shape(
        demand_fx="number", best_option_name="string", options=_ROWS
    ),
    "assess_biosphere_impact_tool": _shape(
        thermal_assessment_status="string",
        thermal_limit_exceeded={"type": ["boolean", "null"]},
        co2_restoration_mwh_ex="number",
        fidelity_tier="string",
    ),
    "screen_restoration_option_tool": _shape(
        unit_label="string",
        theoretical_min_mwh_ex="number",
        empirical_mwh_ex="number",
        second_law_efficiency="number",
    ),
    "evaluate_stranded_asset_tool": {
        "type": "object",
        "anyOf": [
            _shape(ok={"const": True}, cases=_ROWS),
            _shape(ok={"const": True}, currency="string", net_stranded_cost="number"),
        ],
    },
    "optimize_material_design": _shape(
        ok={"const": True}, mode={"enum": ["selection", "composite", "thermal_stack"]}
    ),
    "optimize_thermal_pinch": _shape(
        q_hot_utility_min_kw="number", q_cold_utility_min_kw="number"
    ),
    "optimize_system_design": _shape(
        ok={"const": True}, mode={"enum": ["parametric", "diagnose"]}
    ),
}
