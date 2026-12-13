"""Built-in screening supply candidates for Exergy Matching.

These defaults are illustrative ordering aids, not measurements of any site:
each carries a note naming its efficiency, quality factor, or emission
assumption so a caller can replace it with measured data.
"""

from __future__ import annotations

from .formulas import petela_exergy_factor, thermal_exergy_factor
from .matching_types import SupplyCandidate, _kelvin


def screening_candidates(
    demand_temp_c: float, ambient_temp_c: float
) -> tuple[SupplyCandidate, ...]:
    """Illustrative default options for a heat demand at one temperature."""

    ambient_k = _kelvin(ambient_temp_c, "ambient_temp_c")
    demand_k = _kelvin(demand_temp_c, "demand_temp_c")
    options = [
        SupplyCandidate(
            "natural-gas-boiler",
            "natural-gas",
            1.04,
            first_law_efficiency=0.85,
            emission_factor_tco2e_per_mwh=0.20196,
            notes=(
                "Screening default: 85% thermal efficiency, fuel chemical exergy "
                "factor 1.04, natural-gas HHV CO2 factor."
            ),
        ),
        SupplyCandidate(
            "electric-resistance",
            "electricity",
            1.0,
            first_law_efficiency=0.99,
            notes=(
                "Screening default: 99% conversion of electricity to heat. Supply "
                "the local grid emission factor to include power-sector emissions."
            ),
        ),
    ]
    if demand_k > ambient_k:
        carnot_cop = demand_k / (demand_k - ambient_k)
        options.append(
            SupplyCandidate(
                "air-source-heat-pump",
                "electricity",
                1.0,
                cop=0.5 * carnot_cop,
                notes=(
                    "Screening default: COP capped at 50% of the Carnot COP "
                    f"({carnot_cop:.2f}) for this lift."
                ),
            )
        )
        options.append(
            SupplyCandidate(
                "waste-heat-cascade",
                "waste-heat",
                thermal_exergy_factor(demand_k, ambient_k),
                first_law_efficiency=0.95,
                notes=(
                    "Screening default: an idealized waste-heat stream supplied at "
                    "the demand temperature with 95% delivery. Replace with the "
                    "measured source temperature and availability."
                ),
            )
        )
    if demand_temp_c <= 100.0:
        options.append(
            SupplyCandidate(
                "solar-thermal",
                "solar-radiation",
                petela_exergy_factor(ambient_k),
                first_law_efficiency=0.50,
                notes=(
                    "Screening default: 50% collector yield with Petela radiation "
                    "exergy factor at the ambient reference."
                ),
            )
        )
    return tuple(options)
