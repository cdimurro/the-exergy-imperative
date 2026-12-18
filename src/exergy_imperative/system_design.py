"""Multi-component bottleneck diagnosis and parametric system design optimizer.

Provides two deterministic engineering design modes:
1. ``parametric``: Evaluates any of 18 Second-Law physics models across
   industrial thermal/power cycles, electrochemical/electronics loops, and
   synthetic/biofuel processes; sweeps a cartesian ``param_grid``, enforces hard
   engineering constraints, computes local finite-difference physical
   sensitivities, and returns the exact Pareto frontier plus unavoidable vs.
   avoidable exergy destruction.
2. ``diagnose``: Accepts arbitrary connected flowsheet component balances,
   computes Tsatsaronis unavoidable/avoidable exergy destruction and Van Gool
   Exergetic Improvement Potential IP_k = (1 - eta2_k) * X_D,k, and ranks
   components by highest actionable efficiency gain.
"""

from __future__ import annotations

import itertools
import math
from typing import Any, Mapping, Sequence

from ._reactive_exergy import analyze_combustion_exergy
from .system_design_clean_industry import CLEAN_INDUSTRY_SYSTEM_MODELS
from .system_design_fuels import FUEL_SYSTEM_MODELS
from .system_design_infrastructure import INFRASTRUCTURE_SYSTEM_MODELS
from .system_design_models import CORE_SYSTEM_MODELS

_K0 = 273.15
_MAX_GRID_POINTS = 512

ALL_SYSTEM_MODELS = {
    **CORE_SYSTEM_MODELS,
    **FUEL_SYSTEM_MODELS,
    **INFRASTRUCTURE_SYSTEM_MODELS,
    **CLEAN_INDUSTRY_SYSTEM_MODELS,
}


def list_system_design_models(domain: str | None = None) -> list[dict[str, Any]]:
    """List built-in parametric system design models, optionally filtered by domain."""

    wanted = domain.strip().lower() if domain else None
    rows: list[dict[str, Any]] = []
    for name, (dom, desc, defaults, _) in sorted(ALL_SYSTEM_MODELS.items()):
        if wanted and dom != wanted:
            continue
        rows.append(
            {
                "model": name,
                "domain": dom,
                "description": desc,
                "default_params": dict(defaults),
            }
        )
    return rows


def _passes_constraints(
    res: Mapping[str, Any], constraints: Mapping[str, Any]
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    flat: dict[str, float] = {}
    for k, v in res.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            flat[k] = float(v)
    for k, v in res.get("metrics", {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            flat[k] = float(v)

    for cname, limit in constraints.items():
        lim = float(limit)
        if cname.startswith("min_"):
            metric = cname[4:]
            if metric in flat and flat[metric] < lim:
                reasons.append(f"{metric} ({flat[metric]:.4g}) < {lim:.4g}")
        elif cname.startswith("max_"):
            metric = cname[4:]
            if metric in flat and flat[metric] > lim:
                reasons.append(f"{metric} ({flat[metric]:.4g}) > {lim:.4g}")
    return (not reasons), reasons


def _pareto_indices(points: Sequence[Mapping[str, Any]]) -> list[int]:
    """Non-dominated front: maximize exergetic_efficiency, minimize destruction, capex_proxy & emissions_proxy."""
    front: list[int] = []
    for i, a in enumerate(points):
        dominated = False
        for j, b in enumerate(points):
            if i == j:
                continue
            be = (
                b["exergetic_efficiency"] >= a["exergetic_efficiency"]
                and b["exergy_destruction_kw"] <= a["exergy_destruction_kw"]
                and b["capex_proxy_usd"] <= a["capex_proxy_usd"]
                and b["emissions_proxy_kgco2_hr"] <= a["emissions_proxy_kgco2_hr"]
            )
            sb = (
                b["exergetic_efficiency"] > a["exergetic_efficiency"]
                or b["exergy_destruction_kw"] < a["exergy_destruction_kw"]
                or b["capex_proxy_usd"] < a["capex_proxy_usd"]
                or b["emissions_proxy_kgco2_hr"] < a["emissions_proxy_kgco2_hr"]
            )
            if be and sb:
                dominated = True
                break
        if not dominated:
            front.append(i)
    return front


def _sensitivities(
    fn: Any,
    base_params: Mapping[str, float],
    t0_k: float,
    keys: Sequence[str],
) -> list[dict[str, Any]]:
    base = fn(base_params, t0_k)
    rows: list[dict[str, Any]] = []
    for k in keys:
        if k not in base_params or not isinstance(base_params[k], (int, float)):
            continue
        x0 = float(base_params[k])
        step = abs(x0) * 0.05 if abs(x0) > 1e-6 else 0.05
        p_hi = {**base_params, k: x0 + step}
        try:
            r_hi = fn(p_hi, t0_k)
        except Exception:
            continue
        d_eta = (r_hi["exergetic_efficiency"] - base["exergetic_efficiency"]) / step
        d_xd = (r_hi["exergy_destruction_kw"] - base["exergy_destruction_kw"]) / step
        rows.append(
            {
                "parameter": k,
                "baseline_value": x0,
                "step": round(step, 5),
                "d_eta2_per_unit": round(d_eta, 6),
                "d_exergy_destruction_kw_per_unit": round(d_xd, 4),
                "elasticity_eta2": round(
                    d_eta * (x0 / max(base["exergetic_efficiency"], 1e-6)), 4
                ),
            }
        )
    rows.sort(key=lambda r: -abs(r["elasticity_eta2"]))
    return rows


def _run_diagnose(components: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not components:
        raise ValueError("diagnose mode requires at least one component")
    total_in = 0.0
    total_dest = 0.0
    total_avoid = 0.0
    total_ip = 0.0
    rows: list[dict[str, Any]] = []
    for idx, comp in enumerate(components):
        cid = str(comp.get("id") or f"component_{idx + 1}").strip()
        x_in = float(comp["exergy_in"])
        x_prod = float(comp["exergy_product"])
        x_loss = float(comp.get("exergy_loss", 0.0))
        if x_in <= 0.0 or x_prod < 0.0 or x_loss < 0.0:
            raise ValueError(f"{cid}: exergy_in must be > 0 and product/loss >= 0")
        x_dest = max(0.0, x_in - x_prod - x_loss)
        eta2 = min(1.0, x_prod / x_in)
        best_eta = float(
            comp.get("best_available_efficiency", min(0.95, max(eta2 + 0.12, 0.75)))
        )
        best_eta = min(max(best_eta, eta2), 0.999)
        if (
            "unavoidable_destruction" in comp
            and comp["unavoidable_destruction"] is not None
        ):
            unavoid = min(max(float(comp["unavoidable_destruction"]), 0.0), x_dest)
        else:
            unavoid = (
                min(x_dest, x_prod * (1.0 / best_eta - 1.0)) if x_prod > 0.0 else x_dest
            )
        avoid = max(0.0, x_dest - unavoid)
        ip = (1.0 - eta2) * x_dest
        total_in += x_in
        total_dest += x_dest
        total_avoid += avoid
        total_ip += ip
        rows.append(
            {
                "id": cid,
                "exergy_in": round(x_in, 4),
                "exergy_product": round(x_prod, 4),
                "exergy_loss": round(x_loss, 4),
                "exergy_destruction": round(x_dest, 4),
                "exergetic_efficiency": round(eta2, 5),
                "unavoidable_destruction": round(unavoid, 4),
                "avoidable_destruction": round(avoid, 4),
                "improvement_potential": round(ip, 4),
            }
        )

    for row in rows:
        row["destruction_share"] = round(
            row["exergy_destruction"] / max(total_dest, 1e-12), 4
        )
        row["avoidable_share"] = round(
            row["avoidable_destruction"] / max(total_avoid, 1e-12), 4
        )
    rows.sort(key=lambda r: (-r["avoidable_destruction"], -r["improvement_potential"]))
    return {
        "schema_version": "1.0",
        "ok": True,
        "mode": "diagnose",
        "tier": "F2",
        "component_count": len(rows),
        "total_exergy_destruction": round(total_dest, 4),
        "total_avoidable_destruction": round(total_avoid, 4),
        "total_improvement_potential": round(total_ip, 4),
        "top_bottleneck_id": rows[0]["id"],
        "ranked_components": rows,
    }


def optimize_system_design(
    *,
    mode: str = "parametric",
    model: str | None = None,
    params: Mapping[str, Any] | None = None,
    param_grid: Mapping[str, Sequence[float]] | None = None,
    constraints: Mapping[str, Any] | None = None,
    components: Sequence[Mapping[str, Any]] | None = None,
    ambient_temp_c: float = 20.0,
) -> dict[str, Any]:
    """Run parametric system-design optimization or flowsheet bottleneck diagnosis."""

    selected = mode.strip().lower()
    if selected == "diagnose":
        if not components:
            raise ValueError("diagnose mode requires components")
        return _run_diagnose(components)
    if selected == "combustion":
        comb_params = dict(params or {})
        fuel = str(comb_params.pop("fuel", model or "")).strip()
        if not fuel:
            raise ValueError(
                "combustion mode requires params['fuel'] (or model=<fuel>)"
            )
        return {
            "schema_version": "1.0",
            "mode": "combustion",
            "tier": "F2",
            **analyze_combustion_exergy(
                fuel,
                ambient_temp_c=ambient_temp_c,
                **comb_params,
            ),
        }
    if selected != "parametric":
        raise ValueError("mode must be 'parametric', 'diagnose', or 'combustion'")
    if not model:
        raise ValueError(
            "parametric mode requires model. Valid models: "
            + ", ".join(sorted(ALL_SYSTEM_MODELS))
        )
    key = model.strip().lower()
    if key not in ALL_SYSTEM_MODELS:
        raise ValueError(
            f"Unknown model {model!r}. Valid models: {', '.join(sorted(ALL_SYSTEM_MODELS))}"
        )

    t0_k = float(ambient_temp_c) + _K0
    if not math.isfinite(t0_k) or t0_k <= 0.0:
        raise ValueError("ambient_temp_c must be above absolute zero")

    dom, desc, defaults, fn = ALL_SYSTEM_MODELS[key]
    base_params: dict[str, Any] = {**defaults, **dict(params or {})}
    baseline = fn(base_params, t0_k)
    cons = dict(constraints or {})

    sweep_keys = list((param_grid or {}).keys())
    if sweep_keys:
        lists = [list(param_grid[k]) for k in sweep_keys]  # type: ignore[index]
        total_combos = 1
        for lst in lists:
            if not lst:
                raise ValueError("param_grid lists must be non-empty")
            total_combos *= len(lst)
        if total_combos > _MAX_GRID_POINTS:
            raise ValueError(
                f"param_grid exceeds maximum {_MAX_GRID_POINTS} combinations ({total_combos})"
            )
        combos = list(itertools.product(*lists))
    else:
        combos = [()]

    feasible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for combo in combos:
        override = dict(zip(sweep_keys, combo))
        trial_params = {**base_params, **override}
        try:
            res = fn(trial_params, t0_k)
        except Exception as exc:
            rejected.append({"params": override, "reasons": [str(exc)]})
            continue
        ok, reasons = _passes_constraints(res, cons)
        entry = {"params": override, **res}
        if ok:
            feasible.append(entry)
        else:
            rejected.append({"params": override, "reasons": reasons})

    pareto_idx = set(_pareto_indices(feasible))
    pareto_front = [feasible[i] for i in sorted(pareto_idx)]
    best_eff = (
        max(
            feasible,
            key=lambda r: (r["exergetic_efficiency"], -r["exergy_destruction_kw"]),
        )
        if feasible
        else None
    )
    sens_keys = sweep_keys if sweep_keys else list(defaults.keys())
    sensitivities = _sensitivities(fn, base_params, t0_k, sens_keys)

    return {
        "schema_version": "1.0",
        "ok": True,
        "mode": "parametric",
        "tier": "F1",
        "model": key,
        "domain": dom,
        "description": desc,
        "ambient_temp_c": ambient_temp_c,
        "baseline": baseline,
        "evaluated_count": len(combos),
        "feasible_count": len(feasible),
        "rejected_count": len(rejected),
        "best_efficiency_design": best_eff,
        "pareto_frontier_count": len(pareto_front),
        "pareto_frontier": pareto_front[:25],
        "sensitivities": sensitivities,
        "rejected_samples": rejected[:10],
        "warnings": [
            "Parametric screening models use F1/F2 thermodynamic correlations; verify top Pareto designs against site-specific equipment curves and safety guardrails."
        ],
    }
