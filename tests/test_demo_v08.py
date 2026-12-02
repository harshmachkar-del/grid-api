import time

import pytest
from fastapi.testclient import TestClient

import main
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_demo_rate_limit():
    """Keep the in-memory per-IP counter isolated between tests."""
    with main._demo_rate_lock:
        main._demo_rate_requests.clear()
    yield
    with main._demo_rate_lock:
        main._demo_rate_requests.clear()


def test_demo_optimize_runs_without_api_key_and_returns_savings():
    response = client.post("/demo/optimize", json={})

    assert response.status_code == 200
    data = response.json()
    assert data["demo"] is True
    assert len(data["hourly_schedule"]) == 24

    summary = data["summary"]
    assert summary["baseline_cost"] > summary["optimized_cost"]
    assert summary["net_savings"] > 0
    assert summary["savings_percentage"] > 0

    # The documented sample day is used when the visitor sends an empty body.
    assert data["hourly_schedule"][0]["tariff"] == 1.0
    assert data["hourly_schedule"][0]["load_kwh"] == 10.0
    assert data["hourly_schedule"][11]["solar_kwh"] == 25.0

    assert response.headers["X-RateLimit-Limit"] == "20"
    assert response.headers["X-RateLimit-Remaining"] == "19"
    assert response.headers["X-RateLimit-Window"] == "3600"
    assert data["rate_limit"] == {
        "limit": 20,
        "remaining": 19,
        "window_seconds": 3600,
    }


def test_demo_optimize_accepts_custom_24h_arrays():
    tariffs = [0.5] * 8 + [3.0] * 8 + [1.0] * 8
    loads = [10.0] * 24
    solar = [0.0] * 24

    response = client.post(
        "/demo/optimize",
        json={
            "hourly_tariffs": tariffs,
            "hourly_load_kwh": loads,
            "hourly_solar_kwh": solar,
            "battery_capacity_kwh": 50.0,
            "max_power_kw": 10.0,
            "initial_soc_kwh": 5.0,
            "efficiency": 0.9,
        },
    )

    assert response.status_code == 200
    data = response.json()
    schedule = data["hourly_schedule"]

    assert [row["tariff"] for row in schedule] == tariffs
    assert [row["load_kwh"] for row in schedule] == loads
    assert [row["solar_kwh"] for row in schedule] == solar
    assert data["summary"]["net_savings"] > 0

    # Arbitrage must charge in the cheap block and discharge during the peak.
    assert sum(row["charge_kwh"] for row in schedule[:8]) > 0
    assert sum(row["discharge_kwh"] for row in schedule[8:16]) > 0


def test_demo_rate_limit_caps_each_ip_at_20_per_hour():
    headers = {"X-Forwarded-For": "198.51.100.10"}

    for index in range(20):
        response = client.post("/demo/optimize", json={}, headers=headers)
        assert response.status_code == 200
        assert response.headers["X-RateLimit-Remaining"] == str(19 - index)

    blocked = client.post("/demo/optimize", json={}, headers=headers)
    assert blocked.status_code == 429
    assert "20 optimizations per hour" in blocked.json()["detail"]
    assert int(blocked.headers["Retry-After"]) > 0

    # The limit is per IP: another visitor is unaffected.
    other_ip = client.post(
        "/demo/optimize",
        json={},
        headers={"X-Forwarded-For": "203.0.113.55"},
    )
    assert other_ip.status_code == 200
    assert other_ip.headers["X-RateLimit-Remaining"] == "19"


def test_demo_rate_limit_window_expires_old_requests():
    client_ip = "192.0.2.44"
    stale = time.time() - main.DEMO_RATE_WINDOW_SECONDS - 1
    with main._demo_rate_lock:
        main._demo_rate_requests[client_ip] = [stale] * 20

    response = client.post(
        "/demo/optimize",
        json={},
        headers={"X-Forwarded-For": client_ip},
    )

    assert response.status_code == 200
    assert response.headers["X-RateLimit-Remaining"] == "19"


def test_demo_rejects_invalid_payloads():
    short_arrays = client.post(
        "/demo/optimize",
        json={"hourly_tariffs": [1.0] * 23},
    )
    assert short_arrays.status_code == 422

    bad_soc = client.post(
        "/demo/optimize",
        json={"battery_capacity_kwh": 10.0, "initial_soc_kwh": 20.0},
    )
    assert bad_soc.status_code == 400
    assert bad_soc.json()["detail"] == "Initial charge cannot exceed battery capacity."


def test_landing_page_exposes_simulator_and_b2b_tier():
    body = client.get("/").text

    assert "Live 24h Battery &amp; Solar Savings Simulator" in body
    assert "Run Live Optimization" in body
    assert 'id="demo-chart"' in body
    assert "Custom B2B Integration" in body
    assert "₹15,000" in body
    assert "$200" in body
    assert "50% upfront via UPI" in body
