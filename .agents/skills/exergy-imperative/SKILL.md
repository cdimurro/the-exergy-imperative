---
name: exergy-imperative
description: Run progressive-fidelity thermodynamic exergy, material design, thermal pinch, system design, emissions, public-health benefit screening, circularity, and project economics workflows via the 18 exergy-imperative MCP tools.
---

# Exergy Imperative Agent Skill (Layer 4 — 18 MCP Tools)

Use this skill to analyze energy quality, materials, thermal integration,
systems, environmental impacts, public health, and project economics using the
data you already have.

## Tool Selection (18 MCP Tools)

- **Discovery & Recipes**:
  - `capabilities`: List workflows, input contracts, output schemas, and safety rules.
  - `inspect_catalog`: Browse bundled `profiles`, `datasets`, `technology_packs`,
    `pack_coverage`, `health_factors`, `materials`, `system_models`, `byproducts`,
    `open_sources`, `workflow`, `search`, or fetch `live_lookup` open scientific data.
  - `run_workflow`: Validate (`validate-only`), preview (`dry-run`), or execute
    versioned JSON recipes without writing local files.
- **Core Progressive-Fidelity Engineering & Economics**:
  - `calculate_exergy`: Assess a carrier, service, or technology (`F0` upward).
  - `assess_process`: Integrated process exergy, emissions, opportunities, and economics.
  - `analyze_system`: Connected-component energy and exergy accounting.
  - `analyze_material_balance`: Mass, composition, and chemical exergy accounting.
  - `evaluate_project_economics`: Project cash flows, NPV, IRR, MIRR, payback, levelized costs, and marginal abatement cost.
  - `evaluate_stranded_asset_tool`: Straight-line undepreciated value and net stranded capital cost across retirement years.
- **Environmental Impacts & Human Health**:
  - `screen_impacts`: Greenhouse gas (`CO2e20`/`CO2e100`) and pollutant inventory screening.
  - `estimate_public_health_benefits`: Sourced U.S. EPA regional monetized outdoor-air health benefit ranges.
  - `assess_biosphere_impact_tool`: Thermal reject, carbon restoration work, and land impacts in physical units.
  - `screen_restoration_option_tool`: Second-Law efficiency and unit cost screening for restoration interventions.
- **Design Optimization & Circularity**:
  - `optimize_exergy_matching_tool`: Rank supply options by destroyed exergy and generated entropy.
  - `optimize_material_design`: Ashby material selection (+ optional live OPTIMADE crystals), composite bounds, and thermal stacks.
  - `optimize_thermal_pinch`: Linnhoff Problem Table pinch analysis (including piecewise/phase-change streams and HEN targets).
  - `optimize_system_design`: Parametric optimization across 30 Second-Law system models, bottleneck diagnosis, and combustion exergy balances.
  - `screen_material_circularity_tool`: Virgin vs. secondary recovery exergy or 18 industrial byproduct valorization pathways.

## Core Rules

1. Keep energy quantity, exergy quality, GHG emissions, pollutant hazards,
   public-health screening ranges, and project economics strictly separate.
2. Preserve units, HHV/LHV basis, boundaries, source versions, warnings, and
   Fidelity Tiers; never present screening defaults as site measurements.
3. For file exports (HTML, PDF, Excel), use the local `exergy` CLI or Python API;
   MCP recipe tools never write files.
