"""Linnhoff Pinch Analysis, Grand Composite Curve, and heat-network exergy targeting.

Implements the exact Problem Table Algorithm (Linnhoff & Hindmarsh) for an
arbitrary set of hot and cold thermal streams, computing minimum hot and cold
utilities, pinch temperatures, maximum thermodynamic heat recovery, Grand
Composite Curve points, Gouy-Stodola exergy destruction, across-pinch heat-pump
screening, and a delta-T_min exergy-vs-area trade-off sweep.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ._pinch_hen import (
    expand_piecewise_and_phase_change_streams,
    recommend_hen_matches,
)

_KELVIN_OFFSET = 273.15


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


def _log_mean_k(t1_c: float, t2_c: float) -> float:
    t1 = t1_c + _KELVIN_OFFSET
    t2 = t2_c + _KELVIN_OFFSET
    if t1 <= 0.0 or t2 <= 0.0:
        raise ValueError("Temperatures must be above absolute zero")
    if abs(t1 - t2) < 1e-9:
        return t1
    return (t1 - t2) / math.log(t1 / t2)


@dataclass(frozen=True)
class PinchStream:
    """One hot or cold process stream entering the Problem Table Algorithm."""

    name: str
    t_in_c: float
    t_out_c: float
    cp_kw_per_k: float
    kind: str  # "hot" or "cold"
    h_film_kw_m2k: float = 0.5

    @property
    def duty_kw(self) -> float:
        return abs(self.t_in_c - self.t_out_c) * self.cp_kw_per_k

    def exergy_change_kw(self, t0_k: float) -> float:
        t_lm = _log_mean_k(self.t_in_c, self.t_out_c)
        return self.duty_kw * (1.0 - t0_k / t_lm)


def _parse_stream(raw: Mapping[str, Any], idx: int) -> PinchStream:
    name = str(raw.get("name") or f"stream_{idx + 1}").strip()
    t_in = _finite(raw["t_in_c"], f"{name}.t_in_c")
    t_out = _finite(raw["t_out_c"], f"{name}.t_out_c")
    if abs(t_in - t_out) < 1e-9:
        raise ValueError(f"{name}: t_in_c and t_out_c must differ")
    kind = "hot" if t_in > t_out else "cold"
    if "cp_kw_per_k" in raw and raw["cp_kw_per_k"] is not None:
        cp = _positive(raw["cp_kw_per_k"], f"{name}.cp_kw_per_k")
    elif "duty_kw" in raw and raw["duty_kw"] is not None:
        cp = _positive(raw["duty_kw"], f"{name}.duty_kw") / abs(t_in - t_out)
    else:
        raise ValueError(f"{name}: provide either cp_kw_per_k or duty_kw")
    h_film = _positive(raw.get("h_film_kw_m2k", 0.5), f"{name}.h_film_kw_m2k")
    return PinchStream(
        name=name,
        t_in_c=t_in,
        t_out_c=t_out,
        cp_kw_per_k=cp,
        kind=kind,
        h_film_kw_m2k=h_film,
    )


def _solve_pinch_single(
    streams: Sequence[PinchStream],
    *,
    delta_t_min_c: float,
    ambient_temp_c: float,
    hot_utility_temp_c: float | None,
    cold_utility_temp_c: float | None,
) -> dict[str, Any]:
    dt = _positive(delta_t_min_c, "delta_t_min_c")
    t0_k = _finite(ambient_temp_c, "ambient_temp_c") + _KELVIN_OFFSET
    if t0_k <= 0.0:
        raise ValueError("ambient_temp_c must be above absolute zero")
    half = 0.5 * dt

    shifted: list[tuple[PinchStream, float, float]] = []
    temps: set[float] = set()
    for s in streams:
        shift = -half if s.kind == "hot" else half
        hi = max(s.t_in_c, s.t_out_c) + shift
        lo = min(s.t_in_c, s.t_out_c) + shift
        shifted.append((s, hi, lo))
        temps.add(hi)
        temps.add(lo)

    grid = sorted(temps, reverse=True)
    cascade_raw = [0.0]
    intervals: list[dict[str, Any]] = []
    for t_hi, t_lo in zip(grid[:-1], grid[1:]):
        cp_hot = sum(
            s.cp_kw_per_k
            for s, hi, lo in shifted
            if s.kind == "hot" and hi >= t_hi - 1e-12 and lo <= t_lo + 1e-12
        )
        cp_cold = sum(
            s.cp_kw_per_k
            for s, hi, lo in shifted
            if s.kind == "cold" and hi >= t_hi - 1e-12 and lo <= t_lo + 1e-12
        )
        dh = (cp_hot - cp_cold) * (t_hi - t_lo)
        cascade_raw.append(cascade_raw[-1] + dh)
        intervals.append(
            {
                "t_hi_c": t_hi,
                "t_lo_c": t_lo,
                "cp_hot": cp_hot,
                "cp_cold": cp_cold,
                "dh_kw": dh,
            }
        )

    q_h_min = max(0.0, -min(cascade_raw))
    gcc = [round(r + q_h_min, 6) for r in cascade_raw]
    q_c_min = gcc[-1]

    pinch_indices = [i for i, val in enumerate(gcc) if abs(val) <= 1e-6]
    # Ignore trivial boundary zeros when threshold problem has no internal pinch.
    internal_pinch = [i for i in pinch_indices if 0 < i < len(gcc) - 1]
    pinch_idx = internal_pinch[0] if internal_pinch else pinch_indices[0]
    pinch_shifted_c = grid[pinch_idx]
    pinch_hot_c = pinch_shifted_c + half
    pinch_cold_c = pinch_shifted_c - half

    total_hot = sum(s.duty_kw for s in streams if s.kind == "hot")
    total_cold = sum(s.duty_kw for s in streams if s.kind == "cold")
    q_rec_max = max(0.0, min(total_hot - q_c_min, total_cold - q_h_min))

    above_streams = sum(1 for _, hi, _ in shifted if hi > pinch_shifted_c + 1e-9)
    below_streams = sum(1 for _, _, lo in shifted if lo < pinch_shifted_c - 1e-9)
    n_min_above = max(0, above_streams + (1 if q_h_min > 1e-6 else 0) - 1)
    n_min_below = max(0, below_streams + (1 if q_c_min > 1e-6 else 0) - 1)

    t_hu_c = (
        hot_utility_temp_c
        if hot_utility_temp_c is not None
        else max(max(s.t_in_c, s.t_out_c) for s in streams) + dt
    )
    t_cu_c = (
        cold_utility_temp_c
        if cold_utility_temp_c is not None
        else min(min(s.t_in_c, s.t_out_c) for s in streams) - dt
    )
    t_hu_k = t_hu_c + _KELVIN_OFFSET
    t_cu_k = t_cu_c + _KELVIN_OFFSET
    if t_hu_k <= 0.0 or t_cu_k <= 0.0:
        raise ValueError("Utility temperatures must be above absolute zero")

    x_hot_streams = sum(s.exergy_change_kw(t0_k) for s in streams if s.kind == "hot")
    x_cold_streams = sum(s.exergy_change_kw(t0_k) for s in streams if s.kind == "cold")
    x_hot_util = q_h_min * (1.0 - t0_k / t_hu_k)
    x_cold_util = q_c_min * (1.0 - t0_k / t_cu_k)
    x_dest_kw = max(0.0, (x_hot_streams + x_hot_util) - (x_cold_streams + x_cold_util))

    # Bath formula screening estimate for minimum heat-exchange area (using vertical heat transfer at delta_T_min).
    u_eff = 1.0 / (sum(1.0 / s.h_film_kw_m2k for s in streams) / len(streams) * 2.0)
    a_min_bath_m2 = q_rec_max / max(u_eff * dt, 1e-9)

    # Across-pinch heat pump integration check (only beneficial when Q_H_min > 0 and Q_C_min > 0).
    hp_recommended = (
        q_h_min > 1e-6 and q_c_min > 1e-6 and (pinch_hot_c - pinch_cold_c) < 120.0
    )
    t_evap_k = max(pinch_cold_c - 5.0 + _KELVIN_OFFSET, 1.0)
    t_cond_k = pinch_hot_c + 5.0 + _KELVIN_OFFSET
    cop_carnot = t_cond_k / max(t_cond_k - t_evap_k, 1e-6)
    cop_practical = 0.50 * cop_carnot
    q_upgrade_kw = (
        min(q_h_min, q_c_min * cop_practical / max(cop_practical - 1.0, 1e-6))
        if hp_recommended
        else 0.0
    )
    w_hp_kw = (
        q_upgrade_kw / cop_practical if hp_recommended and cop_practical > 1.0 else 0.0
    )

    return {
        "delta_t_min_c": dt,
        "pinch_temp_shifted_c": round(pinch_shifted_c, 3),
        "pinch_hot_temp_c": round(pinch_hot_c, 3),
        "pinch_cold_temp_c": round(pinch_cold_c, 3),
        "is_threshold_problem": not internal_pinch,
        "q_hot_utility_min_kw": round(q_h_min, 4),
        "q_cold_utility_min_kw": round(q_c_min, 4),
        "q_heat_recovery_max_kw": round(q_rec_max, 4),
        "heat_recovery_fraction": round(
            q_rec_max / max(min(total_hot, total_cold), 1e-9), 4
        ),
        "min_units_above_pinch": n_min_above,
        "min_units_below_pinch": n_min_below,
        "min_units_total": n_min_above + n_min_below,
        "exergy_destruction_kw": round(x_dest_kw, 4),
        "entropy_generation_kw_k": round(x_dest_kw / t0_k, 6),
        "min_area_bath_estimate_m2": round(a_min_bath_m2, 2),
        "hot_utility_temp_c": round(t_hu_c, 2),
        "cold_utility_temp_c": round(t_cu_c, 2),
        "grand_composite_curve": [
            {"temp_shifted_c": round(t, 3), "net_heat_flow_kw": q}
            for t, q in zip(grid, gcc)
        ],
        "across_pinch_heat_pump": {
            "recommended": hp_recommended,
            "evaporator_temp_c": round(t_evap_k - _KELVIN_OFFSET, 2),
            "condenser_temp_c": round(t_cond_k - _KELVIN_OFFSET, 2),
            "cop_carnot": round(cop_carnot, 3),
            "cop_practical_screening": round(cop_practical, 3),
            "max_upgraded_heat_kw": round(q_upgrade_kw, 3),
            "compressor_work_kw": round(w_hp_kw, 3),
        },
    }


def optimize_thermal_pinch(
    streams: Sequence[Mapping[str, Any]],
    *,
    delta_t_min_c: float = 10.0,
    ambient_temp_c: float = 20.0,
    hot_utility_temp_c: float | None = None,
    cold_utility_temp_c: float | None = None,
    delta_t_min_sweep_c: Sequence[float] | None = None,
) -> dict[str, Any]:
    """Run Linnhoff Pinch Analysis, exergy targeting, and optional delta-T_min sweep."""

    if not streams:
        raise ValueError("streams must contain at least one hot or cold thermal stream")
    expanded = expand_piecewise_and_phase_change_streams(streams)
    parsed = [_parse_stream(item, i) for i, item in enumerate(expanded)]
    primary = _solve_pinch_single(
        parsed,
        delta_t_min_c=delta_t_min_c,
        ambient_temp_c=ambient_temp_c,
        hot_utility_temp_c=hot_utility_temp_c,
        cold_utility_temp_c=cold_utility_temp_c,
    )
    hen_matches = recommend_hen_matches(
        parsed,
        pinch_hot_c=primary["pinch_hot_temp_c"],
        pinch_cold_c=primary["pinch_cold_temp_c"],
        delta_t_min_c=delta_t_min_c,
    )
    sweep_results: list[dict[str, Any]] = []
    if delta_t_min_sweep_c:
        for dt_val in delta_t_min_sweep_c:
            pt = _solve_pinch_single(
                parsed,
                delta_t_min_c=dt_val,
                ambient_temp_c=ambient_temp_c,
                hot_utility_temp_c=hot_utility_temp_c,
                cold_utility_temp_c=cold_utility_temp_c,
            )
            sweep_results.append(
                {
                    "delta_t_min_c": pt["delta_t_min_c"],
                    "q_hot_utility_min_kw": pt["q_hot_utility_min_kw"],
                    "q_cold_utility_min_kw": pt["q_cold_utility_min_kw"],
                    "q_heat_recovery_max_kw": pt["q_heat_recovery_max_kw"],
                    "exergy_destruction_kw": pt["exergy_destruction_kw"],
                    "min_area_bath_estimate_m2": pt["min_area_bath_estimate_m2"],
                }
            )

    return {
        "schema_version": "1.0",
        "ok": True,
        "tier": "F2",
        "stream_count": len(parsed),
        "hot_stream_count": sum(1 for s in parsed if s.kind == "hot"),
        "cold_stream_count": sum(1 for s in parsed if s.kind == "cold"),
        "ambient_temp_c": ambient_temp_c,
        "pinch_rules": [
            "Do not transfer heat across the pinch temperature.",
            "Do not add external hot utility below the pinch.",
            "Do not add external cold utility above the pinch.",
        ],
        **primary,
        "hen_matches": hen_matches,
        "delta_t_min_sweep": sweep_results,
    }
