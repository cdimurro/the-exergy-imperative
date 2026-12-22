"""Live keyless industrial, grid, macro, and scientific-literature open adapters.

Also exposes the unified ``list_open_sources()`` catalog and
``lookup_open_source()`` dispatcher across all 15 live-verified keyless sources.
"""

from __future__ import annotations

import os
import urllib.parse
from datetime import datetime, timezone
from typing import Any

from .open_sources_environment import (
    fetch_nasa_power_site,
    fetch_open_meteo_site,
    fetch_pvgis_solar,
    fetch_usgs_water_sink,
)
from .open_sources_http import DEFAULT_TIMEOUT_S, OpenSourceError, fetch_json_cached
from .open_sources_materials import fetch_optimade_material, fetch_pubchem_compound

OPEN_SOURCES_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "source": "materials_project",
        "domain": "materials",
        "keyless": True,
        "optional_env_key": "MP_API_KEY",
        "description": "150k+ inorganic crystals via OPTIMADE (density, r2SCAN/GGA+U formation enthalpy, hull stability, Szargut chemical exergy; K/G/E & band gap with MP_API_KEY).",
        "required_params": ["query (formula or mp-* ID)"],
    },
    {
        "source": "jarvis_dft",
        "domain": "materials",
        "keyless": True,
        "description": "NIST JARVIS-DFT crystals (alloys, thermoelectrics, solar, 2D) -> density & Szargut chemical exergy.",
        "required_params": ["query (chemical formula)"],
    },
    {
        "source": "materials_cloud",
        "domain": "materials",
        "keyless": True,
        "description": "EPFL Materials Cloud MC3D inorganic crystals -> density & Szargut chemical exergy.",
        "required_params": ["query (chemical formula)"],
    },
    {
        "source": "nomad",
        "domain": "materials",
        "keyless": True,
        "description": "NOMAD computational materials repository -> density & Szargut chemical exergy.",
        "required_params": ["query (chemical formula)"],
    },
    {
        "source": "pubchem",
        "domain": "chemistry",
        "keyless": True,
        "description": "NIH PubChem (115M+ chemicals, fuels, polymers, byproducts) -> formula, molar mass, Szargut chemical exergy & circularity input.",
        "required_params": ["query (compound name, CAS, or formula)"],
    },
    {
        "source": "nasa_power",
        "domain": "environment",
        "keyless": True,
        "description": "NASA POWER 30-yr climatology -> local dead-state T0, Petela solar exergy, 50m wind kinetic exergy flux.",
        "required_params": ["latitude", "longitude"],
    },
    {
        "source": "open_meteo",
        "domain": "environment",
        "keyless": True,
        "description": "Open-Meteo live weather & geocoding -> live/daily T0 dead state and solar exergy by city name or lat/lon.",
        "required_params": ["query (city name) OR latitude + longitude"],
    },
    {
        "source": "pvgis",
        "domain": "environment",
        "keyless": True,
        "description": "EU JRC PVGIS solar calculator -> annual PV electricity yield and Second-Law PV exergy efficiency.",
        "required_params": ["latitude", "longitude"],
    },
    {
        "source": "usgs_water",
        "domain": "environment",
        "keyless": True,
        "description": "USGS Water Services live gauges -> river water T0, SI streamflow, and watershed cooling-plume MW limit.",
        "required_params": ["query (USGS site_id, e.g. '01646500')"],
    },
    {
        "source": "epa_tri",
        "domain": "industrial_waste",
        "keyless": True,
        "description": "US EPA Envirofacts TRI -> live US industrial chemical-waste facilities by state or chemical.",
        "required_params": ["query (2-letter US state e.g. 'OH' or chemical name)"],
    },
    {
        "source": "epa_ghgrp",
        "domain": "industrial_emissions",
        "keyless": True,
        "description": "US EPA Envirofacts GHGRP -> live US large industrial GHG emitting facilities by state.",
        "required_params": ["query (2-letter US state e.g. 'TX')"],
    },
    {
        "source": "energy_charts",
        "domain": "grid",
        "keyless": True,
        "description": "Fraunhofer ISE Energy-Charts -> live European electricity generation mix & renewable share by country code (e.g. 'de', 'fr').",
        "required_params": ["query (2-letter EU country code, default 'de')"],
    },
    {
        "source": "uk_carbon_intensity",
        "domain": "grid",
        "keyless": True,
        "description": "UK National Grid live carbon intensity (gCO2/kWh and tCO2e/MWh).",
        "required_params": [],
    },
    {
        "source": "world_bank",
        "domain": "macro",
        "keyless": True,
        "description": "World Bank Open Data -> country energy & industrial macro indicators (default EG.USE.PCAP.KG.OE).",
        "required_params": ["query (ISO-3 country code, e.g. 'DEU', 'USA')"],
    },
    {
        "source": "openalex",
        "domain": "literature",
        "keyless": True,
        "optional_env_key": "OPENALEX_API_KEY",
        "description": "OpenAlex (250M+ peer-reviewed papers) -> compact titles, DOIs, years, venues, and citation counts.",
        "required_params": ["query (scientific search string)"],
    },
)


def list_open_sources(domain: str | None = None) -> list[dict[str, Any]]:
    """List all supported keyless open scientific & engineering API adapters."""
    if not domain:
        return [dict(item) for item in OPEN_SOURCES_CATALOG]
    d = domain.strip().lower()
    return [dict(item) for item in OPEN_SOURCES_CATALOG if item["domain"] == d]


def fetch_epa_tri(
    query: str,
    *,
    limit: int = 10,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch normalized US EPA TRI industrial facilities (by 2-letter state or chemical)."""
    q = str(query).strip().upper()
    if not q:
        raise ValueError(
            "query must be a 2-letter US state (e.g. 'OH') or chemical name."
        )
    n = max(1, min(int(limit), 25))
    if len(q) == 2 and q.isascii() and q.isalpha():
        url = f"https://data.epa.gov/efservice/tri_facility/state_abbr/{q}/rows/0:{n - 1}/JSON"
        mode = "state_facilities"
    else:
        enc = urllib.parse.quote(q, safe="")
        url = f"https://data.epa.gov/efservice/tri_reporting_form/chemical_name/{enc}/rows/0:{n - 1}/JSON"
        mode = "chemical_reports"
    payload, provenance = fetch_json_cached(
        url, provider="epa_tri", timeout=timeout, use_cache=use_cache
    )
    rows = payload if isinstance(payload, list) else []
    normalized = []
    for row in rows[:n]:
        if mode == "state_facilities":
            normalized.append(
                {
                    "tri_facility_id": row.get("tri_facility_id"),
                    "facility_name": row.get("facility_name"),
                    "city": row.get("city_name"),
                    "state": row.get("state_abbr"),
                    "county": row.get("county_name"),
                    "latitude": row.get("pref_latitude"),
                    "longitude": row.get("pref_longitude"),
                }
            )
        else:
            normalized.append(
                {
                    "tri_facility_id": row.get("tri_facility_id"),
                    "chemical_name": row.get("chemical_name") or q,
                    "tri_chem_id": row.get("tri_chem_id"),
                    "reporting_year": row.get("reporting_year"),
                    "doc_ctrl_num": row.get("doc_ctrl_num"),
                }
            )
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "epa_tri",
        "mode": mode,
        "query": q,
        "count": len(normalized),
        "records": normalized,
        "fidelity_tier": "F3",
        "license": "US-Gov-Public-Domain",
        "provenance": provenance,
    }


def fetch_epa_ghgrp(
    state: str,
    *,
    limit: int = 10,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch normalized US EPA GHGRP large industrial emitter facilities by state."""
    st = str(state).strip().upper()
    if len(st) != 2 or not st.isascii() or not st.isalpha():
        raise ValueError("query must be a 2-letter US state abbreviation (e.g. 'TX').")
    n = max(1, min(int(limit), 25))
    url = f"https://data.epa.gov/efservice/pub_dim_facility/state/{st}/rows/0:{n - 1}/JSON"
    payload, provenance = fetch_json_cached(
        url, provider="epa_ghgrp", timeout=timeout, use_cache=use_cache
    )
    rows = payload if isinstance(payload, list) else []
    records = [
        {
            "facility_id": r.get("facility_id"),
            "facility_name": r.get("facility_name"),
            "city": r.get("city"),
            "state": r.get("state"),
            "naics_code": r.get("naics_code"),
            "latitude": r.get("latitude"),
            "longitude": r.get("longitude"),
            "year": r.get("year"),
        }
        for r in rows[:n]
    ]
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "epa_ghgrp",
        "query": st,
        "count": len(records),
        "records": records,
        "fidelity_tier": "F3",
        "license": "US-Gov-Public-Domain",
        "provenance": provenance,
    }


def fetch_energy_charts_grid(
    country: str = "de",
    *,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch live European generation mix from Fraunhofer ISE Energy-Charts."""
    cc = str(country).strip().lower() or "de"
    url = f"https://api.energy-charts.info/public_power?{urllib.parse.urlencode({'country': cc})}"
    payload, provenance = fetch_json_cached(
        url,
        provider="energy_charts",
        timeout=timeout,
        use_cache=use_cache,
        ttl_seconds=900.0,
    )
    ts_list = payload.get("unix_seconds") or []
    ptypes = payload.get("production_types") or []
    if not ts_list or not ptypes:
        raise OpenSourceError(
            f"Energy-Charts returned no power data for country {cc!r}."
        )

    # Pick the latest index with non-null data
    idx = len(ts_list) - 1
    while idx > 0 and all((p.get("data") or [None])[idx] is None for p in ptypes):
        idx -= 1
    ts_iso = datetime.fromtimestamp(int(ts_list[idx]), tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    mix_mw: dict[str, float] = {}
    renewable_mw = 0.0
    total_gen_mw = 0.0
    renewable_keys = ("solar", "wind", "hydro", "biomass", "geothermal", "renewable")
    for p in ptypes:
        name = str(p.get("name") or "")
        data = p.get("data") or []
        val = data[idx] if idx < len(data) else None
        if val is None or name.lower() in {
            "load",
            "residual load",
            "cross border electricity trading",
        }:
            continue
        fv = float(val)
        if fv <= 0.0:
            continue
        mix_mw[name] = round(fv, 1)
        total_gen_mw += fv
        if (
            any(k in name.lower() for k in renewable_keys)
            and "pumped" not in name.lower()
        ):
            renewable_mw += fv

    ren_share = (100.0 * renewable_mw / total_gen_mw) if total_gen_mw > 0 else 0.0
    top_carriers = dict(sorted(mix_mw.items(), key=lambda kv: kv[1], reverse=True)[:8])
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "energy_charts",
        "country": cc.upper(),
        "timestamp_utc": ts_iso,
        "total_generation_gw": round(total_gen_mw / 1000.0, 3),
        "renewable_generation_gw": round(renewable_mw / 1000.0, 3),
        "renewable_share_pct": round(ren_share, 2),
        "top_carriers_mw": top_carriers,
        "fidelity_tier": "F3",
        "license": "CC-BY-4.0",
        "provenance": provenance,
    }


def fetch_uk_carbon_intensity(
    *, timeout: float = DEFAULT_TIMEOUT_S, use_cache: bool = True
) -> dict[str, Any]:
    """Fetch live GB grid carbon intensity (gCO2/kWh and tCO2e/MWh)."""
    url = "https://api.carbonintensity.org.uk/intensity"
    payload, provenance = fetch_json_cached(
        url,
        provider="uk_carbon_intensity",
        timeout=timeout,
        use_cache=use_cache,
        ttl_seconds=900.0,
    )
    row = (payload.get("data") or [{}])[0]
    inten = row.get("intensity") or {}
    actual = inten.get("actual")
    forecast = inten.get("forecast")
    val = float(actual if actual is not None else (forecast or 0.0))
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "uk_carbon_intensity",
        "window_from": row.get("from"),
        "window_to": row.get("to"),
        "actual_gco2_per_kwh": actual,
        "forecast_gco2_per_kwh": forecast,
        "grid_emission_tco2e_per_mwh": round(val / 1000.0, 4),
        "index": inten.get("index"),
        "fidelity_tier": "F3",
        "license": "CC-BY-4.0",
        "provenance": provenance,
    }


def fetch_world_bank_indicator(
    country_iso3: str,
    *,
    indicator: str = "EG.USE.PCAP.KG.OE",
    limit: int = 5,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch compact World Bank macro energy/industrial indicator series."""
    cc = str(country_iso3).strip().upper()
    if not cc:
        raise ValueError("query must be a World Bank ISO-3 country code (e.g. 'DEU').")
    n = max(1, min(int(limit), 20))
    url = f"https://api.worldbank.org/v2/country/{urllib.parse.quote(cc)}/indicator/{urllib.parse.quote(indicator)}?format=json&per_page={n * 3}"
    payload, provenance = fetch_json_cached(
        url, provider="world_bank", timeout=timeout, use_cache=use_cache
    )
    rows = (
        payload[1]
        if isinstance(payload, list)
        and len(payload) > 1
        and isinstance(payload[1], list)
        else []
    )
    series = [
        {"year": r.get("date"), "value": r.get("value")}
        for r in rows
        if r.get("value") is not None
    ][:n]
    ind_name = rows[0].get("indicator", {}).get("value") if rows else indicator
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "world_bank",
        "country": cc,
        "indicator_id": indicator,
        "indicator_name": ind_name,
        "latest": series[0] if series else None,
        "series": series,
        "fidelity_tier": "F2",
        "license": "CC-BY-4.0",
        "provenance": provenance,
    }


def fetch_openalex_literature(
    query: str,
    *,
    limit: int = 5,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch compact peer-reviewed literature citations & DOIs from OpenAlex."""
    q = str(query).strip()
    if not q:
        raise ValueError("query must not be empty for OpenAlex search.")
    n = max(1, min(int(limit), 15))
    params: dict[str, Any] = {"search": q, "per-page": n}
    oa_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if oa_key:
        params["api_key"] = oa_key
    url = f"https://api.openalex.org/works?{urllib.parse.urlencode(params)}"
    payload, provenance = fetch_json_cached(
        url, provider="openalex", timeout=timeout, use_cache=use_cache
    )
    works = []
    for w in (payload.get("results") or [])[:n]:
        authors = [
            a.get("author", {}).get("display_name")
            for a in (w.get("authorships") or [])[:4]
            if a.get("author")
        ]
        venue = ((w.get("primary_location") or {}).get("source") or {}).get(
            "display_name"
        )
        works.append(
            {
                "title": w.get("display_name"),
                "year": w.get("publication_year"),
                "doi": w.get("doi"),
                "cited_by_count": w.get("cited_by_count"),
                "venue": venue,
                "authors": authors,
            }
        )
    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "openalex",
        "query": q,
        "count": len(works),
        "works": works,
        "fidelity_tier": "F2",
        "license": "CC0-1.0",
        "provenance": provenance,
    }


def lookup_open_source(
    source: str,
    *,
    query: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    indicator: str | None = None,
    limit: int = 5,
    ambient_temp_c: float = 20.0,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Unified dispatcher across all 15 live keyless scientific & engineering sources."""
    src = str(source).strip().lower()
    if src in {"materials_project", "jarvis_dft", "materials_cloud", "nomad"}:
        if not query:
            raise ValueError(
                f"query (formula or mp-* ID) is required for source={src!r}."
            )
        return fetch_optimade_material(
            query,
            provider=src,
            limit=limit,
            ambient_temp_c=ambient_temp_c,
            timeout=timeout,
            use_cache=use_cache,
        )
    if src == "pubchem":
        if not query:
            raise ValueError(
                "query (compound name, CAS, or formula) is required for source='pubchem'."
            )
        return fetch_pubchem_compound(
            query, ambient_temp_c=ambient_temp_c, timeout=timeout, use_cache=use_cache
        )
    if src == "nasa_power":
        if latitude is None or longitude is None:
            raise ValueError(
                "latitude and longitude are required for source='nasa_power'."
            )
        return fetch_nasa_power_site(
            latitude, longitude, timeout=timeout, use_cache=use_cache
        )
    if src == "open_meteo":
        return fetch_open_meteo_site(
            query=query,
            latitude=latitude,
            longitude=longitude,
            timeout=timeout,
            use_cache=use_cache,
        )
    if src == "pvgis":
        if latitude is None or longitude is None:
            raise ValueError("latitude and longitude are required for source='pvgis'.")
        return fetch_pvgis_solar(
            latitude,
            longitude,
            ambient_temp_c=ambient_temp_c,
            timeout=timeout,
            use_cache=use_cache,
        )
    if src == "usgs_water":
        if not query:
            raise ValueError(
                "query (USGS site_id, e.g. '01646500') is required for source='usgs_water'."
            )
        return fetch_usgs_water_sink(query, timeout=timeout, use_cache=use_cache)
    if src == "epa_tri":
        if not query:
            raise ValueError(
                "query (2-letter US state or chemical name) is required for source='epa_tri'."
            )
        return fetch_epa_tri(query, limit=limit, timeout=timeout, use_cache=use_cache)
    if src == "epa_ghgrp":
        if not query:
            raise ValueError(
                "query (2-letter US state) is required for source='epa_ghgrp'."
            )
        return fetch_epa_ghgrp(query, limit=limit, timeout=timeout, use_cache=use_cache)
    if src == "energy_charts":
        return fetch_energy_charts_grid(
            query or "de", timeout=timeout, use_cache=use_cache
        )
    if src == "uk_carbon_intensity":
        return fetch_uk_carbon_intensity(timeout=timeout, use_cache=use_cache)
    if src == "world_bank":
        if not query:
            raise ValueError(
                "query (ISO-3 country code, e.g. 'DEU') is required for source='world_bank'."
            )
        return fetch_world_bank_indicator(
            query,
            indicator=indicator or "EG.USE.PCAP.KG.OE",
            limit=limit,
            timeout=timeout,
            use_cache=use_cache,
        )
    if src == "openalex":
        if not query:
            raise ValueError("query is required for source='openalex'.")
        return fetch_openalex_literature(
            query, limit=limit, timeout=timeout, use_cache=use_cache
        )
    valid = ", ".join(item["source"] for item in OPEN_SOURCES_CATALOG)
    raise ValueError(f"Unknown open source {source!r}; expected one of: {valid}")
