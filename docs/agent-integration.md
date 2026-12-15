# Agent integration

`exergy-imperative` exposes the same deterministic scientific calculations
through Python recipes, a JSON CLI, and an optional Model Context Protocol
server. The agent layer does not duplicate equations or factor data; it calls
the reviewed public library APIs and returns versioned, machine-readable
contracts.

## Install

The recipe, JSON CLI, and zero-dependency stdio MCP server (`exergy-mcp`) are
all included in the base package. The `[mcp]` extra remains accepted for
backward compatibility:

```bash
python -m pip install exergy-imperative
```

Add `data`, `reports`, or `properties` when Excel/Parquet readers, PDF reports,
or CoolProp calculations are required:

```bash
python -m pip install "exergy-imperative[mcp,data,reports,properties]"
```

## Discover before calling

```bash
exergy capabilities --json
exergy search "ground source heat pump" --json
exergy describe process-assessment --kind workflow --json
exergy describe steam --kind process --json
exergy schema agent-recipe --json
```

The capability document lists every workflow, alias, input schema, default,
output schema, supported export format, and safety behavior. It is also
available in Python:

```python
import exergy_imperative as xi

capabilities = xi.list_capabilities()
matches = xi.search_capabilities("battery storage")
material_matches = xi.search_capabilities("cement clinker", kind="material")
process_contract = xi.describe_workflow("process-assessment")
```

When no named technology matches, search returns the nearest named options and
the generic `system-analysis` fallback. It never invents a profile match.

## Stable recipe contract

```json
{
  "schema_version": "1.0",
  "workflow": "process-assessment",
  "inputs": {
    "template": "steam",
    "energy": 10000,
    "unit": "MWh",
    "country": "USA"
  },
  "outputs": {
    "html": "output/steam.html",
    "json": "output/steam.json"
  }
}
```

Run it from Python:

```python
response = xi.run_recipe(recipe, mode="dry-run")
payload = response.to_dict()
```

Or from the CLI:

```bash
exergy run examples/agent_process_recipe.json --validate-only --json
exergy run examples/agent_process_recipe.json --dry-run --json
exergy run examples/agent_process_recipe.json --json
```

Modes have strict behavior:

- `validate-only` checks workflow names, fields, required inputs, JSON types
  (including dynamic object values), enum values, output formats, and paths.
  It does not calculate or write. Numeric ranges and engineering constraints
  are checked during `dry-run`; preflight is not full JSON Schema validation.
- `dry-run` performs calculations so the agent can inspect selected profiles,
  assumptions, warnings, Fidelity Tier, and refinements. It never writes files.
- `execute` performs the calculation and writes only the output paths explicitly
  included in the recipe.

Recipe workflows never make implicit network requests. NASA POWER access
remains an explicit human or application action outside the generic dispatcher.

## Response and error envelopes

Successful recipe responses contain:

```json
{
  "schema_version": "1.0",
  "contract": "exergy-agent-response",
  "ok": true,
  "workflow": "assessment",
  "mode": "dry-run",
  "artifacts": [],
  "result": {},
  "plan": {}
}
```

Recoverable errors contain stable codes and corrective information:

```json
{
  "schema_version": "1.0",
  "contract": "exergy-agent-response",
  "ok": false,
  "error": {
    "code": "MISSING_ENERGY_BASIS",
    "message": "Absolute mass inputs require an explicit energy quantity.",
    "retryable": false,
    "suggested_fields": ["energy", "unit"],
    "hint": "For a normalized result, use per-MWh factor inputs."
  }
}
```

In CLI JSON mode, standard output contains only successful JSON. Structured
errors are written to standard error, and invalid input returns exit code 2.

## MCP server

Start the local stdio server with:

```bash
exergy-mcp
```

A generic MCP host configuration is:

```json
{
  "mcpServers": {
    "exergy-imperative": {
      "command": "exergy-mcp",
      "args": ["--transport", "stdio"]
    }
  }
}
```

The server is stdio-only. Use `tools/list` or the `mcp.tools` entry from
`capabilities` for the current registration, annotations, and negotiated
schemas. The 18 tools include:

- Discovery and recipes: `capabilities`, `inspect_catalog`, `run_workflow`
- Recipe wrappers: `calculate_exergy`, `assess_process`, `screen_impacts`,
  `estimate_public_health_benefits`, `evaluate_project_economics`,
  `analyze_system`, `analyze_material_balance`
- Engineering screens: `optimize_exergy_matching_tool`,
  `screen_material_circularity_tool`, `assess_biosphere_impact_tool`,
  `screen_restoration_option_tool`, `evaluate_stranded_asset_tool`,
  `optimize_material_design`, `optimize_thermal_pinch`, `optimize_system_design`

For example, call `inspect_catalog(kind="workflow", name="economics")` to
discover accepted economics inputs. Use `annual_other_benefits` for annual
monetary savings not modeled elsewhere, or `annual_energy_savings_mwh` and
`energy_price_per_mwh` for physical energy savings; do not count both for
the same stream. For normalization, call `run_workflow` with the
`normalize-records` recipe.

MCP revisions `2025-06-18` and `2025-11-25` get structured JSON alongside the
text response and output schemas where available. Domain errors in these
revisions carry `isError: true` and the same stable error envelope. Revisions
`2024-11-05` and `2025-03-26` keep the original text-only envelope, including
`ok: false` inside the JSON for domain errors.

## MCP side effects

MCP workflow tools never write artifacts. `execute` returns results in memory
and rejects nonempty `outputs`; use `exergy run` or Python `run_recipe` locally
for explicit exports. `validate-only` and `dry-run` accept output declarations
for preflight only and return no artifacts. Supply `outputs` in one place,
preferably inside `recipe`; the old top-level MCP argument is deprecated.
An explicit top-level `mode` overrides `recipe.mode`, but never grants write
permission. MCP calculations accept inline or bundled technology packs. Local
pack paths can be checked structurally in `validate-only` but are never read
by MCP; CLI and Python still accept explicitly supplied local paths.

Discovery, recipes, and most direct tools do not contact external services.
Three tools advertise `openWorldHint: true` and `readOnlyHint: false` because
specific branches can fetch remote data and cache the response:

- `inspect_catalog(kind="live_lookup")` contacts the chosen data provider.
  The bundled `datasets` and `open_sources` catalogs do not fetch data.
- `screen_material_circularity_tool` can send an unresolved material code to
  PubChem when `molar_mass_g_per_mol` is omitted. Explicit molar mass avoids
  this fallback; byproduct mode is local.
- `optimize_material_design` can send `live_materials` queries to the chosen
  OPTIMADE provider. Omit them to use only local candidates.

These branches can read and populate a per-user disk cache by default; this
is separate from artifact export. `use_cache=false` bypasses cache reads and
writes, not network requests. Do not send proprietary identifiers, queries,
or site coordinates to a live source without authorization.

## Byproduct screening and JSON reports

For a slag screen, use `screen_material_circularity_tool` with
`mode="byproduct"` and `pathway_id="ggbfs_slag_cement"`, or use the
`byproduct-valorization` recipe with the same pathway ID. The recipe supports
explicit local JSON export, with result schema `byproduct-valorization`.
`counterfactual_exergy_leverage_ratio` divides displaced virgin-production
exergy by waste chemical plus upgrading, drying, and transport exergy
(denominator floored at 10⁻⁹ MWh_ex/t). It is dimensionless, can exceed 1,
and is **not** a Second-Law efficiency. The unchanged
`valorization_exergy_efficiency` compatibility alias is deprecated and emits
a warning in the result. Use the separate net-exergy, emissions, and economic
outputs to compare impacts; the ratio is not a site-specific design result.

## Custom technologies and connected systems

Recipe contract `1.0` also includes additive `custom-assessment`,
`custom-process-assessment`, `system-analysis`, `system-timeseries`,
`material-balance`, `technology-model`, `technology-performance`,
`technology-intensity`, `technology-pack-validation`, and `capability-search`
workflows. Inline packs
are completely in memory. In local Python or CLI, a supplied local pack path
is read only during dry-run or execute; validate-only checks the recipe
structure without reading it. None of these workflows performs implicit
network access.

System records use interval energy quantities. Agents must not pass power
values without first converting them using an explicit interval. Storage
changes are signed and must reference a component whose kind is `storage`. See
[Connected systems and technology packs](systems-and-packs.md) for the complete
contract.

Material recipes use interval masses and explicit compositions. Agents should
start from a pack's material template, supply every listed feed, product, loss,
and inventory change, and use a source catalog for referenced measurements or
datasets. Missing chemical-exergy factors suppress that ledger rather than
triggering an assumed property lookup.
