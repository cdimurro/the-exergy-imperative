"""Deterministic Second-Law physics models for thermal, power, electrochemical & electronics systems.

Every model returns a unified physical-metric dictionary with exact exergy input,
useful exergy output, Gouy-Stodola exergy destruction, Second-Law efficiency,
unavoidable vs. avoidable destruction decomposition, and transparent F1/F2
screening assumptions.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping

_K0 = 273.15
_FARADAY = 96485.33212  # C/mol
_R_GAS = 8.314462618  # J/(mol*K)


def _fx_th(temp_c: float, t0_k: float) -> float:
    t_k = temp_c + _K0
    if t_k <= 0.0:
        raise ValueError("Temperature must be above absolute zero")
    return max(0.0, 1.0 - t0_k / t_k)


def _pack(
    *,
    model: str,
    domain: str,
    ex_in_kw: float,
    ex_out_kw: float,
    best_available_eta2: float,
    capex_proxy_usd: float,
    emissions_proxy_kgco2_hr: float,
    metrics: Mapping[str, float | str],
    components: list[dict[str, Any]],
) -> dict[str, Any]:
    ex_in = max(ex_in_kw, 1e-12)
    ex_out = max(0.0, min(ex_out_kw, ex_in))
    ex_dest = max(0.0, ex_in - ex_out)
    eta2 = ex_out / ex_in
    eta2_best = min(max(best_available_eta2, eta2), 0.999)
    unavoidable = ex_out * (1.0 / eta2_best - 1.0) if ex_out > 0.0 else ex_dest
    unavoidable = min(unavoidable, ex_dest)
    avoidable = max(0.0, ex_dest - unavoidable)
    return {
        "model": model,
        "domain": domain,
        "exergy_in_kw": round(ex_in, 4),
        "exergy_out_kw": round(ex_out, 4),
        "exergy_destruction_kw": round(ex_dest, 4),
        "exergetic_efficiency": round(eta2, 5),
        "unavoidable_destruction_kw": round(unavoidable, 4),
        "avoidable_destruction_kw": round(avoidable, 4),
        "improvement_potential_kw": round((1.0 - eta2) * ex_dest, 4),
        "capex_proxy_usd": round(capex_proxy_usd, 2),
        "emissions_proxy_kgco2_hr": round(emissions_proxy_kgco2_hr, 4),
        "metrics": {
            k: (round(v, 5) if isinstance(v, float) else v) for k, v in metrics.items()
        },
        "component_breakdown": components,
    }


def _steam_cycle(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    q_fuel = float(p.get("fuel_input_kw", 10000.0))
    t_steam_c = float(p.get("steam_temp_c", 480.0))
    t_cond_c = float(p.get("condenser_temp_c", 45.0))
    eta_boiler = float(p.get("boiler_efficiency", 0.88))
    eta_turb = float(p.get("turbine_isentropic_eff", 0.84))
    chp_frac = float(p.get("chp_heat_recovery_fraction", 0.0))
    t_chp_c = float(p.get("chp_heat_temp_c", 110.0))
    t_hot_k = t_steam_c + _K0
    t_cold_k = t_cond_c + _K0
    if t_hot_k <= t_cold_k:
        raise ValueError("steam_temp_c must exceed condenser_temp_c")
    q_steam = q_fuel * eta_boiler
    carnot = 1.0 - t_cold_k / t_hot_k
    w_net = q_steam * carnot * eta_turb * 0.82
    q_reject = max(0.0, q_steam - w_net)
    q_chp = q_reject * min(max(chp_frac, 0.0), 0.9)
    ex_chp = q_chp * _fx_th(t_chp_c, t0_k)
    ex_fuel = q_fuel * 1.04
    ex_steam = q_steam * _fx_th(t_steam_c, t0_k)
    return _pack(
        model="steam_cycle",
        domain="industrial_thermal_power",
        ex_in_kw=ex_fuel,
        ex_out_kw=w_net + ex_chp,
        best_available_eta2=0.58,
        capex_proxy_usd=w_net * 1400.0 + q_chp * 180.0,
        emissions_proxy_kgco2_hr=q_fuel * 0.202,
        metrics={
            "net_power_kw": w_net,
            "chp_heat_kw": q_chp,
            "first_law_eff": (w_net + q_chp) / q_fuel,
        },
        components=[
            {
                "id": "boiler_combustion_hx",
                "exergy_destruction_kw": round(max(0.0, ex_fuel - ex_steam), 3),
            },
            {
                "id": "turbine_condenser",
                "exergy_destruction_kw": round(max(0.0, ex_steam - w_net - ex_chp), 3),
            },
        ],
    )


def _brayton_cycle(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    m_dot = float(p.get("air_mass_flow_kg_s", 20.0))
    rp = float(p.get("pressure_ratio", 14.0))
    t3_c = float(p.get("turbine_inlet_temp_c", 1150.0))
    eta_c = float(p.get("compressor_isentropic_eff", 0.86))
    eta_t = float(p.get("turbine_isentropic_eff", 0.88))
    regen = float(p.get("regenerator_effectiveness", 0.0))
    k = 1.4
    cp = 1.005  # kJ/(kg*K)
    t1 = t0_k
    t3 = t3_c + _K0
    t2s = t1 * (rp ** ((k - 1.0) / k))
    t2 = t1 + (t2s - t1) / eta_c
    t4s = t3 / (rp ** ((k - 1.0) / k))
    t4 = t3 - eta_t * (t3 - t4s)
    t_in_comb = t2 + max(0.0, regen) * max(0.0, t4 - t2)
    w_c = m_dot * cp * (t2 - t1)
    w_t = m_dot * cp * (t3 - t4)
    w_net = max(0.0, w_t - w_c)
    q_in = max(1e-6, m_dot * cp * (t3 - t_in_comb))
    ex_in = q_in * 1.04
    return _pack(
        model="brayton_cycle",
        domain="industrial_thermal_power",
        ex_in_kw=ex_in,
        ex_out_kw=w_net,
        best_available_eta2=0.55,
        capex_proxy_usd=w_net * 950.0 * (1.0 + 0.18 * regen),
        emissions_proxy_kgco2_hr=q_in * 0.202,
        metrics={
            "net_power_kw": w_net,
            "thermal_efficiency": w_net / q_in,
            "exhaust_temp_c": t4 - _K0,
        },
        components=[
            {
                "id": "compressor",
                "exergy_destruction_kw": round(
                    m_dot * t0_k * cp * math.log(t2 / t2s), 3
                ),
            },
            {
                "id": "turbine",
                "exergy_destruction_kw": round(
                    m_dot * t0_k * cp * math.log(t4 / t4s), 3
                ),
            },
        ],
    )


def _orc_cycle(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    q_src = float(p.get("heat_source_kw", 2000.0))
    t_src_c = float(p.get("source_temp_c", 160.0))
    t_cond_c = float(p.get("condenser_temp_c", 35.0))
    dt_pinch = float(p.get("evaporator_pinch_c", 12.0))
    eta_exp = float(p.get("expander_isentropic_eff", 0.78))
    t_evap_k = (t_src_c - dt_pinch) + _K0
    t_cond_k = t_cond_c + _K0
    if t_evap_k <= t_cond_k:
        raise ValueError(
            "source_temp_c - evaporator_pinch_c must exceed condenser_temp_c"
        )
    ex_src = q_src * _fx_th(t_src_c, t0_k)
    w_net = q_src * (1.0 - t_cond_k / t_evap_k) * eta_exp * 0.72
    return _pack(
        model="orc_cycle",
        domain="industrial_thermal_power",
        ex_in_kw=ex_src,
        ex_out_kw=w_net,
        best_available_eta2=0.65,
        capex_proxy_usd=w_net * 2600.0 * (10.0 / max(dt_pinch, 2.0)) ** 0.25,
        emissions_proxy_kgco2_hr=0.0,
        metrics={
            "net_power_kw": w_net,
            "first_law_eff": w_net / q_src,
            "evaporator_temp_c": t_evap_k - _K0,
        },
        components=[
            {
                "id": "evaporator_pinch",
                "exergy_destruction_kw": round(
                    max(0.0, ex_src - q_src * (1.0 - t0_k / t_evap_k)), 3
                ),
            },
            {
                "id": "expander_condenser",
                "exergy_destruction_kw": round(
                    max(0.0, q_src * (1.0 - t0_k / t_evap_k) - w_net), 3
                ),
            },
        ],
    )


def _heat_pump(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    q_del = float(p.get("heat_demand_kw", 1000.0))
    t_src_c = float(p.get("source_temp_c", 25.0))
    t_sink_c = float(p.get("sink_temp_c", 85.0))
    dt_pinch = float(p.get("hx_pinch_c", 6.0))
    eta_carnot = float(p.get("carnot_efficiency_fraction", 0.52))
    grid_ef = float(p.get("grid_emission_kgco2_kwh", 0.30))
    t_evap = (t_src_c - dt_pinch) + _K0
    t_cond = (t_sink_c + dt_pinch) + _K0
    if t_cond <= t_evap:
        raise ValueError(
            "sink_temp_c + hx_pinch_c must exceed source_temp_c - hx_pinch_c"
        )
    cop_carnot = t_cond / (t_cond - t_evap)
    cop = max(1.05, eta_carnot * cop_carnot)
    w_el = q_del / cop
    ex_out = q_del * _fx_th(t_sink_c, t0_k)
    ex_src = max(0.0, (q_del - w_el) * _fx_th(t_src_c, t0_k))
    return _pack(
        model="heat_pump",
        domain="industrial_thermal_power",
        ex_in_kw=w_el + ex_src,
        ex_out_kw=ex_out,
        best_available_eta2=0.68,
        capex_proxy_usd=q_del * 550.0 * (6.0 / max(dt_pinch, 1.5)) ** 0.2,
        emissions_proxy_kgco2_hr=w_el * grid_ef,
        metrics={
            "cop": cop,
            "cop_carnot": cop_carnot,
            "electric_input_kw": w_el,
            "lift_c": t_sink_c - t_src_c,
        },
        components=[
            {
                "id": "compressor_and_hx",
                "exergy_destruction_kw": round(max(0.0, w_el + ex_src - ex_out), 3),
            }
        ],
    )


def _multistage_compressor(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    m_dot = float(p.get("mass_flow_kg_s", 1.5))
    pr = float(p.get("pressure_ratio", 8.0))
    stages = max(1, int(round(float(p.get("stages", 2)))))
    eta_is = float(p.get("isentropic_eff", 0.80))
    t_in_c = float(p.get("inlet_temp_c", 25.0))
    intercool_dt = float(p.get("intercooler_approach_c", 10.0))
    k = float(p.get("gamma", 1.4))
    r_spec = float(p.get("r_specific_kj_kgk", 0.287))
    r_stage = pr ** (1.0 / stages)
    t_in_k = t_in_c + _K0
    t_ic_k = t0_k + intercool_dt
    w_total = 0.0
    max_t_out_c = t_in_c
    for s in range(stages):
        ts = t_in_k if s == 0 else t_ic_k
        t_out_s = ts * (r_stage ** ((k - 1.0) / k))
        t_out = ts + (t_out_s - ts) / eta_is
        max_t_out_c = max(max_t_out_c, t_out - _K0)
        w_total += (
            m_dot
            * (k / (k - 1.0))
            * r_spec
            * ts
            * (r_stage ** ((k - 1.0) / k) - 1.0)
            / eta_is
        )
    ex_min = m_dot * r_spec * t0_k * math.log(pr)
    return _pack(
        model="multistage_compressor",
        domain="industrial_thermal_power",
        ex_in_kw=w_total,
        ex_out_kw=ex_min,
        best_available_eta2=0.82,
        capex_proxy_usd=w_total * (650.0 + 110.0 * stages),
        emissions_proxy_kgco2_hr=w_total
        * float(p.get("grid_emission_kgco2_kwh", 0.30)),
        metrics={
            "stages": stages,
            "shaft_work_kw": w_total,
            "max_discharge_temp_c": max_t_out_c,
        },
        components=[
            {
                "id": "compression_and_intercooling",
                "exergy_destruction_kw": round(max(0.0, w_total - ex_min), 3),
            }
        ],
    )


def _furnace_recuperator(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    q_proc = float(p.get("process_heat_kw", 5000.0))
    t_proc_c = float(p.get("process_temp_c", 900.0))
    t_flue_c = float(p.get("flue_exit_temp_c", 980.0))
    eps_rec = float(p.get("recuperator_effectiveness", 0.45))
    excess_air = float(p.get("excess_air_fraction", 0.15))
    wall_loss = float(p.get("wall_loss_fraction", 0.08))
    stack_frac = min(
        0.75, 0.38 * (1.0 + 0.55 * excess_air) * ((t_flue_c - 20.0) / 1000.0)
    )
    eff_stack = stack_frac * (1.0 - min(max(eps_rec, 0.0), 0.85))
    eta_th = max(0.15, 1.0 - eff_stack - wall_loss)
    q_fuel = q_proc / eta_th
    ex_fuel = q_fuel * 1.04
    ex_proc = q_proc * _fx_th(t_proc_c, t0_k)
    return _pack(
        model="furnace_recuperator",
        domain="industrial_thermal_power",
        ex_in_kw=ex_fuel,
        ex_out_kw=ex_proc,
        best_available_eta2=0.62,
        capex_proxy_usd=q_proc * (220.0 + 160.0 * eps_rec),
        emissions_proxy_kgco2_hr=q_fuel * 0.202,
        metrics={
            "fuel_input_kw": q_fuel,
            "thermal_efficiency": eta_th,
            "stack_loss_fraction": eff_stack,
        },
        components=[
            {
                "id": "combustion_heat_transfer_stack",
                "exergy_destruction_kw": round(max(0.0, ex_fuel - ex_proc), 3),
            }
        ],
    )


def _heat_exchanger(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    c_min = float(p.get("c_min_kw_per_k", 10.0))
    cr = min(max(float(p.get("c_ratio", 0.8)), 0.05), 1.0)
    ntu = float(p.get("ntu", 3.0))
    t_h_in = float(p.get("t_hot_in_c", 220.0)) + _K0
    t_c_in = float(p.get("t_cold_in_c", 60.0)) + _K0
    dp_pump_base = float(p.get("base_pumping_kw_at_ntu1", 0.8))
    if t_h_in <= t_c_in:
        raise ValueError("t_hot_in_c must exceed t_cold_in_c")
    eps = (
        ntu / (1.0 + ntu)
        if abs(cr - 1.0) < 1e-6
        else (1.0 - math.exp(-ntu * (1.0 - cr)))
        / (1.0 - cr * math.exp(-ntu * (1.0 - cr)))
    )
    q_tr = eps * c_min * (t_h_in - t_c_in)
    c_max = c_min / cr
    t_h_out = t_h_in - q_tr / c_min
    t_c_out = t_c_in + q_tr / c_max
    s_th = c_min * math.log(t_h_out / t_h_in) + c_max * math.log(t_c_out / t_c_in)
    x_dest_th = max(0.0, t0_k * s_th)
    w_pump = dp_pump_base * (ntu**1.35)
    ex_hot_drop = max(0.0, q_tr - t0_k * c_min * math.log(t_h_in / t_h_out))
    ex_cold_gain = max(0.0, q_tr - t0_k * c_max * math.log(t_c_out / t_c_in))
    return _pack(
        model="heat_exchanger",
        domain="industrial_thermal_power",
        ex_in_kw=ex_hot_drop + w_pump,
        ex_out_kw=ex_cold_gain,
        best_available_eta2=0.90,
        capex_proxy_usd=ntu * c_min * 1800.0,
        emissions_proxy_kgco2_hr=w_pump * 0.30,
        metrics={
            "effectiveness": eps,
            "heat_transferred_kw": q_tr,
            "pumping_work_kw": w_pump,
            "thermal_exergy_destruction_kw": x_dest_th,
        },
        components=[
            {
                "id": "finite_delta_t_heat_transfer",
                "exergy_destruction_kw": round(x_dest_th, 3),
            },
            {
                "id": "hydraulic_pressure_drop",
                "exergy_destruction_kw": round(w_pump, 3),
            },
        ],
    )


def _electrolyzer(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    stack_kw = float(p.get("electric_input_kw", 1000.0))
    tech = str(p.get("technology", "pem")).lower()
    temp_c = float(p.get("operating_temp_c", 70.0 if tech == "pem" else 800.0))
    j_a_cm2 = float(p.get("current_density_a_cm2", 1.8 if tech == "pem" else 0.8))
    asr = float(
        p.get("area_specific_resistance_ohm_cm2", 0.14 if tech == "pem" else 0.25)
    )
    faraday_eff = float(p.get("faraday_efficiency", 0.98))
    t_k = temp_c + _K0
    e_rev = (
        max(0.85, 1.229 - 0.000846 * (t_k - 298.15))
        if temp_c < 200.0
        else max(0.85, 1.05 - 0.00025 * (t_k - 800.0))
    )
    eta_act = (
        0.055 * math.log(max(j_a_cm2, 0.05) / 0.01)
        if temp_c < 200.0
        else 0.03 * math.log(max(j_a_cm2, 0.05) / 0.02)
    )
    eta_ohm = j_a_cm2 * asr
    eta_conc = 0.02 * (j_a_cm2 / 2.5) ** 2
    v_cell = e_rev + eta_act + eta_ohm + eta_conc
    # H2 chemical exergy = 118.1 MJ/kg = 32.806 kWh_ex/kg; 2F / 0.002016 kg = 26.59 kAh/kg
    kwh_per_kg = v_cell * 26.59 / faraday_eff
    h2_kg_hr = stack_kw / kwh_per_kg
    ex_h2_kw = h2_kg_hr * 32.806
    ex_heat_in = stack_kw * 0.14 * _fx_th(temp_c, t0_k) if temp_c >= 500.0 else 0.0
    return _pack(
        model="electrolyzer",
        domain="electrochemical_electronics",
        ex_in_kw=stack_kw + ex_heat_in,
        ex_out_kw=ex_h2_kw,
        best_available_eta2=0.82 if temp_c >= 500.0 else 0.74,
        capex_proxy_usd=stack_kw * (950.0 / max(j_a_cm2, 0.2) ** 0.45),
        emissions_proxy_kgco2_hr=stack_kw
        * float(p.get("grid_emission_kgco2_kwh", 0.05)),
        metrics={
            "cell_voltage_v": v_cell,
            "reversible_voltage_v": e_rev,
            "kwh_per_kg_h2": kwh_per_kg,
            "h2_kg_per_hr": h2_kg_hr,
        },
        components=[
            {
                "id": "activation_overpotential",
                "exergy_destruction_kw": round(stack_kw * eta_act / v_cell, 3),
            },
            {
                "id": "ohmic_and_concentration",
                "exergy_destruction_kw": round(
                    stack_kw * (eta_ohm + eta_conc) / v_cell, 3
                ),
            },
        ],
    )


def _fuel_cell(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    h2_kg_hr = float(p.get("h2_input_kg_hr", 25.0))
    temp_c = float(p.get("operating_temp_c", 80.0))
    j_a_cm2 = float(p.get("current_density_a_cm2", 0.8))
    asr = float(p.get("area_specific_resistance_ohm_cm2", 0.16))
    u_fuel = float(p.get("fuel_utilization", 0.85))
    chp_rec = float(p.get("chp_heat_recovery_fraction", 0.0))
    t_k = temp_c + _K0
    e_rev = (
        max(0.88, 1.229 - 0.000846 * (t_k - 298.15))
        if temp_c < 200.0
        else max(0.88, 1.04 - 0.00025 * (t_k - 800.0))
    )
    v_loss = 0.065 * math.log(max(j_a_cm2, 0.05) / 0.01) + j_a_cm2 * asr
    v_cell = max(0.35, e_rev - v_loss)
    ex_in = h2_kg_hr * 32.806
    w_el = h2_kg_hr * u_fuel * 26.59 * v_cell
    q_heat = max(0.0, h2_kg_hr * 33.33 - w_el) * min(max(chp_rec, 0.0), 0.85)
    ex_out = w_el + q_heat * _fx_th(temp_c - 10.0, t0_k)
    return _pack(
        model="fuel_cell",
        domain="electrochemical_electronics",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.72,
        capex_proxy_usd=w_el * (1600.0 / max(j_a_cm2, 0.15) ** 0.4),
        emissions_proxy_kgco2_hr=0.0,
        metrics={
            "cell_voltage_v": v_cell,
            "electric_power_kw": w_el,
            "electric_efficiency": w_el / ex_in,
        },
        components=[
            {
                "id": "overpotential_and_fuel_utilization",
                "exergy_destruction_kw": round(max(0.0, ex_in - ex_out), 3),
            }
        ],
    )


def _battery_pack(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    cap_kwh = float(p.get("pack_energy_kwh", 100.0))
    c_rate = float(p.get("c_rate", 1.0))
    r_int_mohm = float(p.get("internal_resistance_mohm_per_kwh", 1.8))
    v_nom = float(p.get("nominal_voltage_v", 400.0))
    cop_cool = float(p.get("thermal_mgmt_cop", 3.5))
    p_kw = cap_kwh * c_rate
    i_amp = (p_kw * 1000.0) / v_nom
    r_pack_ohm = (r_int_mohm * 1e-3) / max(cap_kwh / 100.0, 0.1)
    q_joule_kw = (i_amp**2) * r_pack_ohm / 1000.0
    w_cool_kw = q_joule_kw / max(cop_cool, 1.0)
    # Full round-trip (charge + discharge) at symmetric C-rate
    ex_in = p_kw + q_joule_kw + w_cool_kw
    ex_out = max(0.0, p_kw - q_joule_kw)
    rte = ex_out / ex_in
    return _pack(
        model="battery_pack",
        domain="electrochemical_electronics",
        ex_in_kw=ex_in,
        ex_out_kw=ex_out,
        best_available_eta2=0.95,
        capex_proxy_usd=cap_kwh * 135.0 + q_joule_kw * 400.0,
        emissions_proxy_kgco2_hr=0.0,
        metrics={
            "round_trip_efficiency": rte,
            "joule_heat_kw": q_joule_kw,
            "cooling_work_kw": w_cool_kw,
            "c_rate": c_rate,
        },
        components=[
            {
                "id": "joule_internal_resistance",
                "exergy_destruction_kw": round(2.0 * q_joule_kw, 3),
            },
            {
                "id": "thermal_management_parasitic",
                "exergy_destruction_kw": round(w_cool_kw, 3),
            },
        ],
    )


def _electronics_cooling(p: Mapping[str, float], t0_k: float) -> dict[str, Any]:
    q_chip_kw = float(p.get("heat_load_kw", 10.0))
    r_th_k_kw = float(p.get("thermal_resistance_k_per_kw", 3.5))
    t_coolant_c = float(p.get("coolant_temp_c", 35.0))
    w_fan_pump = float(p.get("cooling_pump_fan_kw", 0.6))
    recover_heat = float(p.get("waste_heat_recovery_fraction", 0.0))
    t_j_c = t_coolant_c + q_chip_kw * r_th_k_kw
    t_j_k = t_j_c + _K0
    t_c_k = t_coolant_c + _K0
    ex_chip_heat = q_chip_kw * (1.0 - t0_k / t_j_k)
    ex_coolant = q_chip_kw * max(0.0, 1.0 - t0_k / t_c_k)
    ex_recovered = ex_coolant * min(max(recover_heat, 0.0), 0.9)
    return _pack(
        model="electronics_cooling",
        domain="electrochemical_electronics",
        ex_in_kw=ex_chip_heat + w_fan_pump,
        ex_out_kw=ex_recovered,
        best_available_eta2=0.75,
        capex_proxy_usd=q_chip_kw * (850.0 / max(r_th_k_kw, 0.5) ** 0.5),
        emissions_proxy_kgco2_hr=w_fan_pump * 0.30,
        metrics={
            "junction_temp_c": t_j_c,
            "coolant_temp_c": t_coolant_c,
            "cooling_pue_adder": w_fan_pump / q_chip_kw,
        },
        components=[
            {
                "id": "thermal_stack_conduction",
                "exergy_destruction_kw": round(max(0.0, ex_chip_heat - ex_coolant), 3),
            },
            {
                "id": "pump_fan_and_rejection",
                "exergy_destruction_kw": round(
                    max(0.0, w_fan_pump + ex_coolant - ex_recovered), 3
                ),
            },
        ],
    )


CORE_SYSTEM_MODELS: dict[
    str,
    tuple[
        str,
        str,
        dict[str, float],
        Callable[[Mapping[str, float], float], dict[str, Any]],
    ],
] = {
    "steam_cycle": (
        "industrial_thermal_power",
        "Rankine / CHP steam cycle",
        {
            "fuel_input_kw": 10000.0,
            "steam_temp_c": 480.0,
            "condenser_temp_c": 45.0,
            "boiler_efficiency": 0.88,
            "turbine_isentropic_eff": 0.84,
            "chp_heat_recovery_fraction": 0.0,
        },
        _steam_cycle,
    ),
    "brayton_cycle": (
        "industrial_thermal_power",
        "Gas turbine Brayton cycle (with optional regeneration)",
        {
            "air_mass_flow_kg_s": 20.0,
            "pressure_ratio": 14.0,
            "turbine_inlet_temp_c": 1150.0,
            "compressor_isentropic_eff": 0.86,
            "turbine_isentropic_eff": 0.88,
            "regenerator_effectiveness": 0.0,
        },
        _brayton_cycle,
    ),
    "orc_cycle": (
        "industrial_thermal_power",
        "Organic Rankine waste-heat recovery cycle",
        {
            "heat_source_kw": 2000.0,
            "source_temp_c": 160.0,
            "condenser_temp_c": 35.0,
            "evaporator_pinch_c": 12.0,
            "expander_isentropic_eff": 0.78,
        },
        _orc_cycle,
    ),
    "heat_pump": (
        "industrial_thermal_power",
        "Industrial high-temperature heat pump",
        {
            "heat_demand_kw": 1000.0,
            "source_temp_c": 25.0,
            "sink_temp_c": 85.0,
            "hx_pinch_c": 6.0,
            "carnot_efficiency_fraction": 0.52,
        },
        _heat_pump,
    ),
    "multistage_compressor": (
        "industrial_thermal_power",
        "Multi-stage intercooled gas compressor",
        {
            "mass_flow_kg_s": 1.5,
            "pressure_ratio": 8.0,
            "stages": 2.0,
            "isentropic_eff": 0.80,
            "intercooler_approach_c": 10.0,
        },
        _multistage_compressor,
    ),
    "furnace_recuperator": (
        "industrial_thermal_power",
        "High-temperature industrial furnace with recuperator",
        {
            "process_heat_kw": 5000.0,
            "process_temp_c": 900.0,
            "flue_exit_temp_c": 980.0,
            "recuperator_effectiveness": 0.45,
            "excess_air_fraction": 0.15,
        },
        _furnace_recuperator,
    ),
    "heat_exchanger": (
        "industrial_thermal_power",
        "Counterflow e-NTU heat exchanger (Bejan thermal vs pumping)",
        {
            "c_min_kw_per_k": 10.0,
            "c_ratio": 0.8,
            "ntu": 3.0,
            "t_hot_in_c": 220.0,
            "t_cold_in_c": 60.0,
        },
        _heat_exchanger,
    ),
    "electrolyzer": (
        "electrochemical_electronics",
        "PEM / SOEC water electrolyzer (Nernst + overpotential)",
        {
            "electric_input_kw": 1000.0,
            "operating_temp_c": 70.0,
            "current_density_a_cm2": 1.8,
            "area_specific_resistance_ohm_cm2": 0.14,
        },
        _electrolyzer,
    ),
    "fuel_cell": (
        "electrochemical_electronics",
        "PEMFC / SOFC fuel cell with optional CHP",
        {
            "h2_input_kg_hr": 25.0,
            "operating_temp_c": 80.0,
            "current_density_a_cm2": 0.8,
            "area_specific_resistance_ohm_cm2": 0.16,
            "chp_heat_recovery_fraction": 0.0,
        },
        _fuel_cell,
    ),
    "battery_pack": (
        "electrochemical_electronics",
        "Battery pack cycling (Joule I2R + thermal management)",
        {
            "pack_energy_kwh": 100.0,
            "c_rate": 1.0,
            "internal_resistance_mohm_per_kwh": 1.8,
            "thermal_mgmt_cop": 3.5,
        },
        _battery_pack,
    ),
    "electronics_cooling": (
        "electrochemical_electronics",
        "Semiconductor / data-center thermal loop & heat reuse",
        {
            "heat_load_kw": 10.0,
            "thermal_resistance_k_per_kw": 3.5,
            "coolant_temp_c": 35.0,
            "cooling_pump_fan_kw": 0.6,
            "waste_heat_recovery_fraction": 0.0,
        },
        _electronics_cooling,
    ),
}
