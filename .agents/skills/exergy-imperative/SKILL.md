---
name: exergy-imperative
description: Run progressive-fidelity Exergy-Matching optimization, material circularity screening, biosphere and public-health hazard screening, and engineering workflows via the 15 exergy-imperative MCP tools.
---

# Exergy Imperative Agent Skill (Layer 4 — 15 MCP Tools)

Use this skill to rank engineering supply/demand matches, screen material
circularity and biosphere impacts, or execute multi-step engineering recipes.

## Tool Selection (15 Read-Only MCP Tools)

- **Direct engineering screens**: `optimize_exergy_matching_tool`,
  `screen_material_circularity_tool`, `assess_biosphere_impact_tool`,
  `public_health_benefit_factors`
- **Progressive-fidelity workflows**: `capabilities`, `search_capabilities`,
  `describe_workflow`, `run_workflow` (prefer `mode="validate-only"` or
  `"dry-run"` before `"execute"`)
- **Profiles, packs & datasets**: `list_profiles`, `public_datasets`,
  `technology_packs`, `technology_pack_default_coverage`,
  `validate_technology_pack`, `normalize_dataset`, `generate_report`

## Core Rules

1. Keep energy quantity, exergy quality, GHG emissions, pollutant hazards, and
   economics strictly separate; never present screening defaults as site
   measurements or exposure certification.
2. Preserve units, HHV/LHV basis, boundaries, source versions, and fidelity tiers.
3. Pass candidate intervention outcomes, capex, and hard safety/permit guardrails
   to `information-physics` (`evaluate_decision_policy` /
   `allocate_decision_portfolio`) for capital-allocation verdicts.
