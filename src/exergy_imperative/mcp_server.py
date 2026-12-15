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
from .biosphere import screen_restoration_option as _screen_restoration_option
from .circularity import screen_material_circularity as _screen_material_circularity
from .datasets import list_datasets
from .economics import stranded_asset_value as _stranded_asset_value
from .economics import stranded_cost_sensitivity as _stranded_cost_sensitivity
from .health import list_health_benefit_factors
from .matching import SupplyCandidate, optimize_exergy_matching
from .material_catalog import list_material_catalog
from .material_design import optimize_material_design as _optimize_material_design
from .packs import bundled_technology_pack_info, technology_pack_coverage
from .pinch import optimize_thermal_pinch as _optimize_thermal_pinch
from .registry import DEFAULT_REGISTRY
from .system_design import (
    list_system_design_models,
)
from .system_design import (
    optimize_system_design as _optimize_system_design,
)

INSTRUCTIONS = (
    "Use these 18 deterministic scientific engineering tools for material design "
    "(Ashby/composite/thermal-stack Pareto optimization), Linnhoff thermal pinch "
    "analysis, parametric system/cycle/electrochemical/synfuel/biofuel design "
    "optimization, exergy matching, circularity, biosphere restoration, stranded "
    "capital, emissions, public-health screening, and project economics. Use "
    "inspect_catalog (kind=profiles|datasets|technology_packs|pack_coverage|"
    "health_factors|materials|system_models|workflow|search) and capabilities for "
    "discovery, and run_workflow (with optional outputs) for recipes and reports."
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
        "analyze_material_balance",
        "material-balance",
        "Account for mass, composition, and explicitly supplied chemical exergy.",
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
    """Create the 18-tool MCP server without starting a transport."""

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
    def run_workflow(
        recipe: dict[str, Any],
        mode: str | None = None,
        outputs: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run any stable exergy-imperative recipe (or write requested report outputs)."""

        payload = dict(recipe)
        effective_mode = mode
        if outputs is not None:
            payload["outputs"] = dict(outputs)
            if effective_mode is None:
                effective_mode = "execute"
        return safe_run_recipe(payload, mode=effective_mode)

    @server.tool()
    def inspect_catalog(
        kind: str,
        category: str | None = None,
        pack: str | None = None,
        region: str | None = None,
        project_type: str | None = None,
        include_unavailable: bool = True,
        name: str | None = None,
        query: str | None = None,
        search_kind: str = "auto",
        domain: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Inspect bundled catalogs, materials, system models, workflow contracts, or search capabilities.

        kind must be one of: profiles, datasets, technology_packs, pack_coverage,
        health_factors, materials, system_models, workflow, search.
        """

        try:
            selected = kind.strip().lower()
            if selected == "profiles":
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "profiles",
                    "category": category,
                    "profiles": [
                        item.to_dict() for item in DEFAULT_REGISTRY.list(category)
                    ],
                }
            if selected == "datasets":
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "datasets",
                    "datasets": [item.to_dict() for item in list_datasets()],
                }
            if selected == "technology_packs":
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "technology_packs",
                    "packs": list(bundled_technology_pack_info()),
                }
            if selected == "pack_coverage":
                if not pack:
                    raise ValueError("pack is required when kind='pack_coverage'")
                payload = dict(technology_pack_coverage(pack))
                payload["kind"] = "pack_coverage"
                return payload
            if selected == "health_factors":
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "health_factors",
                    "factors": [
                        item.to_dict()
                        for item in list_health_benefit_factors(
                            region=region,
                            project_type=project_type,
                            include_unavailable=include_unavailable,
                        )
                    ],
                }
            if selected == "materials":
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "materials",
                    "category": category,
                    "materials": list_material_catalog(category=category),
                }
            if selected == "system_models":
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "system_models",
                    "domain": domain,
                    "models": list_system_design_models(domain=domain),
                }
            if selected == "workflow":
                if not name:
                    raise ValueError("name is required when kind='workflow'")
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "kind": "workflow",
                    "workflow": describe_workflow_contract(name),
                }
            if selected == "search":
                if not query:
                    raise ValueError("query is required when kind='search'")
                payload = dict(
                    search_agent_capabilities(query, kind=search_kind, limit=limit)
                )
                payload["kind"] = "search"
                return payload
            raise ValueError(
                "kind must be one of: profiles, datasets, technology_packs, "
                "pack_coverage, health_factors, materials, system_models, workflow, search"
            )
        except Exception as exc:
            return error_response(exc, command="inspect_catalog")

    @server.tool()
    def optimize_exergy_matching_tool(
        demand_energy_mwh: float,
        demand_temp_c: float,
        candidates: list[dict[str, Any]] | None = None,
        return_temp_c: float | None = None,
        ambient_temp_c: float = 20.0,
        baseline_name: str | None = None,
    ) -> dict[str, Any]:
        """Rank supply options by destroyed exergy and generated entropy."""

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

    @server.tool()
    def screen_restoration_option_tool(
        intervention_type: str,
        target_quantity: float,
        theoretical_min_mwh_ex_per_unit: float,
        empirical_mwh_ex_per_unit: float,
        unit_label: str,
        capex_usd: float = 0.0,
        opex_usd_per_yr: float = 0.0,
        ambient_temp_c: float = 20.0,
    ) -> dict[str, Any]:
        """Screen Second-Law efficiency, entropy generation, and unit capex/opex of a restoration intervention."""

        try:
            return _screen_restoration_option(
                intervention_type,
                target_quantity,
                theoretical_min_mwh_ex_per_unit=theoretical_min_mwh_ex_per_unit,
                empirical_mwh_ex_per_unit=empirical_mwh_ex_per_unit,
                unit_label=unit_label,
                capex_usd=capex_usd,
                opex_usd_per_yr=opex_usd_per_yr,
                ambient_temp_c=ambient_temp_c,
            ).as_dict()
        except Exception as exc:
            return error_response(exc, command="screen_restoration_option")

    @server.tool()
    def evaluate_stranded_asset_tool(
        capital_cost: float,
        commissioning_year: int,
        planned_life_years: int,
        retirement_year: int | None = None,
        retirement_years: list[int] | None = None,
        residual_value: float = 0.0,
        recoverable_value: float = 0.0,
        decommissioning_cost: float = 0.0,
        currency: str = "USD",
    ) -> dict[str, Any]:
        """Quantify undepreciated book value and net stranded capital cost for one or more retirement years."""

        try:
            if retirement_years is not None:
                cases = _stranded_cost_sensitivity(
                    retirement_years,
                    capital_cost=capital_cost,
                    commissioning_year=commissioning_year,
                    planned_life_years=planned_life_years,
                    residual_value=residual_value,
                    recoverable_value=recoverable_value,
                    decommissioning_cost=decommissioning_cost,
                    currency=currency,
                )
                return {
                    "schema_version": "1.0",
                    "ok": True,
                    "cases": [case.to_dict() for case in cases],
                }
            if retirement_year is None:
                raise ValueError("Provide either retirement_year or retirement_years.")
            case = _stranded_asset_value(
                capital_cost=capital_cost,
                commissioning_year=commissioning_year,
                retirement_year=retirement_year,
                planned_life_years=planned_life_years,
                residual_value=residual_value,
                recoverable_value=recoverable_value,
                decommissioning_cost=decommissioning_cost,
                currency=currency,
            )
            return {"schema_version": "1.0", "ok": True, **case.to_dict()}
        except Exception as exc:
            return error_response(exc, command="evaluate_stranded_asset")

    @server.tool()
    def optimize_material_design(
        mode: str = "selection",
        objective: str = "stiff_beam",
        custom_exponents: dict[str, float] | None = None,
        candidates: list[dict[str, Any]] | None = None,
        category: str | None = None,
        constraints: dict[str, Any] | None = None,
        recycled_content_fraction: float = 0.0,
        operational_exergy_mj_per_kg: float = 0.0,
        matrix: dict[str, Any] | None = None,
        reinforcement: dict[str, Any] | None = None,
        volume_fractions: list[float] | None = None,
        halpin_tsai_xi: float = 2.0,
        layers: list[dict[str, Any]] | None = None,
        heat_load_w: float = 100.0,
        area_m2: float = 0.01,
        ambient_temp_c: float = 20.0,
        convection_h_w_m2k: float = 500.0,
        max_hot_temp_c: float | None = None,
    ) -> dict[str, Any]:
        """Optimize material selection (Ashby indices + lifecycle exergy Pareto), composite Voigt/Reuss/Halpin-Tsai bounds, or multi-layer thermal stacks."""

        try:
            return _optimize_material_design(
                mode=mode,
                objective=objective,
                custom_exponents=custom_exponents,
                candidates=candidates,
                category=category,
                constraints=constraints,
                recycled_content_fraction=recycled_content_fraction,
                operational_exergy_mj_per_kg=operational_exergy_mj_per_kg,
                matrix=matrix,
                reinforcement=reinforcement,
                volume_fractions=volume_fractions,
                halpin_tsai_xi=halpin_tsai_xi,
                layers=layers,
                heat_load_w=heat_load_w,
                area_m2=area_m2,
                ambient_temp_c=ambient_temp_c,
                convection_h_w_m2k=convection_h_w_m2k,
                max_hot_temp_c=max_hot_temp_c,
            )
        except Exception as exc:
            return error_response(exc, command="optimize_material_design")

    @server.tool()
    def optimize_thermal_pinch(
        streams: list[dict[str, Any]],
        delta_t_min_c: float = 10.0,
        ambient_temp_c: float = 20.0,
        hot_utility_temp_c: float | None = None,
        cold_utility_temp_c: float | None = None,
        delta_t_min_sweep_c: list[float] | None = None,
    ) -> dict[str, Any]:
        """Run exact Linnhoff Pinch Analysis, Grand Composite Curve, across-pinch heat pump check, and delta-T_min exergy-vs-area sweep."""

        try:
            return _optimize_thermal_pinch(
                streams,
                delta_t_min_c=delta_t_min_c,
                ambient_temp_c=ambient_temp_c,
                hot_utility_temp_c=hot_utility_temp_c,
                cold_utility_temp_c=cold_utility_temp_c,
                delta_t_min_sweep_c=delta_t_min_sweep_c,
            )
        except Exception as exc:
            return error_response(exc, command="optimize_thermal_pinch")

    @server.tool()
    def optimize_system_design(
        mode: str = "parametric",
        model: str | None = None,
        params: dict[str, Any] | None = None,
        param_grid: dict[str, list[float]] | None = None,
        constraints: dict[str, Any] | None = None,
        components: list[dict[str, Any]] | None = None,
        ambient_temp_c: float = 20.0,
    ) -> dict[str, Any]:
        """Optimize thermal/power, electrochemical/electronics, and synthetic/biofuel system designs (parametric Pareto + sensitivities) or diagnose flowsheet bottlenecks."""

        try:
            return _optimize_system_design(
                mode=mode,
                model=model,
                params=params,
                param_grid=param_grid,
                constraints=constraints,
                components=components,
                ambient_temp_c=ambient_temp_c,
            )
        except Exception as exc:
            return error_response(exc, command="optimize_system_design")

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
