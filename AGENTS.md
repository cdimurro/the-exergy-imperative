# Agent guide

<!-- BEGIN OWNER AMBITION POLICY 2026-10-16 -->
## Ambitious exploration and independent verification

Standing owner direction (2026-10-16): preserve the full scientific, engineering,
and product ambition. A pilot, current scaffold, available tool or narrow evidence
base is a starting point, not a ceiling on the objective. Do not silently replace
the requested goal with a smaller, more comfortable one. A bounded milestone must
explain how it advances the larger objective; scaffolding or calibration alone
does not complete that objective.

### Exploration: seek mechanisms and valuable uncertainty

- When asked to discover, invent, design or find a high-upside path, first generate
  mechanisms that could succeed. State the central hypothesis directly, label its
  evidential status, and explain why it could bypass a known obstacle. Do not
  substitute a catalogue of difficulties or hedge the idea into a triviality.
- For open-ended problems, retain a small portfolio of mechanistically distinct
  approaches, normally at least three when useful, including a high-upside route
  and a practical comparator. Do not pad the portfolio with paraphrases or force
  this format onto a simple fixed calculation or edit.
- For each serious candidate, state its potential impact, technical mechanism,
  minimal assumptions, strongest skeptical objection, and cheapest discriminating
  calculation, simulation, experiment or observation. Identify what evidence would
  raise or lower its plausibility. Compare impact, plausibility, information gain,
  cost and reversibility explicitly; rough expected-value rankings are heuristics,
  not calibrated probabilities or guarantees.
- Keep an Ambition Frontier separate from the Execution Frontier. Missing data,
  low current readiness, high cost or an unavailable verifier can defer execution
  without erasing a valuable hypothesis. Turn obstacles into named engineering
  tasks, mathematical obligations or measurement needs where possible. A missing
  proof or low confidence is not disproof; a kill needs a concrete contradiction,
  counterexample, demonstrated failure mechanism or verified prior-art subsumption.
- Accept bounded, reversible failures in authorized local reasoning, prototypes
  and simulations as information. Preserve failed attempts and update the affected
  assumptions or mechanism. Continue useful authorized work; do not reduce the
  owner's long-term ambition just to avoid the possibility of being wrong.

### Verification: independently assess the strongest proposal

- Generate candidates and assess their evidence in separate passes, using fresh
  contexts or independent procedures where practical. A proposal is not a
  certified result. Critique the strongest actual mechanism rather than rewriting
  it into an easier, less consequential claim before testing it.
- Use source-backed derivations, appropriate numerical/formal tools, dimensional
  and boundary checks, sensitivity analysis, controls and independent evidence.
  Model agreement, fluent prose, a successful process or a passing software test
  alone does not establish scientific truth or real-world safety.
- Separate supported conclusions under stated assumptions from conditional,
  speculative, unresolved and falsified statements. State the strongest conclusion
  the evidence supports, without inflating it or deflating a real result. An
  uncertified high-upside candidate remains available for investigation.

### Safety-critical decisions: verification governs reliance and execution

- A bridge's structural integrity, load-bearing equipment, hazardous physical
  operations, medical decisions, security-sensitive changes and irreversible
  financial commitments require the applicable standards, qualified review,
  validated inputs/calculations, uncertainty bounds and existing authorization.
  Exploratory enthusiasm must not certify safety, waive controls or operate assets.
- If required evidence is missing, withhold certification or unsafe execution,
  name the exact missing evidence and pursue useful non-operational analysis.
  Do not promise absolute empirical certainty or zero risk. Confidence must match
  the actual validated scope, loads, conditions, failure modes and residual risk.
- This posture does not change scientific eligibility thresholds, evidence gates,
  frozen benchmarks, held-out data rules, model/delegation policies, spending
  limits, permissions or deployment/release authority. Preserve project-specific
  execution boundaries. Do not weaken a verifier to make an ambitious idea pass.

Report the ambitious objective, candidate mechanisms, decisive next test and
currently verified results distinctly. Certification status describes present
evidence; it must not silently become an ambition ceiling.

### Application in this project

Explore higher-value engineering mechanisms and progressive-fidelity workflows while keeping energy, exergy, emissions, hazards and economics distinct. Preserve fidelity tiers, source applicability and agent recipe contracts; screening defaults and pollutant inventories are not site-specific measurements, exposure assessments or safety certification.
<!-- END OWNER AMBITION POLICY 2026-10-16 -->


These instructions apply to the entire repository.

## Purpose

`exergy-imperative` is a progressive-fidelity engineering library. Preserve the
distinction between energy quantity, exergy quality, emissions, pollutant
hazards, and economics. Screening defaults must never be presented as
measurements or site-specific design results.

## Development setup

```bash
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check src tests examples scripts
python -m ruff format --check src tests examples scripts
```

Before release-related work, also run:

```bash
python -m pytest --cov=exergy_imperative --cov-report=term-missing
python examples/quickstart.py
python examples/engineering_workflows.py
python -m build
python -m twine check dist/*
```

## Stable public surfaces

- Python imports exported from `exergy_imperative.__init__`.
- Existing `exergy` CLI commands and their exit codes.
- Agent recipe contract version `1.0` in `exergy_imperative.agent`.
- Packaged JSON Schemas under `src/exergy_imperative/data/schemas`.
- MCP tools created by `exergy_imperative.mcp_server.create_mcp_server`.

Changes to these surfaces must remain backward compatible within the current
minor version or be accompanied by a documented version change, schema update,
and regression tests.

## Agent-native workflow

Use `list_capabilities()` or `exergy capabilities --json` before constructing
an unfamiliar recipe. Prefer this sequence:

1. `validate-only` for contract validation without calculations or writes.
2. `dry-run` to calculate and inspect defaults while suppressing file writes.
3. `execute` only when the caller explicitly requested calculation and any
   output paths.

Agent errors must retain stable codes, corrective hints, and suggested fields.
Standard output in JSON mode and MCP stdio output must never contain logs or
informal prose.

## Scientific and data rules

- Preserve units, HHV/LHV basis, boundaries, source versions, warnings, and
  Fidelity Tiers.
- Reject nonfinite numbers and ambiguous absolute-versus-normalized inventories.
- Do not silently substitute an unknown geography, profile, year, or unit.
- Add a source, license, applicable boundary, range, and tests for new defaults.
- Do not commit proprietary IEA, Energy Institute, or other restricted source
  data. Local adapters may contain field mappings but no publisher values.
- Pollutant outputs are inventory and hazard screens unless a dedicated,
  sourced exposure model is explicitly implemented.

## Change checklist

- Add focused tests for successful results, invalid inputs, serialization, and
  agent error recovery.
- Update capability metadata and schemas when a workflow changes.
- Test MCP behavior through the in-memory JSON-RPC `Server` (`handle_message`
  and `run_stdio`); do not open a port in unit tests.
- Keep the base package dependency-light. Optional data, report, property, and
  MCP dependencies belong in their extras.
- Never add implicit network access or file writes to recipe dry-run or
  validate-only modes.
