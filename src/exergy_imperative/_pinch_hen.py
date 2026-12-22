"""Piecewise phase-change stream expansion and Linnhoff HEN topology match targeting."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


def expand_piecewise_and_phase_change_streams(
    raw_streams: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Expand piecewise ``segments`` or ``phase_change_temp_c`` + ``latent_duty_kw`` into Pinch streams."""

    expanded: list[dict[str, Any]] = []
    for idx, raw in enumerate(raw_streams):
        name = str(raw.get("name") or f"stream_{idx + 1}").strip()
        h_film = raw.get("h_film_kw_m2k", 0.5)
        if "segments" in raw and raw["segments"]:
            for j, seg in enumerate(raw["segments"]):
                expanded.append(
                    {
                        "name": f"{name}[seg{j + 1}]",
                        "t_in_c": seg["t_in_c"],
                        "t_out_c": seg["t_out_c"],
                        **(
                            {"cp_kw_per_k": seg["cp_kw_per_k"]}
                            if "cp_kw_per_k" in seg
                            else {}
                        ),
                        **({"duty_kw": seg["duty_kw"]} if "duty_kw" in seg else {}),
                        "h_film_kw_m2k": seg.get("h_film_kw_m2k", h_film),
                    }
                )
            continue

        if "phase_change_temp_c" in raw and raw.get("latent_duty_kw"):
            t_in = float(raw["t_in_c"])
            t_out = float(raw["t_out_c"])
            t_sat = float(raw["phase_change_temp_c"])
            q_lat = float(raw["latent_duty_kw"])
            if q_lat <= 0.0:
                raise ValueError(f"{name}: latent_duty_kw must be > 0")
            is_hot = t_in > t_out
            cp_sens = float(raw.get("cp_kw_per_k") or 0.0)
            if cp_sens <= 0.0 and raw.get("sensible_duty_kw"):
                span = abs(t_in - t_out)
                cp_sens = float(raw["sensible_duty_kw"]) / max(span, 1e-6)
            eps = 0.05
            if is_hot:
                if t_in > t_sat + eps and cp_sens > 0.0:
                    expanded.append(
                        {
                            "name": f"{name}[desuperheat]",
                            "t_in_c": t_in,
                            "t_out_c": t_sat + eps,
                            "cp_kw_per_k": cp_sens,
                            "h_film_kw_m2k": h_film,
                        }
                    )
                expanded.append(
                    {
                        "name": f"{name}[condense]",
                        "t_in_c": t_sat + eps,
                        "t_out_c": t_sat - eps,
                        "duty_kw": q_lat,
                        "h_film_kw_m2k": max(float(h_film), 2.0),
                    }
                )
                if t_out < t_sat - eps and cp_sens > 0.0:
                    expanded.append(
                        {
                            "name": f"{name}[subcool]",
                            "t_in_c": t_sat - eps,
                            "t_out_c": t_out,
                            "cp_kw_per_k": cp_sens,
                            "h_film_kw_m2k": h_film,
                        }
                    )
            else:
                if t_in < t_sat - eps and cp_sens > 0.0:
                    expanded.append(
                        {
                            "name": f"{name}[preheat]",
                            "t_in_c": t_in,
                            "t_out_c": t_sat - eps,
                            "cp_kw_per_k": cp_sens,
                            "h_film_kw_m2k": h_film,
                        }
                    )
                expanded.append(
                    {
                        "name": f"{name}[evaporate]",
                        "t_in_c": t_sat - eps,
                        "t_out_c": t_sat + eps,
                        "duty_kw": q_lat,
                        "h_film_kw_m2k": max(float(h_film), 2.0),
                    }
                )
                if t_out > t_sat + eps and cp_sens > 0.0:
                    expanded.append(
                        {
                            "name": f"{name}[superheat]",
                            "t_in_c": t_sat + eps,
                            "t_out_c": t_out,
                            "cp_kw_per_k": cp_sens,
                            "h_film_kw_m2k": h_film,
                        }
                    )
            continue

        expanded.append(dict(raw))
    return expanded


def _lmtd(dt1: float, dt2: float) -> float:
    a, b = max(dt1, 0.5), max(dt2, 0.5)
    if abs(a - b) < 1e-6:
        return a
    return (a - b) / math.log(a / b)


def recommend_hen_matches(
    streams: Sequence[Any],
    *,
    pinch_hot_c: float,
    pinch_cold_c: float,
    delta_t_min_c: float,
) -> list[dict[str, Any]]:
    """Apply Linnhoff above/below-pinch tick-off rules to recommend feasible HEN matches."""

    matches: list[dict[str, Any]] = []
    for region in ("above_pinch", "below_pinch"):
        hots: list[dict[str, Any]] = []
        colds: list[dict[str, Any]] = []
        for s in streams:
            if s.kind == "hot":
                if region == "above_pinch" and s.t_in_c > pinch_hot_c + 1e-6:
                    t_lo = max(s.t_out_c, pinch_hot_c)
                    hots.append(
                        {
                            "name": s.name,
                            "t_hi": s.t_in_c,
                            "t_lo": t_lo,
                            "cp": s.cp_kw_per_k,
                            "rem": (s.t_in_c - t_lo) * s.cp_kw_per_k,
                            "h": s.h_film_kw_m2k,
                        }
                    )
                elif region == "below_pinch" and s.t_out_c < pinch_hot_c - 1e-6:
                    t_hi = min(s.t_in_c, pinch_hot_c)
                    hots.append(
                        {
                            "name": s.name,
                            "t_hi": t_hi,
                            "t_lo": s.t_out_c,
                            "cp": s.cp_kw_per_k,
                            "rem": (t_hi - s.t_out_c) * s.cp_kw_per_k,
                            "h": s.h_film_kw_m2k,
                        }
                    )
            else:
                if region == "above_pinch" and s.t_out_c > pinch_cold_c + 1e-6:
                    t_lo = max(s.t_in_c, pinch_cold_c)
                    colds.append(
                        {
                            "name": s.name,
                            "t_hi": s.t_out_c,
                            "t_lo": t_lo,
                            "cp": s.cp_kw_per_k,
                            "rem": (s.t_out_c - t_lo) * s.cp_kw_per_k,
                            "h": s.h_film_kw_m2k,
                        }
                    )
                elif region == "below_pinch" and s.t_in_c < pinch_cold_c - 1e-6:
                    t_hi = min(s.t_out_c, pinch_cold_c)
                    colds.append(
                        {
                            "name": s.name,
                            "t_hi": t_hi,
                            "t_lo": s.t_in_c,
                            "cp": s.cp_kw_per_k,
                            "rem": (t_hi - s.t_in_c) * s.cp_kw_per_k,
                            "h": s.h_film_kw_m2k,
                        }
                    )

        hots.sort(key=lambda x: x["cp"], reverse=(region == "below_pinch"))
        colds.sort(key=lambda x: x["cp"], reverse=(region == "above_pinch"))

        for h in hots:
            for c in colds:
                if h["rem"] <= 1e-6 or c["rem"] <= 1e-6:
                    continue
                if h["t_hi"] < c["t_lo"] + delta_t_min_c - 1e-6:
                    continue
                q_match = min(h["rem"], c["rem"])
                dt1 = max(delta_t_min_c, h["t_hi"] - c["t_hi"])
                dt2 = max(delta_t_min_c, h["t_lo"] - c["t_lo"])
                lm = _lmtd(dt1, dt2)
                u_overall = 1.0 / (1.0 / h["h"] + 1.0 / c["h"])
                matches.append(
                    {
                        "region": region,
                        "hot_stream": h["name"],
                        "cold_stream": c["name"],
                        "duty_kw": round(q_match, 3),
                        "lmtd_c": round(lm, 2),
                        "estimated_area_m2": round(
                            q_match / max(u_overall * lm, 1e-6), 2
                        ),
                        "cp_rule_satisfied": (c["cp"] >= h["cp"] - 1e-9)
                        if region == "above_pinch"
                        else (h["cp"] >= c["cp"] - 1e-9),
                    }
                )
                h["rem"] -= q_match
                c["rem"] -= q_match
    return matches
