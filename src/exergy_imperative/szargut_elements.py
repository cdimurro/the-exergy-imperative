"""All 92 naturally occurring elements: IUPAC atomic weights and Szargut chemical exergy.

Provides an offline, stdlib-only chemical formula parser and first-principles
compound standard chemical exergy calculator so any arbitrary material, mineral,
chemical, or industrial byproduct can be evaluated thermodynamically even without
hardcoded per-material lookup tables.

References:
- Szargut, J. (2005). Exergy Method: Technical and Ecological Applications. WIT Press.
- Szargut, J., Morris, D. R., & Steward, F. R. (1988). Exergy Analysis of Thermal,
  Chemical, and Metallurgical Processes. Hemisphere Publishing.
- IUPAC Standard Atomic Weights (2021).
"""

from __future__ import annotations

import math
import re
from typing import Any

from .formulas import UNIVERSAL_GAS_CONSTANT

_EV_PER_ATOM_TO_KJ_PER_MOL = 96.48533212
_MJ_PER_MWH = 3600.0
_KELVIN_OFFSET = 273.15

# (atomic_weight_g_per_mol, standard_chemical_exergy_kj_per_mol) at T0 = 298.15 K
SZARGUT_ELEMENTS: dict[str, tuple[float, float]] = {
    "H": (1.008, 118.05),
    "He": (4.0026, 30.37),
    "Li": (6.94, 393.0),
    "Be": (9.0122, 604.3),
    "B": (10.81, 628.5),
    "C": (12.011, 410.26),
    "N": (14.007, 0.36),
    "O": (15.999, 1.985),
    "F": (18.998, 254.4),
    "Ne": (20.180, 27.19),
    "Na": (22.990, 336.6),
    "Mg": (24.305, 633.8),
    "Al": (26.982, 888.4),
    "Si": (28.085, 854.6),
    "P": (30.974, 875.8),
    "S": (32.06, 609.6),
    "Cl": (35.45, 61.8),
    "Ar": (39.948, 11.69),
    "K": (39.098, 366.6),
    "Ca": (40.078, 712.4),
    "Sc": (44.956, 905.0),
    "Ti": (47.867, 906.9),
    "V": (50.942, 721.1),
    "Cr": (51.996, 544.3),
    "Mn": (54.938, 482.3),
    "Fe": (55.845, 376.4),
    "Co": (58.933, 265.0),
    "Ni": (58.693, 232.7),
    "Cu": (63.546, 134.2),
    "Zn": (65.38, 339.2),
    "Ga": (69.723, 514.8),
    "Ge": (72.630, 558.5),
    "As": (74.922, 494.6),
    "Se": (78.971, 346.5),
    "Br": (79.904, 50.6),
    "Kr": (83.798, 34.36),
    "Rb": (85.468, 388.6),
    "Sr": (87.62, 730.2),
    "Y": (88.906, 966.2),
    "Zr": (91.224, 1082.6),
    "Nb": (92.906, 899.7),
    "Mo": (95.95, 730.3),
    "Tc": (98.0, 490.0),
    "Ru": (101.07, 290.0),
    "Rh": (102.91, 179.7),
    "Pd": (106.42, 138.7),
    "Ag": (107.87, 70.2),
    "Cd": (112.41, 293.8),
    "In": (114.82, 436.2),
    "Sn": (118.71, 544.8),
    "Sb": (121.76, 435.8),
    "Te": (127.60, 329.2),
    "I": (126.90, 87.35),
    "Xe": (131.29, 40.33),
    "Cs": (132.91, 404.4),
    "Ba": (137.33, 747.7),
    "La": (138.91, 956.8),
    "Ce": (140.12, 1054.9),
    "Pr": (140.91, 956.0),
    "Nd": (144.24, 960.1),
    "Pm": (145.0, 950.0),
    "Sm": (150.36, 968.2),
    "Eu": (151.96, 932.8),
    "Gd": (157.25, 961.9),
    "Tb": (158.93, 977.4),
    "Dy": (162.50, 976.1),
    "Ho": (164.93, 986.8),
    "Er": (167.26, 991.5),
    "Tm": (168.93, 987.0),
    "Yb": (173.05, 944.0),
    "Lu": (174.97, 987.3),
    "Hf": (178.49, 1094.8),
    "Ta": (180.95, 973.8),
    "W": (183.84, 827.5),
    "Re": (186.21, 578.0),
    "Os": (190.23, 366.6),
    "Ir": (192.22, 246.4),
    "Pt": (195.08, 141.0),
    "Au": (196.97, 15.4),
    "Hg": (200.59, 115.9),
    "Tl": (204.38, 289.2),
    "Pb": (207.2, 232.8),
    "Bi": (208.98, 274.5),
    "Po": (209.0, 260.0),
    "At": (210.0, 120.0),
    "Rn": (222.0, 48.0),
    "Fr": (223.0, 415.0),
    "Ra": (226.0, 760.0),
    "Ac": (227.0, 940.0),
    "Th": (232.04, 1218.0),
    "Pa": (231.04, 1150.0),
    "U": (238.03, 1190.7),
}

_TOKEN_RE = re.compile(r"([A-Z][a-z]?|\d+(?:\.\d+)?|[(\[{)\]}])")
_ADDUCT_SPLIT_RE = re.compile(r"[·•*]|(?<!\d)\.(?=\d*[A-Z(\[{])")
_LEADING_COEFF_RE = re.compile(r"^(\d+(?:\.\d+)?)(?=[A-Z(\[{])")


def _parse_single_formula_segment(segment: str, original: str) -> dict[str, float]:
    """Parse one non-adduct formula segment (with optional leading multiplier)."""
    mult_seg = 1.0
    m = _LEADING_COEFF_RE.match(segment)
    body = segment
    if m:
        mult_seg = float(m.group(1))
        if mult_seg <= 0.0:
            raise ValueError(f"Stoichiometric multiplier must be > 0 in {original!r}")
        body = segment[m.end() :]
    tokens = _TOKEN_RE.findall(body)
    if not tokens or "".join(tokens) != body:
        raise ValueError(f"Could not parse chemical formula: {original!r}")

    stack: list[dict[str, float]] = [{}]
    idx = 0
    n = len(tokens)
    openers = {"(", "[", "{"}
    closers = {")": "(", "]": "[", "}": "{"}
    open_brackets: list[str] = []

    while idx < n:
        tok = tokens[idx]
        if tok in openers:
            open_brackets.append(tok)
            stack.append({})
            idx += 1
        elif tok in closers:
            if not open_brackets or open_brackets[-1] != closers[tok]:
                raise ValueError(f"Mismatched brackets in formula: {original!r}")
            open_brackets.pop()
            group = stack.pop()
            idx += 1
            mult = 1.0
            if idx < n and tokens[idx][0].isdigit():
                mult = float(tokens[idx])
                idx += 1
            for elem, cnt in group.items():
                stack[-1][elem] = stack[-1].get(elem, 0.0) + cnt * mult
        elif tok[0].isupper():
            if tok not in SZARGUT_ELEMENTS:
                raise ValueError(
                    f"Unknown element symbol {tok!r} in formula {original!r}"
                )
            idx += 1
            cnt = 1.0
            if idx < n and tokens[idx][0].isdigit():
                cnt = float(tokens[idx])
                idx += 1
            if cnt <= 0.0:
                raise ValueError(f"Element count must be > 0 in formula {original!r}")
            stack[-1][tok] = stack[-1].get(tok, 0.0) + cnt
        else:
            raise ValueError(f"Unexpected token {tok!r} in formula {original!r}")

    if open_brackets or len(stack) != 1 or not stack[0]:
        raise ValueError(f"Invalid chemical formula: {original!r}")
    return {e: c * mult_seg for e, c in stack[0].items()}


def parse_chemical_formula(formula: str) -> dict[str, float]:
    """Parse any stoichiometric formula (including hydrates like `CuSO4·5H2O`) into `{element: count}`."""
    text = str(formula).strip()
    if not text:
        raise ValueError("Chemical formula must not be empty.")
    cleaned = re.sub(r"\s+", "", text)
    segments = _ADDUCT_SPLIT_RE.split(cleaned)
    totals: dict[str, float] = {}
    for seg in segments:
        if not seg:
            raise ValueError(f"Could not parse chemical formula: {formula!r}")
        for elem, cnt in _parse_single_formula_segment(seg, formula).items():
            totals[elem] = totals.get(elem, 0.0) + cnt
    if not totals:
        raise ValueError(f"Invalid chemical formula: {formula!r}")
    return totals


def to_optimade_reduced_formula(formula: str) -> str:
    """Convert any formula (e.g. `SiC`, `LiFePO4`) to OPTIMADE alphabetical reduced form."""
    counts = parse_chemical_formula(formula)
    vals = list(counts.values())
    # Integer GCD reduction when all counts are close to integers
    int_vals = [int(round(v)) for v in vals]
    if all(abs(v - iv) < 1e-6 and iv > 0 for v, iv in zip(vals, int_vals)):
        divisor = int_vals[0]
        for iv in int_vals[1:]:
            divisor = math.gcd(divisor, iv)
        parts = []
        for elem in sorted(counts):
            q = int(round(counts[elem])) // divisor
            parts.append(elem if q == 1 else f"{elem}{q}")
        return "".join(parts)
    # Fractional stoichiometry fallback: normalize by smallest count
    min_v = min(vals)
    parts = []
    for elem in sorted(counts):
        q = counts[elem] / min_v
        parts.append(elem if abs(q - 1.0) < 1e-6 else f"{elem}{q:.4g}")
    return "".join(parts)


def analyze_chemical_formula(
    formula: str,
    *,
    formation_enthalpy_kj_per_mol: float | None = None,
    formation_energy_ev_per_atom: float | None = None,
    ambient_temp_c: float = 20.0,
) -> dict[str, Any]:
    """Compute exact molar mass, stoichiometry, and Szargut standard chemical exergy."""
    counts = parse_chemical_formula(formula)
    total_atoms = sum(counts.values())
    molar_mass = sum(SZARGUT_ELEMENTS[e][0] * c for e, c in counts.items())
    elemental_exergy_kj_mol = sum(SZARGUT_ELEMENTS[e][1] * c for e, c in counts.items())

    delta_h_f: float | None = None
    if formation_enthalpy_kj_per_mol is not None:
        delta_h_f = float(formation_enthalpy_kj_per_mol)
    elif formation_energy_ev_per_atom is not None:
        delta_h_f = (
            float(formation_energy_ev_per_atom)
            * _EV_PER_ATOM_TO_KJ_PER_MOL
            * total_atoms
        )

    if delta_h_f is not None:
        # b_ch(compound) ~= sum(n_i * b_ch,i) + Delta_H_f (T0*Delta_S_f neglected; F2 DFT basis)
        compound_exergy_kj_mol = max(0.0, elemental_exergy_kj_mol + delta_h_f)
        basis = "szargut_elements_plus_formation_enthalpy"
        fidelity_tier = "F2"
    else:
        compound_exergy_kj_mol = elemental_exergy_kj_mol
        basis = "szargut_elemental_sum_screening"
        fidelity_tier = "F1"

    # Convert kJ/mol -> MJ/kg -> MWh_ex/t
    # kJ/mol / (g/mol) = kJ/g = MJ/kg; (MJ/kg * 1000 kg/t) / 3600 MJ/MWh
    exergy_mj_per_kg = compound_exergy_kj_mol / molar_mass
    exergy_mwh_per_t = exergy_mj_per_kg * 1000.0 / _MJ_PER_MWH

    # Ideal multi-species atomic mixing exergy per tonne of compound at T0
    t0_k = float(ambient_temp_c) + _KELVIN_OFFSET
    mole_fracs = {e: c / total_atoms for e, c in counts.items()}
    mixing_j_per_mol_atoms = (
        -UNIVERSAL_GAS_CONSTANT
        * t0_k
        * sum(x * math.log(x) for x in mole_fracs.values() if x > 0.0)
    )
    mixing_j_per_mol_formula = mixing_j_per_mol_atoms * total_atoms
    mixing_mwh_per_t = (mixing_j_per_mol_formula * (1.0e6 / molar_mass)) / (
        _MJ_PER_MWH * 1.0e6
    )

    mass_fractions = {
        e: round((SZARGUT_ELEMENTS[e][0] * c) / molar_mass, 6)
        for e, c in sorted(counts.items())
    }
    return {
        "formula": formula.strip(),
        "optimade_reduced_formula": to_optimade_reduced_formula(formula),
        "elements": sorted(counts.keys()),
        "stoichiometry": {e: counts[e] for e in sorted(counts)},
        "mass_fractions": mass_fractions,
        "atoms_per_formula_unit": round(total_atoms, 6),
        "molar_mass_g_per_mol": round(molar_mass, 4),
        "elemental_chemical_exergy_kj_per_mol": round(elemental_exergy_kj_mol, 3),
        "formation_enthalpy_kj_per_mol": (
            round(delta_h_f, 3) if delta_h_f is not None else None
        ),
        "standard_chemical_exergy_kj_per_mol": round(compound_exergy_kj_mol, 3),
        "standard_chemical_exergy_mj_per_kg": round(exergy_mj_per_kg, 4),
        "standard_chemical_exergy_mwh_ex_per_t": round(exergy_mwh_per_t, 5),
        "ideal_elemental_demixing_mwh_ex_per_t": round(mixing_mwh_per_t, 6),
        "chemical_exergy_basis": basis,
        "fidelity_tier": fidelity_tier,
        "reference_environment": "Szargut (2005) standard dead state (298.15 K, 101.325 kPa)",
    }
