"""Live open-source material & chemical adapters filtered into Second-Law schemas.

Acts as the deterministic thermodynamic middleman between AI agents and public
scientific databases:
- Materials Project OPTIMADE (keyless, 150k+ crystals with r2SCAN/GGA+U stability)
  + optional Materials Project Summary API (`MP_API_KEY` for K, G -> E & band gap)
- NIST JARVIS-DFT OPTIMADE (keyless)
- Materials Cloud MC3D OPTIMADE (keyless)
- NOMAD OPTIMADE (keyless)
- NIH PubChem PUG-REST (keyless, 115M+ chemicals, organics, polymers, byproducts)
"""

from __future__ import annotations

import math
import os
import re
import urllib.parse
from typing import Any

from .open_sources_http import DEFAULT_TIMEOUT_S, OpenSourceError, fetch_json_cached
from .szargut_elements import (
    analyze_chemical_formula,
    parse_chemical_formula,
    to_optimade_reduced_formula,
)

_AVOGADRO = 6.02214076e23
_MP_ID_RE = re.compile(r"^mp-\d+$", re.IGNORECASE)

OPTIMADE_PROVIDERS: dict[str, dict[str, str]] = {
    "materials_project": {
        "name": "Materials Project (OPTIMADE)",
        "base_url": "https://optimade.materialsproject.org/v1/structures",
        "license": "CC-BY-4.0",
    },
    "jarvis_dft": {
        "name": "NIST JARVIS-DFT (OPTIMADE)",
        "base_url": "https://jarvis.nist.gov/optimade/jarvisdft/v1/structures",
        "license": "US-Gov-Public-Domain",
    },
    "materials_cloud": {
        "name": "Materials Cloud MC3D (OPTIMADE)",
        "base_url": "https://optimade.materialscloud.org/main/mc3d-pbe-v1/v1/structures",
        "license": "CC-BY-4.0",
    },
    "nomad": {
        "name": "NOMAD Repository (OPTIMADE)",
        "base_url": "https://nomad-lab.eu/prod/v1/optimade/v1/structures",
        "license": "CC-BY-4.0",
    },
}


def _cell_volume_a3(lattice: Any) -> float | None:
    """Compute scalar triple product |a . (b x c)| in cubic Angstroms."""
    if not isinstance(lattice, list) or len(lattice) != 3:
        return None
    try:
        a, b, c = ([float(v) for v in row] for row in lattice)
        if any(len(v) != 3 for v in (a, b, c)):
            return None
        cx = b[1] * c[2] - b[2] * c[1]
        cy = b[2] * c[0] - b[0] * c[2]
        cz = b[0] * c[1] - b[1] * c[0]
        vol = abs(a[0] * cx + a[1] * cy + a[2] * cz)
        return vol if vol > 1e-9 and math.isfinite(vol) else None
    except (TypeError, ValueError):
        return None


def _extract_mp_stability(
    attrs: dict[str, Any],
) -> tuple[float | None, float | None, str | None]:
    """Extract (formation_energy_ev_per_atom, energy_above_hull_ev, functional)."""
    stab = attrs.get("_mp_stability")
    if isinstance(stab, dict):
        for functional in ("r2scan", "gga_gga+u_r2scan", "gga_gga+u"):
            block = stab.get(functional)
            if isinstance(block, dict):
                fe = block.get("formation_energy_per_atom")
                eh = block.get("energy_above_hull")
                if fe is not None or eh is not None:
                    return (
                        float(fe) if fe is not None else None,
                        float(eh) if eh is not None else None,
                        functional,
                    )
    return None, None, None


def _normalize_optimade_entry(
    item: dict[str, Any],
    *,
    provider: str,
    ambient_temp_c: float,
) -> dict[str, Any]:
    """Strip 95% of raw OPTIMADE coordinate noise and compute Second-Law properties."""
    attrs = item.get("attributes") or {}
    material_id = str(item.get("id") or "")
    formula_reduced = str(
        attrs.get("chemical_formula_reduced")
        or attrs.get("chemical_formula_descriptive")
        or ""
    ).strip()
    formula_hill = str(attrs.get("chemical_formula_hill") or formula_reduced).strip()

    fe_ev_atom, e_hull_ev, functional = _extract_mp_stability(attrs)
    thermo = (
        analyze_chemical_formula(
            formula_reduced,
            formation_energy_ev_per_atom=fe_ev_atom,
            ambient_temp_c=ambient_temp_c,
        )
        if formula_reduced
        else None
    )

    volume_a3 = _cell_volume_a3(attrs.get("lattice_vectors"))
    density_kg_m3: float | None = None
    if volume_a3 is not None and formula_hill:
        try:
            cell_counts = parse_chemical_formula(formula_hill)
            cell_mass_g_mol = sum(
                analyze_chemical_formula(e)["molar_mass_g_per_mol"] * cnt
                for e, cnt in cell_counts.items()
            )
            # g/cm3 = (cell_mass_g_mol / N_A) / (volume_a3 * 1e-24 cm3); * 1000 -> kg/m3
            density_kg_m3 = round(
                (cell_mass_g_mol / _AVOGADRO) / (volume_a3 * 1e-24) * 1000.0, 2
            )
        except Exception:
            density_kg_m3 = None

    is_stable = e_hull_ev is not None and e_hull_ev <= 0.025
    record: dict[str, Any] = {
        "material_id": material_id,
        "provider": provider,
        "formula_reduced": formula_reduced,
        "formula_cell": formula_hill,
        "elements": attrs.get("elements") or [],
        "nsites": attrs.get("nsites"),
        "unit_cell_volume_a3": round(volume_a3, 4) if volume_a3 is not None else None,
        "density_kg_m3": density_kg_m3,
        "formation_energy_ev_per_atom": (
            round(fe_ev_atom, 5) if fe_ev_atom is not None else None
        ),
        "energy_above_hull_ev_per_atom": (
            round(e_hull_ev, 5) if e_hull_ev is not None else None
        ),
        "dft_functional": functional,
        "is_stable_on_hull": is_stable if e_hull_ev is not None else None,
        "space_group_number": attrs.get("space_group_it_number"),
    }
    if thermo is not None:
        record.update(
            {
                "molar_mass_g_per_mol": thermo["molar_mass_g_per_mol"],
                "formation_enthalpy_kj_per_mol": thermo[
                    "formation_enthalpy_kj_per_mol"
                ],
                "standard_chemical_exergy_kj_per_mol": thermo[
                    "standard_chemical_exergy_kj_per_mol"
                ],
                "standard_chemical_exergy_mj_per_kg": thermo[
                    "standard_chemical_exergy_mj_per_kg"
                ],
                "standard_chemical_exergy_mwh_ex_per_t": thermo[
                    "standard_chemical_exergy_mwh_ex_per_t"
                ],
                "ideal_elemental_demixing_mwh_ex_per_t": thermo[
                    "ideal_elemental_demixing_mwh_ex_per_t"
                ],
                "chemical_exergy_basis": thermo["chemical_exergy_basis"],
                "fidelity_tier": thermo["fidelity_tier"],
            }
        )
    return record


def _enrich_from_mp_summary_api(
    records: list[dict[str, Any]],
    *,
    api_key: str,
    timeout: float,
    use_cache: bool,
) -> bool:
    """Optionally enrich Materials Project records with K, G -> E and band gap."""
    mp_ids = [r["material_id"] for r in records if _MP_ID_RE.match(r["material_id"])]
    if not mp_ids:
        return False
    fields = "material_id,band_gap,bulk_modulus,shear_modulus,density,formation_energy_per_atom,energy_above_hull"
    qs = urllib.parse.urlencode(
        {"material_ids": ",".join(mp_ids[:5]), "_fields": fields}
    )
    url = f"https://api.materialsproject.org/materials/summary/?{qs}"
    try:
        payload, _ = fetch_json_cached(
            url,
            provider="materials_project_summary",
            headers={"X-API-KEY": api_key},
            timeout=timeout,
            use_cache=use_cache,
        )
    except OpenSourceError:
        return False

    by_id = {
        str(row.get("material_id")): row
        for row in (payload.get("data") or [])
        if isinstance(row, dict)
    }
    enriched = False
    for rec in records:
        row = by_id.get(rec["material_id"])
        if not row:
            continue
        enriched = True
        if row.get("band_gap") is not None:
            rec["band_gap_ev"] = round(float(row["band_gap"]), 4)
        bm = row.get("bulk_modulus")
        sm = row.get("shear_modulus")
        k_gpa = bm.get("vrh") if isinstance(bm, dict) else bm
        g_gpa = sm.get("vrh") if isinstance(sm, dict) else sm
        if k_gpa is not None and g_gpa is not None:
            k_val, g_val = float(k_gpa), float(g_gpa)
            rec["bulk_modulus_gpa"] = round(k_val, 3)
            rec["shear_modulus_gpa"] = round(g_val, 3)
            if (3.0 * k_val + g_val) > 0.0 and k_val > 0.0 and g_val > 0.0:
                rec["youngs_modulus_gpa"] = round(
                    (9.0 * k_val * g_val) / (3.0 * k_val + g_val), 3
                )
    return enriched


def fetch_optimade_material(
    query: str,
    *,
    provider: str = "materials_project",
    limit: int = 5,
    ambient_temp_c: float = 20.0,
    api_key: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Query Materials Project / JARVIS-DFT / Materials Cloud / NOMADE OPTIMADE."""
    q = str(query).strip()
    if not q:
        raise ValueError("query (chemical formula or mp-* ID) must not be empty.")
    prov = provider.strip().lower()
    if prov not in OPTIMADE_PROVIDERS:
        raise ValueError(
            f"Unknown OPTIMADE provider {provider!r}; expected one of {sorted(OPTIMADE_PROVIDERS)}."
        )
    n_lim = max(1, min(int(limit), 20))
    if _MP_ID_RE.match(q):
        filt = f'id="{q.lower()}"'
    else:
        reduced = to_optimade_reduced_formula(q)
        filt = f'chemical_formula_reduced="{reduced}"'

    base_url = OPTIMADE_PROVIDERS[prov]["base_url"]
    url = f"{base_url}?{urllib.parse.urlencode({'filter': filt, 'page_limit': n_lim})}"
    payload, provenance = fetch_json_cached(
        url, provider=prov, timeout=timeout, use_cache=use_cache
    )
    raw_items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        raise OpenSourceError(
            f"{prov} returned unexpected OPTIMADE response structure."
        )

    records = [
        _normalize_optimade_entry(item, provider=prov, ambient_temp_c=ambient_temp_c)
        for item in raw_items[:n_lim]
        if isinstance(item, dict)
    ]
    # Sort most thermodynamically stable (lowest energy_above_hull) first
    records.sort(
        key=lambda r: (
            r["energy_above_hull_ev_per_atom"] is None,
            r["energy_above_hull_ev_per_atom"]
            if r["energy_above_hull_ev_per_atom"] is not None
            else 999.0,
        )
    )

    mp_key = (api_key or os.environ.get("MP_API_KEY", "")).strip()
    mp_enriched = False
    if prov == "materials_project" and mp_key and records:
        mp_enriched = _enrich_from_mp_summary_api(
            records, api_key=mp_key, timeout=timeout, use_cache=use_cache
        )

    best = records[0] if records else None
    design_candidate = None
    if best and best.get("density_kg_m3"):
        chem_ex_mj_kg = max(
            5.0, float(best.get("standard_chemical_exergy_mj_per_kg") or 20.0)
        )
        design_candidate = {
            "id": best["material_id"],
            "name": f"{best['formula_reduced']} ({best['material_id']})",
            "category": "live_crystal",
            "density_kg_m3": best["density_kg_m3"],
            "youngs_modulus_gpa": best.get("youngs_modulus_gpa") or 100.0,
            "yield_strength_mpa": 250.0,
            "thermal_conductivity_w_mk": 20.0,
            "specific_heat_j_kgk": 700.0,
            "embodied_exergy_mj_kg": round(chem_ex_mj_kg, 4),
            "recycled_exergy_fraction": 0.35,
            "max_recycled_content": 0.70,
            "cost_usd_kg": 10.0,
            "max_service_temp_c": 600.0,
            "source": f"{OPTIMADE_PROVIDERS[prov]['name']} {best['material_id']}",
        }

    warnings: list[str] = []
    if prov == "materials_project" and not mp_enriched:
        warnings.append(
            "Fetched via keyless Materials Project OPTIMADE (density, r2SCAN/GGA+U "
            "formation enthalpy, hull stability, and Szargut chemical exergy). Set "
            "MP_API_KEY to also enrich with DFT bulk/shear/Young's moduli and band gap."
        )
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": prov,
        "query": q,
        "filter": filt,
        "count": len(records),
        "best_match": best,
        "records": records,
        "material_design_candidate": design_candidate,
        "mp_summary_enriched": mp_enriched,
        "license": OPTIMADE_PROVIDERS[prov]["license"],
        "provenance": provenance,
        "warnings": warnings,
    }


def fetch_pubchem_compound(
    query: str,
    *,
    ambient_temp_c: float = 20.0,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Query NIH PubChem PUG-REST (keyless) and compute Szargut chemical exergy."""
    q = str(query).strip()
    if not q:
        raise ValueError("query (compound name, CAS, or formula) must not be empty.")
    encoded = urllib.parse.quote(q, safe="")
    props = "MolecularFormula,MolecularWeight,IUPACName,CanonicalSMILES,XLogP"
    url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{encoded}/property/{props}/JSON"
    payload, provenance = fetch_json_cached(
        url, provider="pubchem", timeout=timeout, use_cache=use_cache
    )
    rows = (
        payload.get("PropertyTable", {}).get("Properties")
        if isinstance(payload, dict)
        else None
    )
    if not isinstance(rows, list) or not rows:
        raise OpenSourceError(f"PubChem returned no compound properties for {q!r}.")

    row = rows[0]
    formula = str(row.get("MolecularFormula") or "").strip()
    thermo = analyze_chemical_formula(formula, ambient_temp_c=ambient_temp_c)
    record = {
        "cid": row.get("CID"),
        "query": q,
        "iupac_name": row.get("IUPACName"),
        "formula": formula,
        "smiles": row.get("CanonicalSMILES") or row.get("ConnectivitySMILES"),
        "pubchem_molecular_weight_g_per_mol": (
            round(float(row["MolecularWeight"]), 4)
            if row.get("MolecularWeight") is not None
            else thermo["molar_mass_g_per_mol"]
        ),
        **thermo,
    }
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "pubchem",
        "query": q,
        "record": record,
        "circularity_input": {
            "material_code": formula,
            "molar_mass_g_per_mol": thermo["molar_mass_g_per_mol"],
            "reduction_gibbs_mj_per_kg": 0.0,
        },
        "license": "US-Gov-Public-Domain",
        "provenance": provenance,
        "warnings": [
            "Compound chemical exergy uses Szargut elemental sum screening (F1) "
            "unless a formation enthalpy is explicitly supplied."
        ],
    }
