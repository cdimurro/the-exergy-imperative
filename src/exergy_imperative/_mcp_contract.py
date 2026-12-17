"""Imperative-specific MCP policy and structured responses on either stdio kit."""

from __future__ import annotations

import json
from typing import Any, Mapping

try:
    from exergy_analyst.mcp_kit import Server as _Server
except ImportError:
    from ._mcp_fallback import Server as _Server

from ._mcp_outputs import DESIGN_OUTPUT_SCHEMAS
from .agent import AgentNativeError, _run_recipe, error_response
from .packs import (
    _load_bundled_payload,
    list_bundled_technology_packs,
)
from .schema import load_schema

LEGACY_PROTOCOL = "2024-11-05"
TEXT_PROTOCOLS = (LEGACY_PROTOCOL, "2025-03-26")
STRUCTURED_PROTOCOLS = ("2025-06-18", "2025-11-25")
READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
LIVE_CACHE = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}
CACHE_DESCRIPTION = (
    "use_cache=true (default) reads and may populate a per-user disk cache; "
    "use_cache=false bypasses cache reads and writes but still permits network requests."
)


def bundled_pack_payload(pack: str) -> Mapping[str, Any]:
    try:
        return _load_bundled_payload(pack)
    except KeyError as exc:
        raise AgentNativeError(
            "UNKNOWN_REFERENCE",
            "MCP does not load caller-supplied pack paths or unknown pack names.",
            suggested_fields=("pack",),
            hint=(
                'Use inspect_catalog(kind="technology_packs") to find a bundled ID, '
                "pass an inline pack object, or use Python/CLI for a local file."
            ),
            details={"bundled_packs": list(list_bundled_technology_packs())},
        ) from exc


def _inline_bundled_pack(inputs: dict[str, Any]) -> None:
    pack = inputs.get("pack")
    if isinstance(pack, str):
        inputs["pack"] = bundled_pack_payload(pack)


def run_mcp_recipe(
    recipe: Mapping[str, Any],
    mode: str | None = None,
    outputs: dict[str, str] | None = None,
) -> dict[str, Any]:
    workflow = recipe.get("workflow") if isinstance(recipe, Mapping) else None
    recipe_mode = recipe.get("mode") if isinstance(recipe, Mapping) else None
    try:
        payload = recipe
        if isinstance(recipe, Mapping) and outputs is not None:
            if "outputs" in recipe:
                raise AgentNativeError(
                    "INVALID_INPUT",
                    "Specify outputs in only one location: recipe.outputs or outputs.",
                    suggested_fields=("outputs",),
                    hint=(
                        "Keep at most one outputs object for dry-run or validate-only. "
                        "To write files, use `exergy run` or Python run_recipe locally."
                    ),
                )
            payload = {**recipe, "outputs": outputs}
        response = _run_recipe(
            payload,
            mode=mode,
            allow_artifacts=False,
            prepare_inputs=_inline_bundled_pack,
        ).to_dict()
        if response["workflow"] == "capability-search" and "result" in response:
            response["result"] = mcp_search_discovery(response["result"])
        return response
    except Exception as exc:
        return error_response(
            exc, workflow=str(workflow) if workflow else None, mode=mode or recipe_mode
        )


def mcp_workflow_discovery(workflow: dict[str, Any]) -> dict[str, Any]:
    result = {
        **workflow,
        "output_formats": [],
        "local_export_formats": workflow["output_formats"],
    }
    schema = workflow["input_schema"]
    properties = schema.get("properties", {})
    if "pack" in properties:
        result["input_schema"] = {
            **schema,
            "properties": {
                **properties,
                "pack": {
                    **properties["pack"],
                    "description": "Use an inline pack or bundled pack ID for calculation in MCP. Local pack paths can only be preflighted in MCP; run locally to load them.",
                },
            },
        }
    return result


def mcp_search_discovery(search: dict[str, Any]) -> dict[str, Any]:
    for match in search["matches"]:
        kind = match["kind"]
        name = json.dumps(match["id"])
        if kind == "workflow":
            match["next_action"] = f'inspect_catalog(kind="workflow", name={name})'
        elif kind == "model":
            match["next_action"] = f'Run workflow="technology-model" with model={name}.'
        elif kind == "schema":
            match["next_action"] = (
                f"Get {name} via `exergy schema` or compare the tool's negotiated outputSchema."
            )
    return search


def _inline_schema(name: str) -> dict[str, Any]:
    return {k: v for k, v in load_schema(name).items() if k not in {"$schema", "$id"}}


def workflow_argument_schema() -> dict[str, Any]:
    recipe = _inline_schema("agent-recipe")
    properties = recipe["properties"]
    outputs = {
        **properties["outputs"],
        "description": "Preflight only: permitted in validate-only and dry-run, never written. Specify once, here or in recipe.outputs.",
    }
    properties["outputs"] = outputs
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["recipe"],
        "properties": {
            "recipe": recipe,
            "mode": {
                "enum": [*properties["mode"]["enum"], None],
                "description": "Overrides recipe.mode when provided.",
            },
            "outputs": {
                "anyOf": [outputs, {"type": "null"}],
                "deprecated": True,
            },
        },
    }


class Server(_Server):
    """Add negotiated structured results without changing legacy text envelopes."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        recipe_response = _inline_schema("agent-response")
        self.output_schemas = {
            **DESIGN_OUTPUT_SCHEMAS,
            "run_workflow": recipe_response,
            "capabilities": _inline_schema("agent-capabilities"),
            "screen_material_circularity_tool": {
                "type": "object",
                "anyOf": [
                    _inline_schema("byproduct-valorization"),
                    {
                        "required": ["material_code", "exergy_saved_mwh_ex_per_t"],
                        "properties": {
                            "material_code": {"type": "string"},
                            "exergy_saved_mwh_ex_per_t": {"type": "number"},
                        },
                    },
                    recipe_response,
                ],
            },
        }
        self.structured = False

    def add_recipe_output_schema(self, name: str) -> None:
        self.output_schemas[name] = self.output_schemas["run_workflow"]

    def tool_discovery(self) -> list[dict[str, Any]]:
        tools = self.registry.list_tools()
        if not self.structured:
            return tools
        return [
            {**tool, "outputSchema": self.output_schemas[tool["name"]]}
            if tool["name"] in self.output_schemas
            else tool
            for tool in tools
        ]

    def dispatch(self, method: str, params: Any) -> Any:
        if method == "initialize":
            if isinstance(params, Mapping):
                requested = params.get("protocolVersion")
                if requested in (*TEXT_PROTOCOLS, *STRUCTURED_PROTOCOLS):
                    self.protocol_version = requested
                elif requested is not None:
                    self.protocol_version = STRUCTURED_PROTOCOLS[-1]
                else:
                    self.protocol_version = LEGACY_PROTOCOL
            self.structured = self.protocol_version in STRUCTURED_PROTOCOLS
        if method == "tools/list":
            return {"tools": self.tool_discovery()}

        response = super().dispatch(method, params)
        if method == "tools/call" and self.structured and not response["isError"]:
            payload = json.loads(response["content"][0]["text"])
            if isinstance(payload, dict):
                response["structuredContent"] = payload
                if payload.get("ok") is False and "error" in payload:
                    response["isError"] = True
        return response
