import pytest
from fastapi.testclient import TestClient

import main
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_demo_rate_limit():
    with main._demo_rate_lock:
        main._demo_rate_requests.clear()
    yield
    with main._demo_rate_lock:
        main._demo_rate_requests.clear()


def _thermal_payload(**overrides):
    payload = {
        "hourly_tariffs_per_kwh": [
            1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.2, 1.5,
            2.0, 2.5, 2.5, 2.0, 1.5, 1.5, 1.5, 2.0,
            3.0, 3.5, 3.0, 2.0, 1.5, 1.2, 1.0, 1.0,
        ],
        "base_load_kw": [
            70.0, 68.0, 66.0, 65.0, 65.0, 68.0, 85.0, 110.0,
            140.0, 160.0, 170.0, 165.0, 155.0, 150.0, 150.0, 160.0,
            180.0, 200.0, 190.0, 170.0, 140.0, 115.0, 95.0, 80.0,
        ],
        "outdoor_temp_c": [
            24.0, 24.0, 23.0, 23.0, 23.0, 24.0, 25.0, 27.0,
            29.0, 31.0, 33.0, 34.0, 35.0, 35.0, 34.0, 33.0,
            32.0, 30.0, 29.0, 28.0, 27.0, 26.0, 25.0, 24.0,
        ],
        "solar_kw": [
            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 10.0,
            25.0, 45.0, 60.0, 70.0, 72.0, 65.0, 50.0, 32.0,
            15.0, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        ],
        "indoor_temp_c": 24.0,
        "thermal_resistance_c_per_kw": 0.5,
        "thermal_capacitance_kwh_per_c": 25.0,
        "chiller_cop": 3.0,
        "min_temp_c": 20.0,
        "max_temp_c": 25.0,
        "max_chiller_power_kw": 100.0,
        "battery_capacity_kwh": 250.0,
        "max_battery_power_kw": 75.0,
        "initial_soc_kwh": 100.0,
        "battery_efficiency": 0.90,
    }
    payload.update(overrides)
    return payload


def _generate_key(email: str) -> str:
    response = client.post("/keys/generate", json={"email": email})
    assert response.status_code == 200
    return response.json()["api_key"]


def test_industrial_thermal_requires_api_key_and_meters_usage():
    missing = client.post("/optimize/industrial-thermal", json=_thermal_payload())
    assert missing.status_code == 401

    invalid = client.post(
        "/optimize/industrial-thermal",
        json=_thermal_payload(),
        headers={"X-API-Key": "gk_live_not_a_real_key"},
    )
    assert invalid.status_code == 401

    api_key = _generate_key("thermal-metered@example.com")
    before = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert before["usage_count"] == 0

    response = client.post(
        "/optimize/industrial-thermal",
        json=_thermal_payload(),
        headers={"X-API-Key": api_key},
    )
    assert response.status_code == 200

    after = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert after["usage_count"] == before["usage_count"] + 1
    assert after["remaining_quota"] == after["monthly_quota"] - after["usage_count"]


def test_industrial_thermal_returns_coupled_schedule_and_savings():
    payload = _thermal_payload()
    response = client.post(
        "/optimize/industrial-thermal",
        json=payload,
        headers={"X-API-Key": "dev-test-key"},
    )
    assert response.status_code == 200
    data = response.json()

    for field in (
        "chiller_power_kw",
        "indoor_temp_c",
        "battery_charge_kw",
        "battery_discharge_kw",
        "grid_import_kw",
    ):
        assert len(data[field]) == 24

    assert len(data["hourly_schedule"]) == 24
    summary = data["summary"]
    assert data["baseline_cost"] == summary["baseline_cost"]
    assert data["optimized_cost"] == summary["optimized_cost"]
    assert data["net_savings"] == summary["net_savings"]
    assert data["percent_savings"] == summary["percent_savings"]

    assert summary["baseline_cost"] > summary["optimized_cost"] > 0
    assert summary["net_savings"] > 0
    assert summary["percent_savings"] > 0

    eta = payload["battery_efficiency"] ** 0.5
    for t, row in enumerate(data["hourly_schedule"]):
        assert row["hour"] == t
        assert payload["min_temp_c"] - 1e-6 <= row["indoor_temp_c"] <= payload["max_temp_c"] + 1e-6
        assert payload["min_temp_c"] - 1e-6 <= row["next_indoor_temp_c"] <= payload["max_temp_c"] + 1e-6
        assert 0.0 <= row["chiller_power_kw"] <= payload["max_chiller_power_kw"] + 1e-6
        assert 0.0 <= row["battery_charge_kw"] <= payload["max_battery_power_kw"] + 1e-6
        assert 0.0 <= row["battery_discharge_kw"] <= payload["max_battery_power_kw"] + 1e-6
        assert row["grid_import_kw"] >= -1e-6

        # Coupled grid balance: import covers base + chiller + charge - discharge - solar.
        expected_floor = (
            row["base_load_kw"]
            + row["chiller_power_kw"]
            + row["battery_charge_kw"]
            - row["battery_discharge_kw"]
            - row["solar_kw"]
        )
        assert row["grid_import_kw"] >= expected_floor - 0.05

        # RC thermal transition: C * dT = (T_out - T_in)/R - COP * chiller.
        predicted_delta = (
            (row["outdoor_temp_c"] - row["indoor_temp_c"])
            / payload["thermal_resistance_c_per_kw"]
            - payload["chiller_cop"] * row["chiller_power_kw"]
        ) / payload["thermal_capacitance_kwh_per_c"]
        actual_delta = row["next_indoor_temp_c"] - row["indoor_temp_c"]
        assert actual_delta == pytest.approx(predicted_delta, abs=0.08)

    assert summary["total_chiller_kwh"] > 0
    assert max(data["indoor_temp_c"]) - min(data["indoor_temp_c"]) > 0.5

    # Battery SoC trajectory stays inside its usable capacity.
    for t in range(1, 24):
        soc_expected = payload["initial_soc_kwh"]
        for k in range(t):
            row = data["hourly_schedule"][k]
            soc_expected += eta * row["battery_charge_kw"]
            soc_expected -= (1.0 / eta) * row["battery_discharge_kw"]
        assert -0.05 <= soc_expected <= payload["battery_capacity_kwh"] + 0.05


def test_demo_industrial_thermal_runs_without_api_key_and_rate_limits():
    response = client.post("/demo/industrial-thermal", json={})
    assert response.status_code == 200
    data = response.json()
    assert data["demo"] is True
    assert len(data["chiller_power_kw"]) == 24
    assert len(data["indoor_temp_c"]) == 24
    assert len(data["battery_charge_kw"]) == 24
    assert len(data["battery_discharge_kw"]) == 24
    assert len(data["grid_import_kw"]) == 24
    assert len(data["hourly_schedule"]) == 24
    assert data["summary"]["net_savings"] > 0
    assert data["summary"]["percent_savings"] > 0

    assert response.headers["X-RateLimit-Limit"] == "20"
    assert response.headers["X-RateLimit-Remaining"] == "19"
    assert response.headers["X-RateLimit-Window"] == "3600"
    assert data["rate_limit"] == {
        "limit": 20,
        "remaining": 19,
        "window_seconds": 3600,
    }

    custom = client.post(
        "/demo/industrial-thermal",
        json=_thermal_payload(
            hourly_tariffs_per_kwh=[0.5] * 8 + [3.0] * 8 + [1.0] * 8,
        ),
        headers={"X-Forwarded-For": "198.51.100.42"},
    )
    assert custom.status_code == 200
    custom_data = custom.json()
    assert [row["tariff"] for row in custom_data["hourly_schedule"]] == (
        [0.5] * 8 + [3.0] * 8 + [1.0] * 8
    )
    assert custom_data["summary"]["net_savings"] > 0


def test_demo_industrial_thermal_shares_rate_limit_bucket():
    headers = {"X-Forwarded-For": "198.51.100.77"}
    for _ in range(20):
        response = client.post("/demo/industrial-thermal", json={}, headers=headers)
        assert response.status_code == 200

    blocked = client.post("/demo/industrial-thermal", json={}, headers=headers)
    assert blocked.status_code == 429
    assert "20 optimizations per hour" in blocked.json()["detail"]
    assert int(blocked.headers["Retry-After"]) > 0

    other = client.post(
        "/demo/industrial-thermal",
        json={},
        headers={"X-Forwarded-For": "198.51.100.78"},
    )
    assert other.status_code == 200
    assert other.headers["X-RateLimit-Remaining"] == "19"


def test_industrial_thermal_rejects_invalid_scenarios():
    out_of_bounds = client.post(
        "/optimize/industrial-thermal",
        json=_thermal_payload(indoor_temp_c=30.0),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert out_of_bounds.status_code == 400
    assert "Initial indoor temperature" in out_of_bounds.json()["detail"]

    bad_soc = client.post(
        "/optimize/industrial-thermal",
        json=_thermal_payload(battery_capacity_kwh=50.0, initial_soc_kwh=100.0),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert bad_soc.status_code == 400
    assert bad_soc.json()["detail"] == "Initial charge cannot exceed battery capacity."

    bad_band = client.post(
        "/optimize/industrial-thermal",
        json=_thermal_payload(min_temp_c=25.0, max_temp_c=20.0),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert bad_band.status_code == 400
    assert "min_temp_c" in bad_band.json()["detail"]

    infeasible = client.post(
        "/optimize/industrial-thermal",
        json=_thermal_payload(max_chiller_power_kw=0.001),
        headers={"X-API-Key": "dev-test-key"},
    )
    assert infeasible.status_code == 400
    assert "infeasible" in infeasible.json()["detail"].lower()

    short_arrays = client.post(
        "/demo/industrial-thermal",
        json={"outdoor_temp_c": [30.0] * 23},
    )
    assert short_arrays.status_code == 422


def test_landing_page_exposes_thermal_simulator_tab_and_v090_branding():
    body = client.get("/").text
    assert "v0.9.2" in body
    assert "Live Industrial Thermal &amp; Chiller Simulator" in body
    assert 'id="sim-tab-thermal"' in body
    assert 'id="tab-panel-thermal"' in body
    assert 'id="thermal-chart"' in body
    assert "runThermalDemo" in body
    assert "POST /demo/industrial-thermal" in body
    assert "POST /optimize/industrial-thermal" in body
