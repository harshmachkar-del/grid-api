from pathlib import Path
import math

import pytest
from fastapi.testclient import TestClient

import main
from gridapi import GridClient
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_demo_rate_limit():
    with main._demo_rate_lock:
        main._demo_rate_requests.clear()
    yield
    with main._demo_rate_lock:
        main._demo_rate_requests.clear()


def _stochastic_scenarios():
    return [
        {
            "name": "Clear Sky",
            "weight": 0.5,
            "hourly_tariffs": list(main.DEMO_HOURLY_TARIFFS),
            "base_load_kw": list(main.DEMO_STOCHASTIC_CLEAR_SKY_LOAD_KW),
            "outdoor_temp_c": list(main.DEMO_STOCHASTIC_CLEAR_SKY_OUTDOOR_TEMP_C),
            "solar_kw": list(main.DEMO_STOCHASTIC_CLEAR_SKY_SOLAR_KW),
        },
        {
            "name": "Afternoon Cloud Cover",
            "weight": 0.3,
            "hourly_tariffs": list(main.DEMO_HOURLY_TARIFFS),
            "base_load_kw": list(main.DEMO_STOCHASTIC_CLOUD_LOAD_KW),
            "outdoor_temp_c": list(main.DEMO_STOCHASTIC_CLOUD_OUTDOOR_TEMP_C),
            "solar_kw": list(main.DEMO_STOCHASTIC_CLOUD_SOLAR_KW),
        },
        {
            "name": "Heatwave Peak Load",
            "weight": 0.2,
            "hourly_tariffs": list(main.DEMO_HOURLY_TARIFFS),
            "base_load_kw": list(main.DEMO_STOCHASTIC_HEATWAVE_LOAD_KW),
            "outdoor_temp_c": list(main.DEMO_STOCHASTIC_HEATWAVE_OUTDOOR_TEMP_C),
            "solar_kw": list(main.DEMO_STOCHASTIC_HEATWAVE_SOLAR_KW),
        },
    ]


def _stochastic_payload(**overrides):
    payload = {
        "scenarios": _stochastic_scenarios(),
        "indoor_temp_c": 24.0,
        "thermal_resistance_c_per_kw": 0.5,
        "thermal_capacitance_kwh_per_c": 25.0,
        "chiller_cop": 3.0,
        "min_temp_c": 20.0,
        "max_temp_c": 25.0,
        "max_chiller_power_kw": 100.0,
        "battery_capacity_kwh": 250.0,
        "max_power_kw": 75.0,
        "initial_soc_kwh": 100.0,
        "efficiency": 0.90,
        "worst_case_peak_penalty": 0.5,
    }
    payload.update(overrides)
    return payload


def _generate_key(email: str) -> str:
    response = client.post("/keys/generate", json={"email": email})
    assert response.status_code == 200
    return response.json()["api_key"]


def test_stochastic_requires_api_key_and_meters_usage_once():
    missing = client.post("/optimize/stochastic", json=_stochastic_payload())
    assert missing.status_code == 401

    invalid = client.post(
        "/optimize/stochastic",
        json=_stochastic_payload(),
        headers={"X-API-Key": "gk_live_not_a_real_key"},
    )
    assert invalid.status_code == 401

    api_key = _generate_key("stochastic-metered@example.com")
    before = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert before["usage_count"] == 0

    response = client.post(
        "/optimize/stochastic",
        json=_stochastic_payload(),
        headers={"X-API-Key": api_key},
    )
    assert response.status_code == 200

    after = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert after["usage_count"] == before["usage_count"] + 1
    assert after["remaining_quota"] == after["monthly_quota"] - after["usage_count"]


def test_stochastic_returns_weighted_cost_breakdown_and_risk_hedged_schedule():
    payload = _stochastic_payload()
    response = client.post(
        "/optimize/stochastic",
        json=payload,
        headers={"X-API-Key": "dev-test-key"},
    )
    assert response.status_code == 200
    data = response.json()

    for field in (
        "expected_cost",
        "worst_case_cost",
        "baseline_expected_cost",
        "expected_savings",
        "percent_savings",
        "scenario_breakdown",
        "hourly_schedule",
        "risk_hedged_schedule",
        "deterministic_schedule",
        "deterministic",
        "summary",
    ):
        assert field in data

    breakdown = data["scenario_breakdown"]
    assert len(breakdown) == 3
    assert [item["name"] for item in breakdown] == [
        "Clear Sky",
        "Afternoon Cloud Cover",
        "Heatwave Peak Load",
    ]
    assert sum(item["weight"] for item in breakdown) == pytest.approx(1.0)

    weighted_cost = sum(item["weight"] * item["optimized_cost"] for item in breakdown)
    weighted_baseline = sum(item["weight"] * item["baseline_cost"] for item in breakdown)
    assert data["expected_cost"] == pytest.approx(weighted_cost, abs=0.02)
    assert data["baseline_expected_cost"] == pytest.approx(weighted_baseline, abs=0.02)
    assert data["worst_case_cost"] == pytest.approx(
        max(item["optimized_cost"] for item in breakdown), abs=0.02
    )
    assert data["expected_savings"] == pytest.approx(
        data["baseline_expected_cost"] - data["expected_cost"], abs=0.02
    )
    assert data["expected_savings"] > 0
    assert data["percent_savings"] == pytest.approx(
        data["expected_savings"] / data["baseline_expected_cost"] * 100.0, abs=0.05
    )
    assert data["summary"]["expected_cost"] == data["expected_cost"]

    schedule = data["hourly_schedule"]
    assert len(schedule) == 24
    assert data["risk_hedged_schedule"] == schedule
    assert len(data["deterministic_schedule"]) == 24
    assert len(data["chiller_power_kw"]) == 24
    assert len(data["battery_charge_kw"]) == 24
    assert len(data["battery_discharge_kw"]) == 24
    assert len(data["battery_soc_kwh"]) == 24

    eta = math.sqrt(payload["efficiency"])
    soc = payload["initial_soc_kwh"]
    for hour, row in enumerate(schedule):
        assert row["hour"] == hour
        assert 0.0 <= row["chiller_power_kw"] <= payload["max_chiller_power_kw"] + 1e-6
        assert 0.0 <= row["battery_charge_kw"] <= payload["max_power_kw"] + 1e-6
        assert 0.0 <= row["battery_discharge_kw"] <= payload["max_power_kw"] + 1e-6
        soc = soc + eta * row["battery_charge_kw"] - (1.0 / eta) * row["battery_discharge_kw"]
        assert -0.05 <= soc <= payload["battery_capacity_kwh"] + 0.05
        assert row["battery_soc_kwh"] == pytest.approx(soc, abs=0.05)
        assert row["worst_case_grid_import_kw"] >= row["expected_grid_import_kw"] - 1e-6
        assert set(row["scenario_grid_import_kw"]) == {
            "Clear Sky",
            "Afternoon Cloud Cover",
            "Heatwave Peak Load",
        }

    # The same first-stage chiller and battery dispatch powers every scenario.
    for item in breakdown:
        assert len(item["hourly_schedule"]) == 24
        scenario = next(s for s in payload["scenarios"] if s["name"] == item["name"])
        for hour, row in enumerate(item["hourly_schedule"]):
            shared = schedule[hour]
            assert row["chiller_power_kw"] == shared["chiller_power_kw"]
            assert row["battery_charge_kw"] == shared["battery_charge_kw"]
            assert row["battery_discharge_kw"] == shared["battery_discharge_kw"]
            assert row["grid_import_kw"] == shared["scenario_grid_import_kw"][item["name"]]
            assert payload["min_temp_c"] - 0.06 <= row["indoor_temp_c"] <= payload["max_temp_c"] + 0.06
            assert payload["min_temp_c"] - 0.06 <= row["next_indoor_temp_c"] <= payload["max_temp_c"] + 0.06
            expected_floor = (
                scenario["base_load_kw"][hour]
                + row["chiller_power_kw"]
                + row["battery_charge_kw"]
                - row["battery_discharge_kw"]
                - scenario["solar_kw"][hour]
            )
            assert row["grid_import_kw"] >= expected_floor - 0.06

    assert data["worst_case_peak_kw"] >= max(
        item["peak_grid_import_kw"] for item in breakdown
    ) - 0.05
    assert data["deterministic"]["expected_cost"] == data["deterministic_expected_cost"]
    assert data["deterministic_worst_case_cost"] == data["deterministic"]["worst_case_cost"]


def test_stochastic_weights_normalize_and_top_level_profiles_fallback():
    common_tariffs = [0.5] * 8 + [3.0] * 8 + [1.0] * 8
    common_load = [20.0] * 24
    common_outdoor = [26.0] * 24
    payload = {
        "scenarios": [
            {"name": "Low Solar", "weight": 2, "solar_kw": [0.0] * 24},
            {"name": "Bright Solar", "weight": 3, "solar_kw": [10.0] * 24},
        ],
        "hourly_tariffs_per_kwh": common_tariffs,
        "base_load_kw": common_load,
        "outdoor_temp_c": common_outdoor,
        "initial_soc_kwh": 50.0,
        "battery_capacity_kwh": 100.0,
        "max_power_kw": 25.0,
        "worst_case_peak_penalty": 1.0,
    }
    response = client.post(
        "/optimize/stochastic",
        json=payload,
        headers={"X-API-Key": "dev-test-key"},
    )
    assert response.status_code == 200
    data = response.json()
    weights = [item["weight"] for item in data["scenario_breakdown"]]
    assert weights == pytest.approx([0.4, 0.6])
    assert [row["tariff"] for row in data["hourly_schedule"]] == common_tariffs
    assert data["expected_savings"] > 0


def test_demo_stochastic_runs_without_api_key_and_rate_limits():
    response = client.post("/demo/stochastic", json={})
    assert response.status_code == 200
    data = response.json()
    assert data["demo"] is True
    assert len(data["scenario_breakdown"]) == 3
    assert len(data["hourly_schedule"]) == 24
    assert len(data["deterministic_schedule"]) == 24
    assert data["expected_savings"] > 0
    assert data["percent_savings"] > 0
    assert data["worst_case_peak_kw"] <= data["deterministic_worst_case_peak_kw"] + 1e-6
    assert "Clear Sky" in [item["name"] for item in data["scenario_breakdown"]]

    assert response.headers["X-RateLimit-Limit"] == "20"
    assert response.headers["X-RateLimit-Remaining"] == "19"
    assert response.headers["X-RateLimit-Window"] == "3600"
    assert data["rate_limit"] == {
        "limit": 20,
        "remaining": 19,
        "window_seconds": 3600,
    }


def test_demo_stochastic_accepts_custom_scenarios_and_shares_rate_bucket():
    headers = {"X-Forwarded-For": "203.0.113.90"}
    custom = client.post(
        "/demo/stochastic",
        json={
            "scenarios": [
                {
                    "name": "Custom Mild",
                    "weight": 1,
                    "hourly_tariffs": [0.5] * 8 + [3.0] * 8 + [1.0] * 8,
                    "base_load_kw": [30.0] * 24,
                    "outdoor_temp_c": [26.0] * 24,
                    "solar_kw": [0.0] * 24,
                }
            ],
            "initial_soc_kwh": 40.0,
            "battery_capacity_kwh": 100.0,
            "max_power_kw": 25.0,
        },
        headers=headers,
    )
    assert custom.status_code == 200
    custom_data = custom.json()
    assert custom_data["scenario_breakdown"][0]["name"] == "Custom Mild"
    assert custom_data["rate_limit"]["remaining"] == 19

    # Demo endpoints share the per-IP bucket.
    shared = client.post("/demo/optimize", json={}, headers=headers)
    assert shared.status_code == 200
    assert shared.headers["X-RateLimit-Remaining"] == "18"

    for _ in range(18):
        allowed = client.post("/demo/stochastic", json={}, headers=headers)
        assert allowed.status_code == 200
    blocked = client.post("/demo/stochastic", json={}, headers=headers)
    assert blocked.status_code == 429
    assert "20 optimizations per hour" in blocked.json()["detail"]
    assert int(blocked.headers["Retry-After"]) > 0


def test_stochastic_rejects_invalid_scenarios():
    missing_scenarios = client.post(
        "/optimize/stochastic",
        json={"worst_case_peak_penalty": 1.0},
        headers={"X-API-Key": "dev-test-key"},
    )
    assert missing_scenarios.status_code == 422

    short_profile = _stochastic_payload()
    short_profile["scenarios"] = [
        {
            "name": "Bad",
            "weight": 1,
            "hourly_tariffs": [1.0] * 23,
            "base_load_kw": [10.0] * 24,
            "outdoor_temp_c": [24.0] * 24,
        }
    ]
    response = client.post(
        "/optimize/stochastic",
        json=short_profile,
        headers={"X-API-Key": "dev-test-key"},
    )
    assert response.status_code == 422

    bad_soc = client.post(
        "/optimize/stochastic",
        json=_stochastic_payload(
            battery_capacity_kwh=50.0, initial_soc_kwh=100.0
        ),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert bad_soc.status_code == 400
    assert bad_soc.json()["detail"] == "Initial charge cannot exceed battery capacity."

    bad_band = client.post(
        "/optimize/stochastic",
        json=_stochastic_payload(min_temp_c=25.0, max_temp_c=20.0),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert bad_band.status_code == 400
    assert "min_temp_c" in bad_band.json()["detail"]

    bad_indoor = client.post(
        "/optimize/stochastic",
        json=_stochastic_payload(indoor_temp_c=30.0),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert bad_indoor.status_code == 400
    assert "Initial indoor temperature" in bad_indoor.json()["detail"]

    infeasible = client.post(
        "/optimize/stochastic",
        json=_stochastic_payload(max_chiller_power_kw=0.001),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert infeasible.status_code == 400
    assert "infeasible" in infeasible.json()["detail"].lower()

    negative_weight = _stochastic_payload()
    negative_weight["scenarios"][0]["weight"] = -0.5
    bad_weight = client.post(
        "/optimize/stochastic",
        json=negative_weight,
        headers={"X-API-Key": "dev-test-key"},
    )
    assert bad_weight.status_code == 422


def test_gridclient_optimize_stochastic_posts_scenarios_and_alias_params():
    calls = []

    class FakeResponse:
        status_code = 200
        text = "{}"

        def raise_for_status(self):
            return None

        def json(self):
            return {"expected_cost": 123.45, "expected_savings": 67.89}

    def fake_post(url, json=None, timeout=None):
        calls.append({"url": url, "json": json, "timeout": timeout})
        return FakeResponse()

    sdk = GridClient(base_url="https://example.test/", api_key="gk_live_test")
    sdk.session.post = fake_post
    scenarios = [
        {
            "name": "Clear Sky",
            "weight": 0.5,
            "hourly_tariffs": [1.0] * 24,
            "base_load_kw": [10.0] * 24,
            "outdoor_temp_c": [24.0] * 24,
            "solar_kw": [0.0] * 24,
        },
        {
            "name": "Heatwave",
            "weight": 0.5,
            "hourly_tariffs": [1.0] * 24,
            "base_load_kw": [12.0] * 24,
            "outdoor_temp_c": [30.0] * 24,
            "solar_kw": [0.0] * 24,
        },
    ]

    result = sdk.optimize_stochastic(
        scenarios=scenarios,
        battery_capacity_kwh=100.0,
        max_power_kw=25.0,
        initial_soc_kwh=20.0,
        efficiency=0.9,
        peak_demand_penalty=1.25,
    )
    assert result["expected_cost"] == 123.45
    assert len(calls) == 1
    assert calls[0]["url"] == "https://example.test/optimize/stochastic"
    assert calls[0]["timeout"] == 10.0
    payload = calls[0]["json"]
    assert payload["scenarios"] == scenarios
    assert payload["battery_capacity_kwh"] == 100.0
    assert payload["max_power_kw"] == 25.0
    assert payload["initial_soc_kwh"] == 20.0
    assert payload["efficiency"] == 0.9
    assert payload["peak_demand_penalty"] == 1.25
    assert "worst_case_peak_penalty" not in payload


def test_portal_and_readme_expose_v10_stochastic_and_hacs_card():
    root = Path(__file__).resolve().parents[1]
    body = client.get("/").text
    readme = (root / "README.md").read_text(encoding="utf-8")

    assert "v1.0.0" in body
    assert "v1.0.0" in readme
    assert "0.9.2" not in readme
    assert "Stochastic Weather &amp; Load Uncertainty Simulator" in body
    assert 'id="sim-tab-stochastic"' in body
    assert 'id="tab-panel-stochastic"' in body
    assert 'id="stochastic-run-btn"' in body
    assert 'id="stochastic-chart"' in body
    assert "runStochasticDemo" in body
    assert "fetch('/demo/stochastic'" in body
    assert "POST /demo/stochastic" in body
    assert "POST /optimize/stochastic" in body
    assert "deterministic_schedule" in body
    assert "optimize_stochastic" in body
    assert "Home Assistant (HACS) Ready" in body
    assert 'href="https://github.com/harshmachkar-del/gridapi-homeassistant"' in body
    assert "https://grid-api-3n0j.onrender.com" in body

    assert "POST /optimize/stochastic" in readme
    assert "POST /demo/stochastic" in readme
    assert "optimize_stochastic" in readme
    assert "Stochastic Weather & Load Uncertainty Simulator" in readme
