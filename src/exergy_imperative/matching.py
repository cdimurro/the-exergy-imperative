"""Exergy Matching: rank supply options by destroyed exergy and entropy.

At one reference temperature Gouy-Stodola ties the two rankings together,
X_dest = T0 * S_gen, so every option reports
entropy_generated_mj_per_k = exergy_destroyed_mwh * 3600 / T0_K. A plan
reports thermodynamic consequences only: emissions and cost stay separate,
optional columns instead of being folded into the ranking.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from .formulas import sensible_heat_exergy_factor, thermal_exergy_factor
from .matching_defaults import screening_candidates
from .matching_types import (
    SupplyCandidate,
    _kelvin,
    _nonnegative,
    _positive,
)

_MJ_PER_MWH = 3600.0
_SECOND_LAW_TOLERANCE = 1e-9
_MATCH_GRADES: tuple[tuple[float, str], ...] = (
    (0.90, "excellent"),
    (0.70, "good"),
    (0.40, "fair"),
    (0.0, "poor"),
)


def _match_grade(matching_efficiency: float) -> str:
    for threshold, label in _MATCH_GRADES:
        if matching_efficiency >= threshold:
            return label
    return "poor"


@dataclass(frozen=True)
class MatchedOptionResult:
    """Second-Law outcome of supplying one demand from one candidate."""

    name: str
    carrier: str
    source_energy_mwh: float
    source_exergy_mwh: float
    demand_exergy_mwh: float
    exergy_destroyed_mwh: float
    entropy_generated_mj_per_k: float
    matching_efficiency: float
    exergy_destruction_avoided_mwh: float
    entropy_avoided_mj_per_k: float
    emissions_tco2e: float
    annual_cost_usd: float | None
    match_grade: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "carrier": self.carrier,
            "source_energy_mwh": self.source_energy_mwh,
            "source_exergy_mwh": self.source_exergy_mwh,
            "demand_exergy_mwh": self.demand_exergy_mwh,
            "exergy_destroyed_mwh": self.exergy_destroyed_mwh,
            "entropy_generated_mj_per_k": self.entropy_generated_mj_per_k,
            "matching_efficiency": self.matching_efficiency,
            "exergy_destruction_avoided_mwh": self.exergy_destruction_avoided_mwh,
            "entropy_avoided_mj_per_k": self.entropy_avoided_mj_per_k,
            "emissions_tco2e": self.emissions_tco2e,
            "annual_cost_usd": self.annual_cost_usd,
            "match_grade": self.match_grade,
        }

    def to_dict(self) -> dict[str, Any]:
        """Alias for as_dict so recipe serialization stays uniform."""

        return self.as_dict()


@dataclass(frozen=True)
class ExergyMatchingPlan:
    """Ranked matching options for one demand and their avoided destruction."""

    demand_energy_mwh: float
    demand_temp_c: float
    ambient_temp_c: float
    demand_fx: float
    baseline_name: str
    best_option_name: str
    options: tuple[MatchedOptionResult, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "demand_energy_mwh": self.demand_energy_mwh,
            "demand_temp_c": self.demand_temp_c,
            "ambient_temp_c": self.ambient_temp_c,
            "demand_fx": self.demand_fx,
            "baseline_name": self.baseline_name,
            "best_option_name": self.best_option_name,
            "options": [option.as_dict() for option in self.options],
        }

    def to_dict(self) -> dict[str, Any]:
        """Alias for as_dict so recipe serialization stays uniform."""

        return self.as_dict()


def _candidate_pool(
    candidates: Sequence[SupplyCandidate] | SupplyCandidate | None,
) -> tuple[SupplyCandidate, ...]:
    if candidates is None:
        return ()
    if isinstance(candidates, SupplyCandidate):
        return (candidates,)
    pool = tuple(candidates)
    if not pool:
        raise ValueError("candidates must not be empty; omit it for screening defaults")
    for item in pool:
        if not isinstance(item, SupplyCandidate):
            raise TypeError("candidates must contain SupplyCandidate instances")
    return pool


def _source_energy(candidate: SupplyCandidate, demand_energy_mwh: float) -> float:
    name = f"candidate {candidate.name!r}"
    if candidate.cop is not None:
        return demand_energy_mwh / _positive(candidate.cop, f"{name} cop")
    efficiency = _positive(
        candidate.first_law_efficiency, f"{name} first_law_efficiency"
    )
    if efficiency > 1.0:
        raise ValueError(f"{name} first_law_efficiency must not exceed one")
    return demand_energy_mwh / efficiency


def _assess_candidate(
    candidate: SupplyCandidate,
    demand_energy_mwh: float,
    demand_exergy: float,
    ambient_k: float,
) -> MatchedOptionResult:
    label = f"candidate {candidate.name!r}"
    source_energy = _source_energy(candidate, demand_energy_mwh)
    source_fx = _nonnegative(candidate.source_fx, f"{label} source_fx")
    source_exergy = source_energy * source_fx
    tolerance = _SECOND_LAW_TOLERANCE * max(1.0, demand_exergy)
    if demand_exergy > source_exergy + tolerance:
        raise ValueError(
            f"{label} violates the Second Law: demand exergy "
            f"{demand_exergy:.6f} MWh_ex exceeds source exergy "
            f"{source_exergy:.6f} MWh_ex"
        )
    destroyed = max(0.0, source_exergy - demand_exergy)
    matching_efficiency = (
        min(1.0, demand_exergy / source_exergy) if source_exergy > 0.0 else 0.0
    )
    emissions = (
        _nonnegative(
            candidate.emission_factor_tco2e_per_mwh,
            f"{label} emission_factor_tco2e_per_mwh",
        )
        * source_energy
    )
    cost = (
        _nonnegative(candidate.unit_cost_usd_per_mwh, f"{label} unit_cost_usd_per_mwh")
        * source_energy
        if candidate.unit_cost_usd_per_mwh is not None
        else None
    )
    return MatchedOptionResult(
        name=candidate.name,
        carrier=candidate.carrier,
        source_energy_mwh=source_energy,
        source_exergy_mwh=source_exergy,
        demand_exergy_mwh=demand_exergy,
        exergy_destroyed_mwh=destroyed,
        entropy_generated_mj_per_k=destroyed * _MJ_PER_MWH / ambient_k,
        matching_efficiency=matching_efficiency,
        exergy_destruction_avoided_mwh=0.0,
        entropy_avoided_mj_per_k=0.0,
        emissions_tco2e=emissions,
        annual_cost_usd=cost,
        match_grade=_match_grade(matching_efficiency),
    )


def optimize_exergy_matching(
    demand_energy_mwh: float,
    demand_temp_c: float,
    candidates: Sequence[SupplyCandidate] | SupplyCandidate | None = None,
    *,
    return_temp_c: float | None = None,
    ambient_temp_c: float = 20.0,
    baseline_name: str | None = None,
) -> ExergyMatchingPlan:
    """Rank supply options by the exergy each matching destroys.

    The demand exergy factor is Carnot for an isothermal demand, or the
    log-mean sensible-heat factor when return_temp_c describes a stream that
    cools from demand_temp_c to that return temperature. Every option must
    satisfy demand_exergy <= source_exergy; an impossible conversion (for
    example a COP above Carnot) raises instead of being ranked.
    """

    energy = _nonnegative(demand_energy_mwh, "demand_energy_mwh")
    ambient_k = _kelvin(ambient_temp_c, "ambient_temp_c")
    demand_k = _kelvin(demand_temp_c, "demand_temp_c")
    if return_temp_c is None:
        demand_fx = thermal_exergy_factor(demand_k, ambient_k)
    else:
        demand_fx = sensible_heat_exergy_factor(
            demand_k,
            _kelvin(return_temp_c, "return_temp_c"),
            ambient_k,
        )
    demand_exergy = energy * demand_fx

    pool = _candidate_pool(candidates) or screening_candidates(
        demand_temp_c, ambient_temp_c
    )
    names = [candidate.name for candidate in pool]
    if len(set(names)) != len(names):
        raise ValueError("candidate names must be unique within one plan")

    ranked = sorted(
        (
            _assess_candidate(candidate, energy, demand_exergy, ambient_k)
            for candidate in pool
        ),
        key=lambda item: (
            item.exergy_destroyed_mwh,
            item.entropy_generated_mj_per_k,
            item.name,
        ),
    )
    reference_name = baseline_name if baseline_name is not None else ranked[-1].name
    reference = next((item for item in ranked if item.name == reference_name), None)
    if reference is None:
        raise ValueError(
            f"baseline {reference_name!r} is not one of the supplied candidates"
        )
    options = tuple(
        replace(
            item,
            exergy_destruction_avoided_mwh=(
                reference.exergy_destroyed_mwh - item.exergy_destroyed_mwh
            ),
            entropy_avoided_mj_per_k=(
                reference.entropy_generated_mj_per_k - item.entropy_generated_mj_per_k
            ),
        )
        for item in ranked
    )
    return ExergyMatchingPlan(
        demand_energy_mwh=energy,
        demand_temp_c=demand_temp_c,
        ambient_temp_c=ambient_temp_c,
        demand_fx=demand_fx,
        baseline_name=reference_name,
        best_option_name=options[0].name,
        options=options,
    )
