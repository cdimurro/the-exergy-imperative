import pytest

import exergy_imperative as xi


def test_from_exergy_ledger_scalar_fx_preserves_provenance():
    row = {
        "record_id": "XAI4HEAT-0001",
        "source_id": "SRC-XAI4HEAT",
        "geo_code": "SRB",
        "sector_code": "35",
        "carrier": "district_heat",
        "stage": "final",
        "energy_mwh": 100.0,
        "source_c": 85.0,
        "return_c": 55.0,
        "sink_c": 20.0,
        "fx": 0.145,
        "accessible_exergy_mwh": 14.5,
        "fidelity_tier": "F3",
        "notation": "100 MWh_th, fx = 0.145 [Th = 85->55 C, T0 = 20 C]",
    }
    result = xi.from_exergy_ledger(row)
    assert result.useful_exergy is not None
    assert result.useful_exergy.value == pytest.approx(14.5)
    assert result.tier == xi.FidelityTier.F3
    assert result.request["exergy_ledger"]["record_id"] == "XAI4HEAT-0001"
    assert result.request["exergy_ledger"]["source_id"] == "SRC-XAI4HEAT"


def test_from_exergy_ledger_bounded_interval_preserves_low_and_high():
    row = {
        "record_id": "NREL-0042",
        "source_id": "SRC-NREL-THERM",
        "geo_code": "US-TX",
        "sector_code": "311",
        "carrier": "heat_unspecified",
        "stage": "useful",
        "energy_mwh": 200.0,
        "fx": None,
        "fx_low": 0.214,
        "fx_high": 0.440,
        "fx_high_open": False,
        "accessible_exergy_mwh_low": 42.8,
        "accessible_exergy_mwh_high": 88.0,
        "fidelity_tier": "F2",
    }
    result = xi.from_exergy_ledger(row)
    assert result.exergy_factor is not None
    assert result.exergy_factor.low == pytest.approx(0.214)
    assert result.exergy_factor.high == pytest.approx(0.440)
    assert result.exergy_factor.value == pytest.approx(0.327)
    assert result.useful_exergy is not None
    assert result.useful_exergy.low == pytest.approx(42.8)
    assert result.useful_exergy.high == pytest.approx(88.0)
    assert result.tier == xi.FidelityTier.F2
    assert any("bounded fx interval" in w for w in result.warnings)


def test_from_exergy_ledger_open_upper_bin_uses_conservative_lower_bound():
    row = {
        "record_id": "IHEU-1000",
        "source_id": "SRC-IHEU",
        "geo_code": "DEU",
        "sector_code": "2394",
        "carrier": "heat_unspecified",
        "stage": "useful",
        "energy_mwh": 500.0,
        "fx": None,
        "fx_low": 0.77,
        "fx_high": None,
        "fx_high_open": True,
        "accessible_exergy_mwh_low": 385.0,
        "fidelity_tier": "F2",
    }
    result = xi.from_exergy_ledger(row)
    assert result.exergy_factor is not None
    assert result.exergy_factor.value == pytest.approx(0.77)
    assert result.exergy_factor.low == pytest.approx(0.77)
    assert result.exergy_factor.high is None
    assert result.useful_exergy is not None
    assert result.useful_exergy.value == pytest.approx(385.0)
    assert any("open-ended upper bound" in w for w in result.warnings)


def test_from_exergy_ledger_thermal_state_and_f0_rejection():
    thermal = xi.from_exergy_ledger(
        {"energy_mwh": 10.0, "source_c": 80.0, "sink_c": 20.0}
    )
    assert thermal.exergy_factor is not None
    assert thermal.exergy_factor.value == pytest.approx(1 - 293.15 / 353.15)

    with pytest.raises(ValueError, match="F0 blind-energy"):
        xi.from_exergy_ledger(
            {
                "record_id": "ESTAT-F0",
                "carrier": "heat_unspecified",
                "energy_mwh": 50.0,
                "fidelity_tier": "F0",
            }
        )
