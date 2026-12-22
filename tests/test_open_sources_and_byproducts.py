"""Offline unit & MCP integration tests for Szargut 92-element chemistry,
15 keyless open scientific API adapters, and 18 industrial byproduct pathways."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

import exergy_imperative as xi
from exergy_imperative.byproduct_valorization import (
    BYPRODUCT_CATALOG,
    list_byproduct_catalog,
    screen_byproduct_valorization,
)
from exergy_imperative.mcp_server import create_mcp_server
from exergy_imperative.open_sources_http import OpenSourceError, fetch_json_cached
from exergy_imperative.open_sources_industrial import (
    OPEN_SOURCES_CATALOG,
    list_open_sources,
    lookup_open_source,
)
from exergy_imperative.szargut_elements import (
    SZARGUT_ELEMENTS,
    analyze_chemical_formula,
    parse_chemical_formula,
    to_optimade_reduced_formula,
)


class _FakeHTTPResponse:
    def __init__(self, payload: Any) -> None:
        self._raw = (
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload).encode("utf-8")
        )

    def read(self, size: int = -1) -> bytes:
        return self._raw if size is None or size < 0 else self._raw[:size]

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _rpc(server, method: str, params: dict | None = None, req_id: int = 1) -> dict:
    response = server.handle_message(
        {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    )
    assert response is not None
    assert "result" in response, response
    return response["result"]


def _call_tool(server, name: str, arguments: dict | None = None) -> dict:
    raw = _rpc(server, "tools/call", {"name": name, "arguments": arguments or {}})
    assert raw["isError"] is False, raw
    return json.loads(raw["content"][0]["text"])


def test_mcp_live_cache_bypass_and_local_discovery(monkeypatch, tmp_path):
    seen = _mock_open_sources_router(monkeypatch, tmp_path)
    server = create_mcp_server()
    cache = tmp_path / "cache"
    assert _call_tool(server, "inspect_catalog", {"kind": "open_sources"})["ok"]
    assert not seen and not cache.exists()
    args = {"kind": "live_lookup", "source": "uk_carbon_intensity"}
    first = _call_tool(server, "inspect_catalog", {**args, "use_cache": False})
    assert first["provenance"]["cached"] is False
    assert len(seen) == 1 and not cache.exists()
    second = _call_tool(server, "inspect_catalog", args)
    third = _call_tool(server, "inspect_catalog", args)
    assert len(seen) == 2 and cache.is_dir()
    assert second["provenance"]["cached"] is False
    assert third["provenance"]["cached"] is True
    bypass = _call_tool(server, "inspect_catalog", {**args, "use_cache": False})
    assert bypass["provenance"]["cached"] is False
    assert len(seen) == 3


def _mock_open_sources_router(monkeypatch, tmp_path) -> list[str]:
    """Install a deterministic offline urllib router for all 15 open sources."""
    monkeypatch.setenv("EXERGY_LIVE_CACHE_DIR", str(tmp_path / "cache"))
    seen_urls: list[str] = []

    def _fake_urlopen(req, timeout=15.0):
        url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        seen_urls.append(url)

        if "api.materialsproject.org/materials/summary/" in url:
            return _FakeHTTPResponse(
                {
                    "data": [
                        {
                            "material_id": "mp-8062",
                            "band_gap": 2.36,
                            "bulk_modulus": {"vrh": 211.0},
                            "shear_modulus": {"vrh": 188.0},
                        }
                    ]
                }
            )
        if "/v1/structures" in url:
            if "AlN" in url:
                mat_id, form, hill, elems, fe = (
                    "mp-661",
                    "AlN",
                    "Al2N2",
                    ["Al", "N"],
                    -1.63,
                )
            else:
                mat_id, form, hill, elems, fe = (
                    "mp-8062",
                    "CSi",
                    "C4Si4",
                    ["C", "Si"],
                    -0.36,
                )
            return _FakeHTTPResponse(
                {
                    "data": [
                        {
                            "id": mat_id,
                            "attributes": {
                                "chemical_formula_reduced": form,
                                "chemical_formula_hill": hill,
                                "elements": elems,
                                "nsites": 8,
                                "space_group_it_number": 216,
                                "lattice_vectors": [
                                    [4.36, 0.0, 0.0],
                                    [0.0, 4.36, 0.0],
                                    [0.0, 0.0, 4.36],
                                ],
                                "_mp_stability": {
                                    "r2scan": {
                                        "formation_energy_per_atom": fe,
                                        "energy_above_hull": 0.0,
                                    }
                                },
                            },
                        }
                    ]
                }
            )
        if "pubchem.ncbi.nlm.nih.gov" in url:
            return _FakeHTTPResponse(
                {
                    "PropertyTable": {
                        "Properties": [
                            {
                                "CID": 11125,
                                "MolecularFormula": "Li2CO3",
                                "MolecularWeight": "73.89",
                                "IUPACName": "dilithium;carbonate",
                                "CanonicalSMILES": "[Li+].[Li+].[O-]C(=O)[O-]",
                            }
                        ]
                    }
                }
            )
        if "power.larc.nasa.gov" in url:
            months = {
                m: val
                for m, val in zip(
                    (
                        "JAN",
                        "FEB",
                        "MAR",
                        "APR",
                        "MAY",
                        "JUN",
                        "JUL",
                        "AUG",
                        "SEP",
                        "OCT",
                        "NOV",
                        "DEC",
                    ),
                    (5, 7, 11, 16, 21, 26, 29, 28, 23, 17, 11, 6),
                )
            }
            return _FakeHTTPResponse(
                {
                    "properties": {
                        "parameter": {
                            "T2M": months,
                            "ALLSKY_SFC_SW_DWN": {m: 5.0 for m in months},
                            "WS50M": {m: 6.0 for m in months},
                            "RH2M": {m: 55.0 for m in months},
                        }
                    }
                }
            )
        if "geocoding-api.open-meteo.com" in url:
            return _FakeHTTPResponse(
                {
                    "results": [
                        {
                            "name": "Phoenix",
                            "admin1": "Arizona",
                            "country": "United States",
                            "latitude": 33.4484,
                            "longitude": -112.074,
                        }
                    ]
                }
            )
        if "api.open-meteo.com" in url:
            return _FakeHTTPResponse(
                {
                    "current": {
                        "temperature_2m": 32.5,
                        "relative_humidity_2m": 18,
                        "wind_speed_10m": 11.2,
                    },
                    "daily": {
                        "temperature_2m_max": [38.0],
                        "temperature_2m_min": [22.0],
                        "shortwave_radiation_sum": [25.2],
                    },
                }
            )
        if "re.jrc.ec.europa.eu" in url:
            return _FakeHTTPResponse(
                {"outputs": {"totals": {"fixed": {"E_y": 1650.0, "H(i)_y": 2100.0}}}}
            )
        if "waterservices.usgs.gov" in url:
            return _FakeHTTPResponse(
                {
                    "value": {
                        "timeSeries": [
                            {
                                "sourceInfo": {
                                    "siteName": "POTOMAC RIVER NEAR WASH, DC"
                                },
                                "variable": {"variableCode": [{"value": "00010"}]},
                                "values": [
                                    {
                                        "value": [
                                            {
                                                "value": "16.5",
                                                "dateTime": "2026-04-01T12:00:00Z",
                                            }
                                        ]
                                    }
                                ],
                            },
                            {
                                "sourceInfo": {
                                    "siteName": "POTOMAC RIVER NEAR WASH, DC"
                                },
                                "variable": {"variableCode": [{"value": "00060"}]},
                                "values": [
                                    {
                                        "value": [
                                            {
                                                "value": "5000",
                                                "dateTime": "2026-04-01T12:00:00Z",
                                            }
                                        ]
                                    }
                                ],
                            },
                        ]
                    }
                }
            )
        if "data.epa.gov/efservice/tri_facility" in url:
            return _FakeHTTPResponse(
                [
                    {
                        "tri_facility_id": "44105CLVLN3060E",
                        "facility_name": "CLEVELAND WORKS STEEL",
                        "city_name": "CLEVELAND",
                        "state_abbr": "OH",
                        "county_name": "CUYAHOGA",
                        "pref_latitude": 41.46,
                        "pref_longitude": -81.67,
                    }
                ]
            )
        if "data.epa.gov/efservice/tri_reporting_form" in url:
            return _FakeHTTPResponse(
                [
                    {
                        "tri_facility_id": "44105CLVLN3060E",
                        "chemical_name": "AMMONIA",
                        "tri_chem_id": "007664417",
                        "reporting_year": "2024",
                        "doc_ctrl_num": "13242200001",
                    }
                ]
            )
        if "data.epa.gov/efservice/pub_dim_facility" in url:
            return _FakeHTTPResponse(
                [
                    {
                        "facility_id": 1001234,
                        "facility_name": "GULF COAST REFINERY",
                        "city": "HOUSTON",
                        "state": "TX",
                        "naics_code": "324110",
                        "latitude": 29.75,
                        "longitude": -95.25,
                        "year": 2024,
                    }
                ]
            )
        if "api.energy-charts.info" in url:
            return _FakeHTTPResponse(
                {
                    "unix_seconds": [1743508800],
                    "production_types": [
                        {"name": "Solar", "data": [15000.0]},
                        {"name": "Wind onshore", "data": [12000.0]},
                        {"name": "Fossil gas", "data": [8000.0]},
                        {"name": "Load", "data": [35000.0]},
                    ],
                }
            )
        if "api.carbonintensity.org.uk" in url:
            return _FakeHTTPResponse(
                {
                    "data": [
                        {
                            "from": "2026-04-01T12:00Z",
                            "to": "2026-04-01T12:30Z",
                            "intensity": {
                                "forecast": 145,
                                "actual": 140,
                                "index": "moderate",
                            },
                        }
                    ]
                }
            )
        if "api.worldbank.org" in url:
            return _FakeHTTPResponse(
                [
                    {"page": 1},
                    [
                        {
                            "indicator": {"value": "Energy use (kg of oil eq/capita)"},
                            "date": "2023",
                            "value": 3450.2,
                        },
                        {
                            "indicator": {"value": "Energy use (kg of oil eq/capita)"},
                            "date": "2022",
                            "value": 3610.5,
                        },
                    ],
                ]
            )
        if "api.openalex.org" in url:
            return _FakeHTTPResponse(
                {
                    "results": [
                        {
                            "display_name": "Exergy Analysis of Industrial Symbiosis",
                            "publication_year": 2024,
                            "doi": "https://doi.org/10.1000/exergy.2024",
                            "cited_by_count": 42,
                            "primary_location": {"source": {"display_name": "Energy"}},
                            "authorships": [{"author": {"display_name": "J. Szargut"}}],
                        }
                    ]
                }
            )
        raise AssertionError(f"Unexpected URL in offline test: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    return seen_urls


def test_szargut_92_elements_and_formula_parser():
    assert len(SZARGUT_ELEMENTS) == 92
    assert parse_chemical_formula("Fe2O3") == {"Fe": 2.0, "O": 3.0}
    assert parse_chemical_formula("Ca(OH)2") == {"Ca": 1.0, "O": 2.0, "H": 2.0}
    assert parse_chemical_formula("CuSO4·5H2O") == {
        "Cu": 1.0,
        "S": 1.0,
        "O": 9.0,
        "H": 10.0,
    }
    nmc = parse_chemical_formula("LiNi0.8Mn0.1Co0.1O2")
    assert nmc["Ni"] == pytest.approx(0.8)
    assert nmc["O"] == pytest.approx(2.0)

    assert to_optimade_reduced_formula("Si2C2") == "CSi"
    assert to_optimade_reduced_formula("LiFePO4") == "FeLiO4P"

    fe2o3_f1 = analyze_chemical_formula("Fe2O3")
    assert fe2o3_f1["molar_mass_g_per_mol"] == pytest.approx(159.687, abs=0.05)
    assert fe2o3_f1["fidelity_tier"] == "F1"
    assert fe2o3_f1["standard_chemical_exergy_mj_per_kg"] > 0.0

    fe2o3_f2 = analyze_chemical_formula("Fe2O3", formation_enthalpy_kj_per_mol=-824.2)
    assert fe2o3_f2["fidelity_tier"] == "F2"
    assert (
        fe2o3_f2["standard_chemical_exergy_kj_per_mol"]
        < fe2o3_f1["standard_chemical_exergy_kj_per_mol"]
    )

    with pytest.raises(ValueError):
        parse_chemical_formula("Zz2O3")
    with pytest.raises(ValueError):
        parse_chemical_formula("")


def test_http_cache_provenance_and_error_handling(monkeypatch, tmp_path):
    monkeypatch.setenv("EXERGY_LIVE_CACHE_DIR", str(tmp_path / "httpcache"))
    calls = {"n": 0}

    def _ok(req, timeout=15.0):
        calls["n"] += 1
        return _FakeHTTPResponse({"value": 42})

    monkeypatch.setattr(urllib.request, "urlopen", _ok)
    p1, prov1 = fetch_json_cached(
        "https://example.org/data.json",
        provider="test_prov",
        headers={"X-API-KEY": "super-secret-token"},
    )
    assert p1 == {"value": 42}
    assert prov1["cached"] is False
    assert len(prov1["sha256"]) == 64
    assert calls["n"] == 1

    # Second call hits disk cache and never leaks API key into cache file
    p2, prov2 = fetch_json_cached(
        "https://example.org/data.json",
        provider="test_prov",
        headers={"X-API-KEY": "super-secret-token"},
    )
    assert p2 == {"value": 42}
    assert prov2["cached"] is True
    assert calls["n"] == 1
    cache_files = list((tmp_path / "httpcache" / "test_prov").glob("*.json"))
    assert len(cache_files) == 1
    assert "super-secret-token" not in cache_files[0].read_text(encoding="utf-8")

    # HTTP error raises OpenSourceError
    def _fail_http(req, timeout=15.0):
        raise urllib.error.HTTPError(
            req.full_url, 503, "Unavailable", {}, io.BytesIO(b"")
        )

    monkeypatch.setattr(urllib.request, "urlopen", _fail_http)
    with pytest.raises(OpenSourceError, match="HTTP 503"):
        fetch_json_cached(
            "https://example.org/fail", provider="test_prov", use_cache=False
        )


def test_all_15_open_source_adapters_offline(monkeypatch, tmp_path):
    _mock_open_sources_router(monkeypatch, tmp_path)
    assert len(OPEN_SOURCES_CATALOG) == 15
    assert len(list_open_sources()) == 15
    assert len(list_open_sources(domain="materials")) == 4

    # 1-4: OPTIMADE providers + optional MP_API_KEY enrichment
    monkeypatch.setenv("MP_API_KEY", "dummy-key-for-test")
    mp = lookup_open_source("materials_project", query="SiC")
    assert mp["ok"] is True
    assert mp["mp_summary_enriched"] is True
    best = mp["best_match"]
    assert best["density_kg_m3"] > 3000.0
    assert best["youngs_modulus_gpa"] == pytest.approx(434.86, abs=0.2)
    assert best["band_gap_ev"] == pytest.approx(2.36)
    assert mp["material_design_candidate"]["embodied_exergy_mj_kg"] > 0.0

    for prov in ("jarvis_dft", "materials_cloud", "nomad"):
        res = lookup_open_source(prov, query="SiC")
        assert res["ok"] is True
        assert res["source"] == prov
        assert res["count"] == 1

    # 5: PubChem
    pub = lookup_open_source("pubchem", query="lithium carbonate")
    assert pub["record"]["formula"] == "Li2CO3"
    assert pub["circularity_input"]["molar_mass_g_per_mol"] == pytest.approx(
        73.89, abs=0.1
    )

    # 6-9: Environment & Water
    nasa = lookup_open_source("nasa_power", latitude=33.45, longitude=-112.07)
    assert nasa["dead_state_t0_c"] == pytest.approx(16.67, abs=0.1)
    assert 0.9 < nasa["petela_solar_fx"] < 0.95
    assert nasa["wind_kinetic_exergy_flux_w_m2"] > 100.0

    meteo = lookup_open_source("open_meteo", query="Phoenix")
    assert meteo["dead_state_t0_c"] == pytest.approx(32.5)
    assert meteo["location"]["label"] == "Phoenix, Arizona, United States"

    pvgis = lookup_open_source("pvgis", latitude=33.45, longitude=-112.07)
    assert 0.1 < pvgis["pv_second_law_efficiency"] < 0.25

    usgs = lookup_open_source("usgs_water", query="01646500")
    assert usgs["water_temp_c"] == pytest.approx(16.5)
    assert usgs["streamflow_m3_per_s"] == pytest.approx(141.584, abs=0.1)
    assert usgs["max_thermal_plume_mw_th"] > 1500.0

    # 10-15: Industrial, Grids, Macro, Literature
    tri_state = lookup_open_source("epa_tri", query="OH", limit=5)
    assert tri_state["mode"] == "state_facilities"
    assert tri_state["records"][0]["state"] == "OH"

    tri_chem = lookup_open_source("epa_tri", query="AMMONIA", limit=5)
    assert tri_chem["mode"] == "chemical_reports"

    ghg = lookup_open_source("epa_ghgrp", query="TX", limit=5)
    assert ghg["records"][0]["state"] == "TX"

    ec = lookup_open_source("energy_charts", query="de")
    assert ec["renewable_share_pct"] == pytest.approx(
        27000.0 / 35000.0 * 100.0, abs=0.1
    )

    uk = lookup_open_source("uk_carbon_intensity")
    assert uk["grid_emission_tco2e_per_mwh"] == pytest.approx(0.14)

    wb = lookup_open_source("world_bank", query="DEU")
    assert wb["latest"]["value"] == pytest.approx(3450.2)

    oa = lookup_open_source("openalex", query="exergy industrial symbiosis")
    assert oa["count"] == 1
    assert oa["works"][0]["cited_by_count"] == 42

    with pytest.raises(ValueError, match="Unknown open source"):
        lookup_open_source("not_a_source")


def test_byproduct_valorization_catalog_and_physics():
    assert len(BYPRODUCT_CATALOG) == 18
    assert len(list_byproduct_catalog()) == 18
    assert len(list_byproduct_catalog(family="mineral_metallurgical")) == 5
    assert len(list_byproduct_catalog(family="cleantech_eol")) == 3

    slag = screen_byproduct_valorization(
        pathway_id="ggbfs_slag_cement",
        mass_tonnes=10_000.0,
        transport_distance_km=100.0,
        transport_mode="truck",
    )
    assert slag["ok"] is True
    assert slag["thermodynamically_favorable"] is True
    assert slag["net_exergy_saved_mwh_ex_per_t"] > 1.0
    assert slag["transport_exergy_breakeven_km"] > 3000.0
    assert slag["net_economic_value_usd_per_t"] > 0.0

    # Wet stream drying exergy penalty reduces net savings
    wet_no_dry = screen_byproduct_valorization(
        pathway_id="brewery_spent_grain_biogas", dry_before_use=False
    )
    wet_dried = screen_byproduct_valorization(
        pathway_id="brewery_spent_grain_biogas", dry_before_use=True
    )
    assert wet_dried["drying_exergy_mwh_ex_per_t"] > 0.0
    assert (
        wet_dried["net_exergy_saved_mwh_ex_per_t"]
        < wet_no_dry["net_exergy_saved_mwh_ex_per_t"]
    )

    # Custom arbitrary chemical formula without preset
    custom = screen_byproduct_valorization(
        formula="CaO",
        waste_name="Lime kiln dust",
        mass_tonnes=500.0,
        upgrading_exergy_mwh_per_t=0.1,
        displaced_virgin_exergy_mwh_per_t=0.9,
        transport_distance_km=20.0,
        transport_mode="rail",
    )
    assert custom["formula_thermodynamics"]["molar_mass_g_per_mol"] == pytest.approx(
        56.077, abs=0.05
    )
    assert custom["thermodynamically_favorable"] is True

    with pytest.raises(ValueError, match="Unknown pathway_id"):
        screen_byproduct_valorization(pathway_id="nonexistent")


def test_mcp_server_still_18_tools_and_wires_open_sources_and_byproducts(
    monkeypatch, tmp_path
):
    _mock_open_sources_router(monkeypatch, tmp_path)
    server = create_mcp_server()
    listed = _rpc(server, "tools/list")
    assert len(listed["tools"]) == 18

    # inspect_catalog new kinds
    sources = _call_tool(server, "inspect_catalog", {"kind": "open_sources"})
    assert sources["ok"] is True
    assert len(sources["sources"]) == 15

    byproducts = _call_tool(
        server,
        "inspect_catalog",
        {"kind": "byproducts", "category": "chemical_industrial"},
    )
    assert byproducts["ok"] is True
    assert len(byproducts["pathways"]) == 5

    live = _call_tool(
        server,
        "inspect_catalog",
        {"kind": "live_lookup", "source": "uk_carbon_intensity"},
    )
    assert live["ok"] is True
    assert live["kind"] == "live_lookup"
    assert live["grid_emission_tco2e_per_mwh"] == pytest.approx(0.14)

    # screen_material_circularity_tool: offline Szargut molar mass auto-resolution
    circ_cu = _call_tool(
        server,
        "screen_material_circularity_tool",
        {
            "material_code": "Cu",
            "mass_tonnes": 100.0,
            "virgin_grade_wt_pct": 0.6,
            "secondary_grade_wt_pct": 85.0,
        },
    )
    assert circ_cu["resolved_formula_thermodynamics"][
        "molar_mass_g_per_mol"
    ] == pytest.approx(63.546, abs=0.01)
    assert circ_cu["total_exergy_saved_mwh_ex"] > 0.0

    # screen_material_circularity_tool: PubChem fallback for common name
    circ_pub = _call_tool(
        server,
        "screen_material_circularity_tool",
        {
            "material_code": "lithium carbonate",
            "mass_tonnes": 50.0,
            "virgin_grade_wt_pct": 1.0,
            "secondary_grade_wt_pct": 60.0,
        },
    )
    assert circ_pub["resolved_formula_thermodynamics"]["formula"] == "Li2CO3"

    # screen_material_circularity_tool: byproduct valorization mode
    byp = _call_tool(
        server,
        "screen_material_circularity_tool",
        {
            "mode": "byproduct",
            "pathway_id": "chlor_alkali_h2_ammonia",
            "mass_tonnes": 500.0,
            "transport_distance_km": 25.0,
            "transport_mode": "pipeline",
        },
    )
    assert byp["ok"] is True
    assert byp["mode"] == "byproduct"
    assert byp["total_exergy_saved_mwh_ex"] > 20_000.0

    # optimize_material_design with live_materials from OPTIMADE
    opt = _call_tool(
        server,
        "optimize_material_design",
        {
            "mode": "selection",
            "objective": "stiff_beam",
            "live_materials": ["SiC", "AlN"],
        },
    )
    assert opt["ok"] is True
    assert opt["feasible_count"] == 2
    assert len(opt["live_material_provenance"]) == 2
    assert xi.__version__ == "0.12.1"
