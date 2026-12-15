"""Live keyless environmental, dead-state T0, solar/wind, and cooling-water adapters.

Filters raw NASA POWER, Open-Meteo, EU JRC PVGIS, and USGS Water Services JSON
into compact Second-Law Exergy Lab site boundaries (local T0, Petela solar
exergy, 50m wind kinetic exergy, PV exergy efficiency, and watershed cooling
plume MW limits).
"""

from __future__ import annotations

import math
import urllib.parse
from typing import Any

from .open_sources_http import DEFAULT_TIMEOUT_S, OpenSourceError, fetch_json_cached

_KELVIN_OFFSET = 273.15
_T_SUN_K = 5778.0
_CFS_TO_M3_S = 0.028316846592
_WATER_RHO_CP_MJ_M3_K = 4.184  # 1000 kg/m3 * 4.184 kJ/(kg*K) / 1000 = 4.184 MJ/(m3*K)


def petela_factor(ambient_temp_c: float) -> float:
    """Petela (2003) undiluted blackbody solar radiation exergy factor."""
    t0 = float(ambient_temp_c) + _KELVIN_OFFSET
    r = t0 / _T_SUN_K
    return max(0.0, 1.0 - (4.0 / 3.0) * r + (1.0 / 3.0) * (r**4))


def _valid_monthly(series: Any) -> list[float]:
    if not isinstance(series, dict):
        return []
    months = (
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
    )
    vals = []
    for m in months:
        v = series.get(m)
        if v is not None:
            fv = float(v)
            if math.isfinite(fv) and fv > -900.0:
                vals.append(fv)
    return vals


def fetch_nasa_power_site(
    latitude: float,
    longitude: float,
    *,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch 30-yr NASA POWER climatology and compute local T0, solar & wind exergy."""
    lat, lon = float(latitude), float(longitude)
    qs = urllib.parse.urlencode(
        {
            "parameters": "T2M,ALLSKY_SFC_SW_DWN,WS50M,RH2M",
            "community": "RE",
            "longitude": f"{lon:.4f}",
            "latitude": f"{lat:.4f}",
            "format": "JSON",
        }
    )
    url = f"https://power.larc.nasa.gov/api/temporal/climatology/point?{qs}"
    payload, provenance = fetch_json_cached(
        url, provider="nasa_power", timeout=timeout, use_cache=use_cache
    )
    params = (payload.get("properties") or {}).get("parameter") or {}
    t_vals = _valid_monthly(params.get("T2M"))
    s_vals = _valid_monthly(params.get("ALLSKY_SFC_SW_DWN"))
    w_vals = _valid_monthly(params.get("WS50M"))
    rh_vals = _valid_monthly(params.get("RH2M"))
    if not t_vals:
        raise OpenSourceError("NASA POWER returned no valid T2M climatology values.")

    t0_mean = sum(t_vals) / len(t_vals)
    t0_min, t0_max = min(t_vals), max(t_vals)
    f_pet = petela_factor(t0_mean)
    ghi_mean = sum(s_vals) / len(s_vals) if s_vals else None
    solar_ex = ghi_mean * f_pet if ghi_mean is not None else None
    ws_mean = sum(w_vals) / len(w_vals) if w_vals else None
    # Air density adjusted by ideal gas at sea-level pressure, wind power density 0.5 * rho * v^3
    rho_air = 101325.0 / (287.05 * (t0_mean + _KELVIN_OFFSET))
    wind_ex_w_m2 = 0.5 * rho_air * (ws_mean**3) if ws_mean is not None else None
    rh_mean = sum(rh_vals) / len(rh_vals) if rh_vals else None

    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "nasa_power",
        "location": {"latitude": lat, "longitude": lon},
        "dead_state_t0_c": round(t0_mean, 2),
        "dead_state_t0_min_c": round(t0_min, 2),
        "dead_state_t0_max_c": round(t0_max, 2),
        "relative_humidity_mean_pct": round(rh_mean, 1)
        if rh_mean is not None
        else None,
        "petela_solar_fx": round(f_pet, 5),
        "solar_ghi_kwh_m2_day": round(ghi_mean, 3) if ghi_mean is not None else None,
        "solar_exergy_kwh_ex_m2_day": round(solar_ex, 3)
        if solar_ex is not None
        else None,
        "wind_speed_50m_m_s": round(ws_mean, 2) if ws_mean is not None else None,
        "wind_kinetic_exergy_flux_w_m2": round(wind_ex_w_m2, 2)
        if wind_ex_w_m2 is not None
        else None,
        "site_boundary": {
            "ambient_temp_c": round(t0_mean, 2),
            "ambient_temp_min_c": round(t0_min, 2),
            "ambient_temp_max_c": round(t0_max, 2),
        },
        "fidelity_tier": "F2",
        "license": "US-Gov-Public-Domain",
        "provenance": provenance,
    }


def _geocode_open_meteo(
    place: str, *, timeout: float, use_cache: bool
) -> tuple[float, float, str]:
    qs = urllib.parse.urlencode(
        {"name": place, "count": 1, "language": "en", "format": "json"}
    )
    url = f"https://geocoding-api.open-meteo.com/v1/search?{qs}"
    payload, _ = fetch_json_cached(
        url, provider="open_meteo_geocode", timeout=timeout, use_cache=use_cache
    )
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or not results:
        raise OpenSourceError(f"Open-Meteo geocoding found no match for {place!r}.")
    top = results[0]
    label = ", ".join(
        p for p in (top.get("name"), top.get("admin1"), top.get("country")) if p
    )
    return float(top["latitude"]), float(top["longitude"]), label


def fetch_open_meteo_site(
    *,
    query: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch live local dead-state T0 and solar irradiance from Open-Meteo (by city or lat/lon)."""
    label = query or ""
    if latitude is None or longitude is None:
        if not query:
            raise ValueError(
                "Provide either query (city name) or latitude and longitude."
            )
        latitude, longitude, label = _geocode_open_meteo(
            query, timeout=timeout, use_cache=use_cache
        )
    lat, lon = float(latitude), float(longitude)
    qs = urllib.parse.urlencode(
        {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,shortwave_radiation_sum",
            "forecast_days": 1,
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{qs}"
    payload, provenance = fetch_json_cached(
        url,
        provider="open_meteo",
        timeout=timeout,
        use_cache=use_cache,
        ttl_seconds=1800.0,
    )
    cur = payload.get("current") or {}
    daily = payload.get("daily") or {}
    t_now = float(cur["temperature_2m"])
    t_max = float((daily.get("temperature_2m_max") or [t_now])[0])
    t_min = float((daily.get("temperature_2m_min") or [t_now])[0])
    sw_mj = (daily.get("shortwave_radiation_sum") or [None])[0]
    sw_kwh = float(sw_mj) / 3.6 if sw_mj is not None else None
    f_pet = petela_factor(t_now)

    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "open_meteo",
        "location": {
            "label": label or f"{lat:.3f},{lon:.3f}",
            "latitude": lat,
            "longitude": lon,
        },
        "dead_state_t0_c": round(t_now, 2),
        "dead_state_t0_daily_min_c": round(t_min, 2),
        "dead_state_t0_daily_max_c": round(t_max, 2),
        "relative_humidity_pct": cur.get("relative_humidity_2m"),
        "wind_speed_10m_km_h": cur.get("wind_speed_10m"),
        "petela_solar_fx": round(f_pet, 5),
        "daily_solar_ghi_kwh_m2": round(sw_kwh, 3) if sw_kwh is not None else None,
        "daily_solar_exergy_kwh_ex_m2": (
            round(sw_kwh * f_pet, 3) if sw_kwh is not None else None
        ),
        "site_boundary": {
            "ambient_temp_c": round(t_now, 2),
            "ambient_temp_min_c": round(t_min, 2),
            "ambient_temp_max_c": round(t_max, 2),
        },
        "fidelity_tier": "F3",
        "license": "CC-BY-4.0",
        "provenance": provenance,
    }


def fetch_pvgis_solar(
    latitude: float,
    longitude: float,
    *,
    peak_power_kw: float = 1.0,
    system_loss_pct: float = 14.0,
    module_area_m2_per_kwp: float = 5.0,
    ambient_temp_c: float = 20.0,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch EU Commission JRC PVGIS yield and compute Second-Law PV exergy efficiency."""
    lat, lon = float(latitude), float(longitude)
    qs = urllib.parse.urlencode(
        {
            "lat": f"{lat:.4f}",
            "lon": f"{lon:.4f}",
            "peakpower": float(peak_power_kw),
            "loss": float(system_loss_pct),
            "outputformat": "json",
        }
    )
    url = f"https://re.jrc.ec.europa.eu/api/v5_2/PVcalc?{qs}"
    payload, provenance = fetch_json_cached(
        url, provider="pvgis", timeout=timeout, use_cache=use_cache
    )
    totals = ((payload.get("outputs") or {}).get("totals") or {}).get("fixed") or {}
    e_y = totals.get("E_y")
    h_y = totals.get("H(i)_y")
    if e_y is None or h_y is None:
        raise OpenSourceError("PVGIS returned incomplete annual totals.")

    annual_elec_kwh = float(e_y)
    annual_ghi_kwh_m2 = float(h_y)
    f_pet = petela_factor(ambient_temp_c)
    area_m2 = float(peak_power_kw) * float(module_area_m2_per_kwp)
    incident_solar_exergy_kwh = annual_ghi_kwh_m2 * area_m2 * f_pet
    eta_ii = (
        annual_elec_kwh / incident_solar_exergy_kwh
        if incident_solar_exergy_kwh > 0
        else 0.0
    )

    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "pvgis",
        "location": {"latitude": lat, "longitude": lon},
        "peak_power_kw": float(peak_power_kw),
        "assumed_module_area_m2": round(area_m2, 2),
        "annual_electricity_kwh_ex": round(annual_elec_kwh, 2),
        "annual_inplane_irradiance_kwh_m2": round(annual_ghi_kwh_m2, 2),
        "petela_solar_fx": round(f_pet, 5),
        "annual_incident_solar_exergy_kwh_ex": round(incident_solar_exergy_kwh, 2),
        "pv_second_law_efficiency": round(eta_ii, 4),
        "capacity_factor": round(annual_elec_kwh / (float(peak_power_kw) * 8760.0), 4),
        "fidelity_tier": "F2",
        "license": "EU-JRC-Open",
        "provenance": provenance,
    }


def fetch_usgs_water_sink(
    site_id: str,
    *,
    max_delta_t_c: float = 3.0,
    max_receiving_temp_c: float = 25.0,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch live USGS river temperature & streamflow and compute cooling-plume MW limit."""
    sid = str(site_id).strip()
    if not sid:
        raise ValueError("site_id (USGS gauge ID, e.g. '01646500') must not be empty.")
    qs = urllib.parse.urlencode(
        {"format": "json", "sites": sid, "parameterCd": "00010,00060"}
    )
    url = f"https://waterservices.usgs.gov/nwis/iv/?{qs}"
    payload, provenance = fetch_json_cached(
        url,
        provider="usgs_water",
        timeout=timeout,
        use_cache=use_cache,
        ttl_seconds=1800.0,
    )
    series_list = (payload.get("value") or {}).get("timeSeries") or []
    if not series_list:
        raise OpenSourceError(
            f"USGS Water Services returned no time series for site {sid!r}."
        )

    site_name = ""
    water_temp_c: float | None = None
    flow_m3_s: float | None = None
    observed_at: str | None = None
    for ts in series_list:
        src = ts.get("sourceInfo") or {}
        if not site_name and src.get("siteName"):
            site_name = str(src["siteName"])
        vcode = (((ts.get("variable") or {}).get("variableCode") or [{}])[0]).get(
            "value"
        )
        vals = ((ts.get("values") or [{}])[0]).get("value") or []
        if not vals:
            continue
        latest = vals[-1]
        raw_v = latest.get("value")
        if raw_v is None:
            continue
        fv = float(raw_v)
        if fv <= -999.0:
            continue
        observed_at = latest.get("dateTime") or observed_at
        if vcode == "00010":
            water_temp_c = fv
        elif vcode == "00060":
            flow_m3_s = fv * _CFS_TO_M3_S

    allowable_dt = float(max_delta_t_c)
    if water_temp_c is not None:
        allowable_dt = max(
            0.0, min(allowable_dt, float(max_receiving_temp_c) - water_temp_c)
        )
    max_thermal_reject_mw = (
        round(flow_m3_s * _WATER_RHO_CP_MJ_M3_K * allowable_dt, 3)
        if flow_m3_s is not None
        else None
    )

    return {
        "schema_version": "1.0",
        "ok": True,
        "source": "usgs_water",
        "site_id": sid,
        "site_name": site_name,
        "observed_at": observed_at,
        "water_temp_c": round(water_temp_c, 2) if water_temp_c is not None else None,
        "streamflow_m3_per_s": round(flow_m3_s, 3) if flow_m3_s is not None else None,
        "allowable_delta_t_c": round(allowable_dt, 2),
        "max_thermal_plume_mw_th": max_thermal_reject_mw,
        "biosphere_input": {
            "receiving_water_temp_c": round(water_temp_c, 2)
            if water_temp_c is not None
            else 15.0,
            "receiving_water_limit_c": float(max_receiving_temp_c),
            "water_flow_m3_per_s": round(flow_m3_s, 3)
            if flow_m3_s is not None
            else None,
        },
        "fidelity_tier": "F3",
        "license": "US-Gov-Public-Domain",
        "provenance": provenance,
    }
