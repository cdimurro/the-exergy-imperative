"""Optional Model Context Protocol server for exergy-imperative workflows.

The server speaks the shared zero-dependency stdlib MCP kit over stdio. It is
installable on its own: when the Exergy Lab monorepo is not importable, the
bundled fallback keeps the same JSON-RPC contract with no third-party package.
"""

from __future__ import annotations

import argparse
from typing import Any, Mapping, Sequence

try:  # monorepo / editable install: one shared zero-dependency kit
    from exergy_analyst.mcp_kit import Server
except ImportError:  # pragma: no cover - standalone install outside the monorepo
    from ._mcp_fallback import Server

from .agent import LIBRARY_VERSION, error_response, safe_run_recipe
from .agent import describe_workflow as describe_workflow_contract
from .agent import list_capabilities as agent_capabilities
from .agent import search_capabilities as search_agent_capabilities
from .biosphere import assess_biosphere_impact as _assess_biosphere_impact
from .circularity import screen_material_circularity as _screen_material_circularity
from .datasets import list_datasets
from .health import list_health_benefit_factors
from .matching import SupplyCandidate, optimize_exergy_matching
from .packs import bundled_technology_pack_info, technology_pack_coverage
from .registry import DEFAULT_REGISTRY

INSTRUCTIONS = (
    "Use these deterministic tools for exergy, emissions, public-health screening, "
    "economic, engineering, data-normalization, and report workflows. Start with "
    "capabilities or describe_workflow when input requirements are unclear. Use "
    "validate-only before unfamiliar recipes and dry-run before requesting file outputs."
)
_RECIPE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["inputs"],
    "properties": {
        "inputs": {"type": "object"},
        "mode": {"type": "string", "default": "execute"},
    },
}
# name -> (workflow id, one-line description) for the uniform recipe tools.
_RECIPE_TOOLS: tuple[tuple[str, str, str], ...] = (
    (
        "calculate_exergy",
        "assessment",
        "Assess a carrier, service, or technology with progressive-fidelity exergy accounting.",
    ),
    (
        "assess_process",
        "process-assessment",
        "Run an integrated process exergy, impact, opportunity, and economic assessment.",
    ),
    (
        "screen_impacts",
        "impacts",
        "Screen greenhouse gases and pollutant inventories with health context.",
    ),
    (
        "estimate_public_health_benefits",
        "health-benefits",
        "Apply sourced EPA regional ranges for monetized outdoor-air health benefits.",
    ),
    (
        "evaluate_project_economics",
        "economics",
        "Calculate project cash flow, payback, levelized costs, and abatement economics.",
    ),
    (
        "analyze_system",
        "system-analysis",
        "Account for energy and exergy across arbitrary connected components.",
    ),
    (
        "analyze_system_timeseries",
        "system-timeseries",
        "Aggregate chronological system records supplied as interval quantities.",
    ),
    (
        "analyze_material_balance",
        "material-balance",
        "Account for mass, composition, and explicitly supplied chemical exergy.",
    ),
    (
        "evaluate_technology_model",
        "technology-model",
        "Evaluate a registered explicit-performance technology model.",
    ),
    (
        "estimate_technology_intensity",
        "technology-intensity",
        "Estimate process energy from a sourced mass-normalized pack prior.",
    ),
    (
        "estimate_technology_performance",
        "technology-performance",
        "Estimate energy output without silently assuming an exergy factor.",
    ),
)


def _recipe(workflow: str, inputs: Mapping[str, Any], mode: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "workflow": workflow,
        "mode": mode,
        "inputs": dict(inputs),
    }


def _recipe_handler(workflow: str) -> Any:
    def run(inputs: dict[str, Any], mode: str = "execute") -> dict[str, Any]:
        return safe_run_recipe(_recipe(workflow, inputs, mode))

    return run


def create_mcp_server() -> Server:
    """Create the MCP server without starting a transport."""

    server = Server(
        "exergy-imperative", version=LIBRARY_VERSION, instructions=INSTRUCTIONS
    )
    for name, workflow, description in _RECIPE_TOOLS:
        server.add_tool(
            name,
            _recipe_handler(workflow),
            description=description,
            input_schema=_RECIPE_SCHEMA,
        )

    @server.tool()
    def capabilities() -> dict[str, Any]:
        """List workflows, input contracts, output schemas, and safety behavior."""

        return agent_capabilities()

    @server.tool()
    def describe_workflow(name: str) -> dict[str, Any]:
        """Describe one workflow's accepted inputs, defaults, and outputs."""

        try:
            return {
                "schema_version": "1.0",
                "ok": True,
                "workflow": describe_workflow_contract(name),
            }
        except Exception as exc:
            return error_response(exc, command="describe_workflow")

    @server.tool()
    def search_capabilities(
        query: str, kind: str = "auto", limit: int = 10
    ) -> dict[str, Any]:
        """Find applicable workflows, profiles, components, packs, and schemas."""

        try:
            return search_agent_capabilities(query, kind=kind, limit=limit)
        except Exception as exc:
            return error_response(exc, command="search_capabilities")

    @server.tool()
    def run_workflow(recipe: dict[str, Any], mode: str | None = None) -> dict[str, Any]:
        """Run any stable exergy-imperative recipe in execute, dry-run, or validate-only mode."""

        return safe_run_recipe(recipe, mode=mode)

    @server.tool()
    def public_health_benefit_factors(
        region: str | None = None,
        project_type: str | None = None,
        include_unavailable: bool = True,
    ) -> dict[str, Any]:
        """List sourced EPA regional benefit ranges and unavailable combinations."""

        try:
            return {
                "schema_version": "1.0",
                "factors": [
                    item.to_dict()
                    for item in list_health_benefit_factors(
                        region=region,
                        project_type=project_type,
                        include_unavailable=include_unavailable,
                    )
                ],
            }
        except Exception as exc:
            return error_response(exc, command="public_health_benefit_factors")

    @server.tool()
    def normalize_dataset(
        records: list[dict[str, Any]],
        mapping: dict[str, Any] | None = None,
        required: list[str] | None = None,
        timezone: str | None = None,
        missing_policy: str | None = None,
    ) -> dict[str, Any]:
        """Infer or apply a mapping and normalize in-memory industrial records."""

        inputs: dict[str, Any] = {"records": records, "include_records": True}
        for key, value in (
            ("mapping", mapping),
            ("required", required),
            ("timezone", timezone),
            ("missing_policy", missing_policy),
        ):
            if value is not None:
                inputs[key] = value
        return safe_run_recipe(_recipe("normalize-records", inputs, "execute"))

    @server.tool()
    def validate_technology_pack(
        pack: dict[str, Any] | str, mode: str = "execute"
    ) -> dict[str, Any]:
        """Validate an inline, bundled, or explicitly named local technology pack."""

        return safe_run_recipe(
            _recipe("technology-pack-validation", {"pack": pack}, mode)
        )

    @server.tool()
    def generate_report(
        recipe: dict[str, Any], outputs: dict[str, str]
    ) -> dict[str, Any]:
        """Execute a recipe and write only the explicitly requested report paths."""

        payload = dict(recipe)
        payload["outputs"] = dict(outputs)
        payload["mode"] = "execute"
        return safe_run_recipe(payload, mode="execute")

    @server.tool()
    def list_profiles(category: str | None = None) -> dict[str, Any]:
        """List bundled carrier, service, technology, or reference profiles."""

        try:
            return {
                "schema_version": "1.0",
                "ok": True,
                "category": category,
                "profiles": [
                    item.to_dict() for item in DEFAULT_REGISTRY.list(category)
                ],
            }
        except Exception as exc:
            return error_response(exc, command="list_profiles")

    @server.tool()
    def public_datasets() -> dict[str, Any]:
        """List opt-in public-data connectors, local adapters, and source terms."""

        return {
            "schema_version": "1.0",
            "datasets": [item.to_dict() for item in list_datasets()],
        }

    @server.tool()
    def technology_packs() -> dict[str, Any]:
        """List bundled data-only domain packs and their default policy."""

        return {"schema_version": "1.0", "packs": list(bundled_technology_pack_info())}

    @server.tool()
    def technology_pack_default_coverage(pack: str) -> dict[str, Any]:
        """Show which pack technologies have sourced defaults and which need inputs."""

        try:
            return technology_pack_coverage(pack)
        except Exception as exc:
            return error_response(exc, command="technology_pack_default_coverage")

    @server.tool()
    def optimize_exergy_matching_tool(
        demand_energy_mwh: float,
        demand_temp_c: float,
        candidates: list[dict[str, Any]] | None = None,
        return_temp_c: float | None = None,
        ambient_temp_c: float = 20.0,
        baseline_name: str | None = None,
    ) -> dict[str, Any]:
        """Rank supply options by destroyed exergy and generated entropy.

        Omit candidates to use the built-in screening defaults.
        """

        try:
            pool = (
                [SupplyCandidate(**item) for item in candidates]
                if candidates is not None
                else None
            )
            return optimize_exergy_matching(
                demand_energy_mwh,
                demand_temp_c,
                pool,
                return_temp_c=return_temp_c,
                ambient_temp_c=ambient_temp_c,
                baseline_name=baseline_name,
            ).as_dict()
        except Exception as exc:
            return error_response(exc, command="optimize_exergy_matching")

    @server.tool()
    def screen_material_circularity_tool(
        material_code: str,
        mass_tonnes: float,
        virgin_grade_wt_pct: float,
        secondary_grade_wt_pct: float,
        molar_mass_g_per_mol: float,
        reduction_gibbs_mj_per_kg: float = 0.0,
        virgin_second_law_eff: float = 0.10,
        secondary_second_law_eff: float = 0.25,
        grid_emission_tco2e_per_mwh: float = 0.35,
        ambient_temp_c: float = 20.0,
    ) -> dict[str, Any]:
        """Compare virgin refining with secondary recovery exergy and emissions."""

        try:
            return _screen_material_circularity(
                material_code,
                mass_tonnes,
                virgin_grade_wt_pct=virgin_grade_wt_pct,
                secondary_grade_wt_pct=secondary_grade_wt_pct,
                molar_mass_g_per_mol=molar_mass_g_per_mol,
                reduction_gibbs_mj_per_kg=reduction_gibbs_mj_per_kg,
                virgin_second_law_eff=virgin_second_law_eff,
                secondary_second_law_eff=secondary_second_law_eff,
                grid_emission_tco2e_per_mwh=grid_emission_tco2e_per_mwh,
                ambient_temp_c=ambient_temp_c,
            ).as_dict()
        except Exception as exc:
            return error_response(exc, command="screen_material_circularity")

    @server.tool()
    def assess_biosphere_impact_tool(
        thermal_reject_mwh: float = 0.0,
        reject_temp_c: float | None = None,
        receiving_water_temp_c: float = 15.0,
        receiving_water_limit_c: float = 25.0,
        water_flow_m3_per_s: float | None = None,
        co2_emitted_tonnes: float = 0.0,
        restoration_dac_mwh_ex_per_tco2: float = 1.5,
        land_disturbed_km2: float = 0.0,
        biome_solar_npp_mwh_ex_per_km2_yr: float | None = None,
        ambient_temp_c: float = 20.0,
    ) -> dict[str, Any]:
        """Assess thermal, carbon, and land consequences in physical units only."""

        try:
            return _assess_biosphere_impact(
                thermal_reject_mwh=thermal_reject_mwh,
                reject_temp_c=reject_temp_c,
                receiving_water_temp_c=receiving_water_temp_c,
                receiving_water_limit_c=receiving_water_limit_c,
                water_flow_m3_per_s=water_flow_m3_per_s,
                co2_emitted_tonnes=co2_emitted_tonnes,
                restoration_dac_mwh_ex_per_tco2=restoration_dac_mwh_ex_per_tco2,
                land_disturbed_km2=land_disturbed_km2,
                biome_solar_npp_mwh_ex_per_km2_yr=biome_solar_npp_mwh_ex_per_km2_yr,
                ambient_temp_c=ambient_temp_c,
            ).as_dict()
        except Exception as exc:
            return error_response(exc, command="assess_biosphere_impact")

    return server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exergy-mcp",
        description="Serve exergy-imperative tools over Model Context Protocol.",
    )
    parser.add_argument("--version", action="version", version=LIBRARY_VERSION)
    parser.add_argument("--transport", choices=("stdio",), default="stdio")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Start the MCP server; stdio is the only transport the shared kit speaks."""

    build_parser().parse_args(argv)
    return create_mcp_server().run_stdio()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
