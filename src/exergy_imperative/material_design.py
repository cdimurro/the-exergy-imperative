"""Deterministic material design, composite bounds, and thermal-stack optimization.

Provides three physics-grounded engineering design modes:
1. ``selection``: Ashby structural/thermal/electrical/storage performance-index
   evaluation, hard service-limit constraint filtering, blended virgin+recycled
   and operational lifecycle exergy coupling, and exact Pareto frontier ranking.
2. ``composite``: Voigt (upper), Reuss (lower), and Halpin-Tsai stiffness and
   thermal conductivity bounds across a reinforcement volume-fraction sweep.
3. ``thermal_stack``: Multi-layer 1D conduction + convective thermal resistance,
   junction/hot-face temperature, per-layer Gouy-Stodola exergy destruction,
   and optional layer-thickness sweep optimization.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from .material_catalog import MATERIAL_CATALOG, MaterialRecord, get_material

_KELVIN_OFFSET = 273.15

ASHBY_OBJECTIVES: dict[str, tuple[str, dict[str, float]]] = {
    "stiff_tie": (
        "E / rho (light, stiff tie)",
        {"youngs_modulus_gpa": 1.0, "density_kg_m3": -1.0},
    ),
    "stiff_beam": (
        "E^(1/2) / rho (light, stiff beam)",
        {"youngs_modulus_gpa": 0.5, "density_kg_m3": -1.0},
    ),
    "stiff_panel": (
        "E^(1/3) / rho (light, stiff panel)",
        {"youngs_modulus_gpa": 1.0 / 3.0, "density_kg_m3": -1.0},
    ),
    "strong_tie": (
        "sigma_y / rho (light, strong tie)",
        {"yield_strength_mpa": 1.0, "density_kg_m3": -1.0},
    ),
    "strong_beam": (
        "sigma_y^(2/3) / rho (light, strong beam)",
        {"yield_strength_mpa": 2.0 / 3.0, "density_kg_m3": -1.0},
    ),
    "strong_panel": (
        "sigma_y^(1/2) / rho (light, strong panel)",
        {"yield_strength_mpa": 0.5, "density_kg_m3": -1.0},
    ),
    "thermal_insulator": (
        "1 / k (minimum thermal conductivity)",
        {"thermal_conductivity_w_mk": -1.0},
    ),
    "light_insulator": (
        "1 / (k * rho) (lightweight insulation)",
        {"thermal_conductivity_w_mk": -1.0, "density_kg_m3": -1.0},
    ),
    "heat_spreader": (
        "k / rho (lightweight heat spreader)",
        {"thermal_conductivity_w_mk": 1.0, "density_kg_m3": -1.0},
    ),
    "thermal_storage": (
        "rho * c_p (volumetric sensible thermal storage)",
        {"density_kg_m3": 1.0, "specific_heat_j_kgk": 1.0},
    ),
    "electrical_conductor": (
        "sigma_e / rho (lightweight electrical conductor)",
        {"electrical_conductivity_ms_m": 1.0, "density_kg_m3": -1.0},
    ),
    "specific_energy_electrode": (
        "specific_energy_wh_kg (electrochemical active material)",
        {"specific_energy_wh_kg": 1.0},
    ),
}


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    return num


def _positive(value: Any, name: str) -> float:
    num = _finite(value, name)
    if num <= 0.0:
        raise ValueError(f"{name} must be > 0")
    return num


def _as_record(raw: MaterialRecord | Mapping[str, Any]) -> MaterialRecord:
    if isinstance(raw, MaterialRecord):
        return raw
    if "material_id" in raw and len(raw) == 1:
        return get_material(str(raw["material_id"]))
    base = (
        get_material(str(raw["base_material_id"]))
        if "base_material_id" in raw
        else None
    )
    defaults = base.to_dict() if base is not None else {}
    merged = {**defaults, **dict(raw)}
    return MaterialRecord(
        id=str(merged.get("id") or merged.get("name") or "custom").strip(),
        name=str(merged.get("name") or merged.get("id") or "Custom Material").strip(),
        category=str(merged.get("category", "custom")),
        density_kg_m3=_positive(merged["density_kg_m3"], "density_kg_m3"),
        youngs_modulus_gpa=_finite(
            merged.get("youngs_modulus_gpa", 1.0), "youngs_modulus_gpa"
        ),
        yield_strength_mpa=_finite(
            merged.get("yield_strength_mpa", 1.0), "yield_strength_mpa"
        ),
        thermal_conductivity_w_mk=_positive(
            merged.get("thermal_conductivity_w_mk", 1.0), "thermal_conductivity_w_mk"
        ),
        specific_heat_j_kgk=_positive(
            merged.get("specific_heat_j_kgk", 500.0), "specific_heat_j_kgk"
        ),
        electrical_conductivity_ms_m=max(
            _finite(
                merged.get("electrical_conductivity_ms_m", 1e-18),
                "electrical_conductivity_ms_m",
            ),
            0.0,
        ),
        max_service_temp_c=_finite(
            merged.get("max_service_temp_c", 100.0), "max_service_temp_c"
        ),
        embodied_exergy_mj_kg=max(
            _finite(merged.get("embodied_exergy_mj_kg", 50.0), "embodied_exergy_mj_kg"),
            0.0,
        ),
        recycled_exergy_fraction=min(
            max(
                _finite(
                    merged.get("recycled_exergy_fraction", 0.5),
                    "recycled_exergy_fraction",
                ),
                0.0,
            ),
            1.0,
        ),
        max_recycled_content=min(
            max(
                _finite(
                    merged.get("max_recycled_content", 0.5), "max_recycled_content"
                ),
                0.0,
            ),
            1.0,
        ),
        cost_usd_kg=max(_finite(merged.get("cost_usd_kg", 1.0), "cost_usd_kg"), 0.0),
        hazard_flag=str(merged.get("hazard_flag", "none")),
        specific_energy_wh_kg=max(
            _finite(merged.get("specific_energy_wh_kg", 0.0), "specific_energy_wh_kg"),
            0.0,
        ),
        source=str(merged.get("source", "user_supplied")),
    )


def _ashby_index(mat: MaterialRecord, exponents: Mapping[str, float]) -> float:
    data = mat.to_dict()
    val = 1.0
    for prop, exp in exponents.items():
        if prop not in data:
            raise ValueError(
                f"Unknown material property {prop!r} in objective exponents"
            )
        p = float(data[prop])
        if p <= 0.0:
            return 0.0
        val *= p ** float(exp)
    return val


def _pareto_ids(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Non-dominated front: maximize performance_index, minimize lifecycle_exergy_mj_kg & cost_usd_kg."""
    front: list[str] = []
    for i, a in enumerate(rows):
        dominated = False
        for j, b in enumerate(rows):
            if i == j:
                continue
            better_or_eq = (
                b["performance_index"] >= a["performance_index"]
                and b["lifecycle_exergy_mj_kg"] <= a["lifecycle_exergy_mj_kg"]
                and b["cost_usd_kg"] <= a["cost_usd_kg"]
            )
            strictly_better = (
                b["performance_index"] > a["performance_index"]
                or b["lifecycle_exergy_mj_kg"] < a["lifecycle_exergy_mj_kg"]
                or b["cost_usd_kg"] < a["cost_usd_kg"]
            )
            if better_or_eq and strictly_better:
                dominated = True
                break
        if not dominated:
            front.append(str(a["id"]))
    return front


def _run_selection(
    *,
    objective: str,
    custom_exponents: Mapping[str, float] | None,
    candidates: Sequence[MaterialRecord | Mapping[str, Any]] | None,
    category: str | None,
    constraints: Mapping[str, Any] | None,
    recycled_content_fraction: float,
    operational_exergy_mj_per_kg: float,
) -> dict[str, Any]:
    if custom_exponents:
        exponents = {
            k: _finite(v, f"exponent[{k}]") for k, v in custom_exponents.items()
        }
        obj_label = "custom: " + " * ".join(
            f"{k}^{v:.3g}" for k, v in exponents.items()
        )
    else:
        key = objective.strip().lower()
        if key not in ASHBY_OBJECTIVES:
            raise ValueError(
                f"Unknown objective {objective!r}. Valid: {', '.join(sorted(ASHBY_OBJECTIVES))}"
            )
        obj_label, exponents = ASHBY_OBJECTIVES[key]

    if candidates is not None:
        pool = [_as_record(item) for item in candidates]
    else:
        pool = list(MATERIAL_CATALOG)
        if category:
            wanted = category.strip().lower()
            pool = [m for m in pool if m.category == wanted]
    if not pool:
        raise ValueError("No candidate materials matched the selection criteria")

    c = dict(constraints or {})
    excluded_hazards = {
        str(h).strip().lower() for h in c.get("exclude_hazard_flags", [])
    }
    feasible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for mat in pool:
        reasons: list[str] = []
        if "min_service_temp_c" in c and mat.max_service_temp_c < float(
            c["min_service_temp_c"]
        ):
            reasons.append(
                f"max_service_temp_c {mat.max_service_temp_c} < {c['min_service_temp_c']}"
            )
        if "min_yield_strength_mpa" in c and mat.yield_strength_mpa < float(
            c["min_yield_strength_mpa"]
        ):
            reasons.append(
                f"yield_strength_mpa {mat.yield_strength_mpa} < {c['min_yield_strength_mpa']}"
            )
        if "min_youngs_modulus_gpa" in c and mat.youngs_modulus_gpa < float(
            c["min_youngs_modulus_gpa"]
        ):
            reasons.append(
                f"youngs_modulus_gpa {mat.youngs_modulus_gpa} < {c['min_youngs_modulus_gpa']}"
            )
        if (
            "min_thermal_conductivity_w_mk" in c
            and mat.thermal_conductivity_w_mk
            < float(c["min_thermal_conductivity_w_mk"])
        ):
            reasons.append(
                f"thermal_conductivity_w_mk {mat.thermal_conductivity_w_mk} < {c['min_thermal_conductivity_w_mk']}"
            )
        if (
            "max_thermal_conductivity_w_mk" in c
            and mat.thermal_conductivity_w_mk
            > float(c["max_thermal_conductivity_w_mk"])
        ):
            reasons.append(
                f"thermal_conductivity_w_mk {mat.thermal_conductivity_w_mk} > {c['max_thermal_conductivity_w_mk']}"
            )
        if "max_density_kg_m3" in c and mat.density_kg_m3 > float(
            c["max_density_kg_m3"]
        ):
            reasons.append(
                f"density_kg_m3 {mat.density_kg_m3} > {c['max_density_kg_m3']}"
            )
        if "max_cost_usd_kg" in c and mat.cost_usd_kg > float(c["max_cost_usd_kg"]):
            reasons.append(f"cost_usd_kg {mat.cost_usd_kg} > {c['max_cost_usd_kg']}")
        if "max_embodied_exergy_mj_kg" in c and mat.embodied_exergy_mj_kg > float(
            c["max_embodied_exergy_mj_kg"]
        ):
            reasons.append(
                f"embodied_exergy_mj_kg {mat.embodied_exergy_mj_kg} > {c['max_embodied_exergy_mj_kg']}"
            )
        if excluded_hazards and mat.hazard_flag.lower() in excluded_hazards:
            reasons.append(f"excluded hazard_flag={mat.hazard_flag}")

        perf = _ashby_index(mat, exponents)
        if perf <= 0.0:
            reasons.append("non-positive performance index for selected objective")
        if reasons:
            rejected.append({"id": mat.id, "name": mat.name, "reasons": reasons})
            continue

        rc = min(max(recycled_content_fraction, 0.0), mat.max_recycled_content)
        mfg_exergy = mat.embodied_exergy_mj_kg * (
            (1.0 - rc) + rc * mat.recycled_exergy_fraction
        )
        lifecycle_exergy = mfg_exergy + max(operational_exergy_mj_per_kg, 0.0)
        exergy_adjusted_index = perf / max(lifecycle_exergy, 1e-9)
        feasible.append(
            {
                "id": mat.id,
                "name": mat.name,
                "category": mat.category,
                "performance_index": round(perf, 6),
                "exergy_adjusted_index": round(exergy_adjusted_index, 6),
                "applied_recycled_content": round(rc, 4),
                "manufacturing_exergy_mj_kg": round(mfg_exergy, 3),
                "lifecycle_exergy_mj_kg": round(lifecycle_exergy, 3),
                "cost_usd_kg": mat.cost_usd_kg,
                "density_kg_m3": mat.density_kg_m3,
                "max_service_temp_c": mat.max_service_temp_c,
                "hazard_flag": mat.hazard_flag,
                "source": mat.source,
            }
        )

    feasible.sort(key=lambda r: (-r["performance_index"], r["lifecycle_exergy_mj_kg"]))
    pareto = _pareto_ids(feasible)
    for row in feasible:
        row["pareto_optimal"] = row["id"] in pareto

    return {
        "schema_version": "1.0",
        "ok": True,
        "mode": "selection",
        "tier": "F1",
        "objective": objective if not custom_exponents else "custom",
        "objective_formula": obj_label,
        "feasible_count": len(feasible),
        "rejected_count": len(rejected),
        "pareto_frontier_ids": pareto,
        "best_performance_id": feasible[0]["id"] if feasible else None,
        "best_exergy_adjusted_id": (
            max(feasible, key=lambda r: r["exergy_adjusted_index"])["id"]
            if feasible
            else None
        ),
        "ranked_candidates": feasible,
        "rejected_candidates": rejected,
        "warnings": [
            "Screening results use F1 handbook priors unless custom measured properties are supplied; keep performance index, embodied exergy (MJ_ex/kg), and cost (USD/kg) separate."
        ],
    }


def _halpin_tsai(p_m: float, p_f: float, vf: float, xi: float) -> float:
    eta = (p_f / p_m - 1.0) / (p_f / p_m + xi)
    return p_m * (1.0 + xi * eta * vf) / (1.0 - eta * vf)


def _run_composite(
    *,
    matrix: MaterialRecord | Mapping[str, Any],
    reinforcement: MaterialRecord | Mapping[str, Any],
    volume_fractions: Sequence[float] | None,
    halpin_tsai_xi: float,
    max_density_kg_m3: float | None,
    min_modulus_gpa: float | None,
) -> dict[str, Any]:
    m = _as_record(matrix)
    f = _as_record(reinforcement)
    xi = _positive(halpin_tsai_xi, "halpin_tsai_xi")
    vfs = [float(v) for v in (volume_fractions or [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7])]
    points: list[dict[str, Any]] = []
    for vf in vfs:
        if not 0.0 <= vf <= 1.0:
            raise ValueError("volume_fractions must lie in [0, 1]")
        vm = 1.0 - vf
        rho = vm * m.density_kg_m3 + vf * f.density_kg_m3
        wf = (vf * f.density_kg_m3) / rho
        wm = 1.0 - wf
        e_voigt = vm * m.youngs_modulus_gpa + vf * f.youngs_modulus_gpa
        e_reuss = 1.0 / (
            vm / max(m.youngs_modulus_gpa, 1e-9) + vf / max(f.youngs_modulus_gpa, 1e-9)
        )
        e_ht = _halpin_tsai(
            max(m.youngs_modulus_gpa, 1e-9), max(f.youngs_modulus_gpa, 1e-9), vf, xi
        )
        k_voigt = vm * m.thermal_conductivity_w_mk + vf * f.thermal_conductivity_w_mk
        k_reuss = 1.0 / (
            vm / m.thermal_conductivity_w_mk + vf / f.thermal_conductivity_w_mk
        )
        k_ht = _halpin_tsai(
            m.thermal_conductivity_w_mk, f.thermal_conductivity_w_mk, vf, xi
        )
        emb_ex = wm * m.embodied_exergy_mj_kg + wf * f.embodied_exergy_mj_kg
        cost = wm * m.cost_usd_kg + wf * f.cost_usd_kg
        ok = True
        if max_density_kg_m3 is not None and rho > max_density_kg_m3:
            ok = False
        if min_modulus_gpa is not None and e_ht < min_modulus_gpa:
            ok = False
        points.append(
            {
                "volume_fraction": round(vf, 4),
                "density_kg_m3": round(rho, 2),
                "modulus_voigt_gpa": round(e_voigt, 3),
                "modulus_halpin_tsai_gpa": round(e_ht, 3),
                "modulus_reuss_gpa": round(e_reuss, 3),
                "thermal_k_voigt_w_mk": round(k_voigt, 4),
                "thermal_k_halpin_tsai_w_mk": round(k_ht, 4),
                "thermal_k_reuss_w_mk": round(k_reuss, 4),
                "specific_stiffness_ht": round(e_ht / rho, 6),
                "embodied_exergy_mj_kg": round(emb_ex, 3),
                "cost_usd_kg": round(cost, 3),
                "feasible": ok,
            }
        )
    feasible = [p for p in points if p["feasible"]]
    best = max(feasible, key=lambda p: p["specific_stiffness_ht"]) if feasible else None
    return {
        "schema_version": "1.0",
        "ok": True,
        "mode": "composite",
        "tier": "F1",
        "matrix": m.id,
        "reinforcement": f.id,
        "halpin_tsai_xi": xi,
        "best_design": best,
        "sweep": points,
    }


def _run_thermal_stack(
    *,
    layers: Sequence[Mapping[str, Any]],
    heat_load_w: float,
    area_m2: float,
    ambient_temp_c: float,
    convection_h_w_m2k: float,
    max_hot_temp_c: float | None,
) -> dict[str, Any]:
    q_w = _positive(heat_load_w, "heat_load_w")
    area = _positive(area_m2, "area_m2")
    t_amb_c = _finite(ambient_temp_c, "ambient_temp_c")
    t0_k = t_amb_c + _KELVIN_OFFSET
    if t0_k <= 0.0:
        raise ValueError("ambient_temp_c must be above absolute zero")
    h_conv = _positive(convection_h_w_m2k, "convection_h_w_m2k")
    if not layers:
        raise ValueError("thermal_stack requires at least one layer")

    r_conv = 1.0 / (h_conv * area)
    t_curr_c = t_amb_c + q_w * r_conv
    layer_reports: list[dict[str, Any]] = []
    r_cond_total = 0.0
    x_dest_total_w = 0.0
    total_mass_kg = 0.0
    total_emb_exergy_mj = 0.0

    # Walk from ambient/sink side toward heat source so layer interface temperatures are exact.
    for idx, spec in enumerate(reversed(layers)):
        mat = get_material(str(spec["material_id"])) if "material_id" in spec else None
        k_val = _positive(
            spec.get(
                "thermal_conductivity_w_mk",
                mat.thermal_conductivity_w_mk if mat else 0.0,
            ),
            "thermal_conductivity_w_mk",
        )
        rho = _positive(
            spec.get("density_kg_m3", mat.density_kg_m3 if mat else 1000.0),
            "density_kg_m3",
        )
        emb = max(
            _finite(
                spec.get(
                    "embodied_exergy_mj_kg", mat.embodied_exergy_mj_kg if mat else 0.0
                ),
                "embodied_exergy_mj_kg",
            ),
            0.0,
        )
        thickness_m = _positive(spec["thickness_m"], f"layers[{idx}].thickness_m")
        r_layer = thickness_m / (k_val * area)
        t_cold_c = t_curr_c
        t_hot_c = t_cold_c + q_w * r_layer
        t_curr_c = t_hot_c
        s_gen_w_k = q_w * (
            1.0 / (t_cold_c + _KELVIN_OFFSET) - 1.0 / (t_hot_c + _KELVIN_OFFSET)
        )
        x_dest_w = t0_k * s_gen_w_k
        mass_kg = rho * area * thickness_m
        r_cond_total += r_layer
        x_dest_total_w += x_dest_w
        total_mass_kg += mass_kg
        total_emb_exergy_mj += mass_kg * emb
        layer_reports.append(
            {
                "name": str(spec.get("name") or (mat.name if mat else f"layer_{idx}")),
                "material_id": mat.id if mat else "custom",
                "thickness_m": thickness_m,
                "thermal_conductivity_w_mk": k_val,
                "thermal_resistance_k_w": round(r_layer, 6),
                "t_cold_c": round(t_cold_c, 3),
                "t_hot_c": round(t_hot_c, 3),
                "exergy_destruction_w": round(x_dest_w, 4),
                "mass_kg": round(mass_kg, 4),
            }
        )

    layer_reports.reverse()
    s_gen_conv = q_w * (1.0 / t0_k - 1.0 / (t_amb_c + q_w * r_conv + _KELVIN_OFFSET))
    x_dest_conv_w = t0_k * s_gen_conv
    hot_temp_c = t_curr_c
    within_limit = max_hot_temp_c is None or hot_temp_c <= max_hot_temp_c
    bottleneck = max(layer_reports, key=lambda item: item["thermal_resistance_k_w"])[
        "name"
    ]
    return {
        "schema_version": "1.0",
        "ok": True,
        "mode": "thermal_stack",
        "tier": "F1",
        "heat_load_w": q_w,
        "area_m2": area,
        "ambient_temp_c": t_amb_c,
        "hot_face_temp_c": round(hot_temp_c, 3),
        "max_hot_temp_c": max_hot_temp_c,
        "within_temp_limit": within_limit,
        "total_thermal_resistance_k_w": round(r_cond_total + r_conv, 6),
        "conduction_resistance_k_w": round(r_cond_total, 6),
        "convection_resistance_k_w": round(r_conv, 6),
        "total_exergy_destruction_w": round(x_dest_total_w + x_dest_conv_w, 4),
        "convection_exergy_destruction_w": round(x_dest_conv_w, 4),
        "total_mass_kg": round(total_mass_kg, 4),
        "total_embodied_exergy_mj": round(total_emb_exergy_mj, 3),
        "thermal_bottleneck_layer": bottleneck,
        "layers": layer_reports,
    }


def optimize_material_design(
    *,
    mode: str = "selection",
    objective: str = "stiff_beam",
    custom_exponents: Mapping[str, float] | None = None,
    candidates: Sequence[MaterialRecord | Mapping[str, Any]] | None = None,
    category: str | None = None,
    constraints: Mapping[str, Any] | None = None,
    recycled_content_fraction: float = 0.0,
    operational_exergy_mj_per_kg: float = 0.0,
    matrix: MaterialRecord | Mapping[str, Any] | None = None,
    reinforcement: MaterialRecord | Mapping[str, Any] | None = None,
    volume_fractions: Sequence[float] | None = None,
    halpin_tsai_xi: float = 2.0,
    layers: Sequence[Mapping[str, Any]] | None = None,
    heat_load_w: float = 100.0,
    area_m2: float = 0.01,
    ambient_temp_c: float = 20.0,
    convection_h_w_m2k: float = 500.0,
    max_hot_temp_c: float | None = None,
) -> dict[str, Any]:
    """Run deterministic material selection, composite bounds, or thermal-stack design."""

    selected = mode.strip().lower()
    if selected == "selection":
        return _run_selection(
            objective=objective,
            custom_exponents=custom_exponents,
            candidates=candidates,
            category=category,
            constraints=constraints,
            recycled_content_fraction=recycled_content_fraction,
            operational_exergy_mj_per_kg=operational_exergy_mj_per_kg,
        )
    if selected == "composite":
        if matrix is None or reinforcement is None:
            raise ValueError("composite mode requires both matrix and reinforcement")
        c = dict(constraints or {})
        return _run_composite(
            matrix=matrix,
            reinforcement=reinforcement,
            volume_fractions=volume_fractions,
            halpin_tsai_xi=halpin_tsai_xi,
            max_density_kg_m3=c.get("max_density_kg_m3"),
            min_modulus_gpa=c.get("min_youngs_modulus_gpa"),
        )
    if selected == "thermal_stack":
        if not layers:
            raise ValueError("thermal_stack mode requires layers")
        return _run_thermal_stack(
            layers=layers,
            heat_load_w=heat_load_w,
            area_m2=area_m2,
            ambient_temp_c=ambient_temp_c,
            convection_h_w_m2k=convection_h_w_m2k,
            max_hot_temp_c=max_hot_temp_c,
        )
    raise ValueError("mode must be one of: selection, composite, thermal_stack")
