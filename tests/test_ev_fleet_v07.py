import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def force_sqlite_backend(monkeypatch):
    """Keep metering deterministic by using the SQLite fallback."""
    monkeypatch.delenv("FIREBASE_CREDENTIALS_JSON", raising=False)
    import db.key_store as ks

    ks._firestore_client = None
    yield
    ks._firestore_client = None


def _payload(**overrides):
    payload = {
        "electricity_tariffs": [1.0] * 24,
        "transformer_limit_kw": 50.0,
        "base_building_load_kw": [0.0] * 24,
        "vehicles": [
            {
                "vehicle_id": "van-01",
                "energy_needed_kwh": 20.0,
                "max_charge_rate_kw": 5.0,
                "arrival_hour": 0,
                "departure_hour": 24,
            }
        ],
    }
    payload.update(overrides)
    return payload


def _generate_key(email: str) -> str:
    response = client.post("/keys/generate", json={"email": email})
    assert response.status_code == 200
    return response.json()["api_key"]


def test_ev_fleet_shifts_charging_to_cheap_hours_and_saves_money():
    tariffs = [
        3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 1.0, 1.0,
        1.0, 1.0, 0.5, 0.5, 0.5, 0.5, 0.5, 1.0,
        2.0, 2.5, 2.5, 2.0, 1.5, 1.0, 0.8, 0.6,
    ]
    response = client.post(
        "/optimize/ev-fleet",
        json=_payload(
            electricity_tariffs=tariffs,
            base_building_load_kw=[2.0] * 24,
            transformer_limit_kw=20.0,
            vehicles=[
                {
                    "vehicle_id": "van-01",
                    "energy_needed_kwh": 30.0,
                    "max_charge_rate_kw": 5.0,
                    "arrival_hour": 0,
                    "departure_hour": 24,
                }
            ],
        ),
        headers={"X-API-Key": "dev-test-key"},
    )

    assert response.status_code == 200
    data = response.json()
    summary = data["summary"]

    assert summary["optimized_cost"] < summary["baseline_cost"]
    assert summary["net_savings"] > 0
    assert summary["savings_percentage"] > 0
    assert data["net_savings"] == summary["net_savings"]

    vehicle = data["vehicles"][0]
    assert vehicle["vehicle_id"] == "van-01"
    assert len(vehicle["hourly_charge_kw"]) == 24
    assert sum(vehicle["hourly_charge_kw"]) == pytest.approx(30.0, abs=0.2)

    # The expensive hours 0-5 were used by immediate charging in the baseline,
    # but the optimizer should avoid them in favour of the cheap midday window.
    assert sum(vehicle["hourly_charge_kw"][0:6]) == pytest.approx(0.0, abs=0.01)
    assert sum(vehicle["hourly_charge_kw"][10:15]) == pytest.approx(25.0, abs=0.2)


def test_ev_fleet_enforces_transformer_peak_limit():
    vehicles = [
        {
            "vehicle_id": f"van-{index}",
            "energy_needed_kwh": 40.0,
            "max_charge_rate_kw": 10.0,
            "arrival_hour": 0,
            "departure_hour": 24,
        }
        for index in range(1, 4)
    ]

    response = client.post(
        "/optimize/ev-fleet",
        json=_payload(
            transformer_limit_kw=7.0,
            vehicles=vehicles,
        ),
        headers={"X-API-Key": "dev-test-key"},
    )

    assert response.status_code == 200
    data = response.json()

    for row in data["hourly_schedule"]:
        assert row["ev_charge_kw"] <= 7.0 + 1e-6
        assert sum(row["vehicle_charge_kw"].values()) <= 7.0 + 1e-6

    assert data["summary"]["peak_ev_load_kw"] <= 7.0 + 1e-6
    assert data["summary"]["baseline_peak_ev_load_kw"] > 7.0
    for vehicle in data["vehicles"]:
        assert vehicle["energy_scheduled_kwh"] == pytest.approx(40.0, abs=0.2)


def test_ev_fleet_respects_arrival_windows_and_departure_deadlines():
    vehicles = [
        {
            "vehicle_id": "morning",
            "energy_needed_kwh": 8.0,
            "max_charge_rate_kw": 4.0,
            "arrival_hour": 8,
            "departure_hour": 12,
        },
        {
            "vehicle_id": "evening",
            "energy_needed_kwh": 6.0,
            "max_charge_rate_kw": 3.0,
            "arrival_hour": 18,
            "departure_hour": 22,
        },
        {
            "vehicle_id": "overnight",
            "energy_needed_kwh": 8.0,
            "max_charge_rate_kw": 2.0,
            "arrival_hour": 22,
            "departure_hour": 6,
        },
    ]

    response = client.post(
        "/optimize/ev-fleet",
        json=_payload(vehicles=vehicles),
        headers={"X-API-Key": "dev-test-key"},
    )

    assert response.status_code == 200
    data = response.json()
    by_id = {vehicle["vehicle_id"]: vehicle for vehicle in data["vehicles"]}

    for vehicle_id, allowed_hours in {
        "morning": set(range(8, 12)),
        "evening": set(range(18, 22)),
        "overnight": set(range(22, 24)) | set(range(0, 6)),
    }.items():
        schedule = by_id[vehicle_id]["hourly_charge_kw"]
        assert len(schedule) == 24
        for hour, charge in enumerate(schedule):
            if hour not in allowed_hours:
                assert charge == pytest.approx(0.0, abs=1e-9)
        assert sum(schedule) == pytest.approx(
            by_id[vehicle_id]["energy_needed_kwh"], abs=0.2
        )


def test_ev_fleet_requires_api_key_and_increments_usage():
    payload = _payload()

    missing = client.post("/optimize/ev-fleet", json=payload)
    assert missing.status_code == 401

    invalid = client.post(
        "/optimize/ev-fleet",
        json=payload,
        headers={"X-API-Key": "gk_live_not_a_real_key"},
    )
    assert invalid.status_code == 401

    api_key = _generate_key("ev-metered-user@example.com")
    before = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert before["usage_count"] == 0

    response = client.post(
        "/optimize/ev-fleet",
        json=payload,
        headers={"X-API-Key": api_key},
    )
    assert response.status_code == 200

    after = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert after["usage_count"] == before["usage_count"] + 1
    assert after["remaining_quota"] == after["monthly_quota"] - after["usage_count"]


def test_ev_fleet_enforces_monthly_quota():
    api_key = _generate_key("ev-quota-user@example.com")

    import db.key_store as ks

    conn = ks.get_db_connection()
    conn.execute(
        "UPDATE api_keys SET usage_count = monthly_quota WHERE api_key = ?",
        (api_key,),
    )
    conn.commit()
    conn.close()

    response = client.post(
        "/optimize/ev-fleet",
        json=_payload(),
        headers={"X-API-Key": api_key},
    )
    assert response.status_code == 429
    assert response.json()["detail"] == "Monthly quota exceeded."


def test_ev_fleet_rejects_impossible_departure_window():
    response = client.post(
        "/optimize/ev-fleet",
        json=_payload(
            vehicles=[
                {
                    "vehicle_id": "late-van",
                    "energy_needed_kwh": 100.0,
                    "max_charge_rate_kw": 1.0,
                    "arrival_hour": 0,
                    "departure_hour": 2,
                }
            ]
        ),
        headers={"X-API-Key": "dev-test-key"},
    )

    assert response.status_code == 400
    assert "cannot meet its energy target" in response.json()["detail"]


def test_ev_fleet_documented_in_swagger_with_example():
    schema = client.get("/openapi.json").json()
    path = schema["paths"]["/optimize/ev-fleet"]["post"]
    assert "requestBody" in path
    examples = path["requestBody"]["content"]["application/json"].get("examples", {})
    assert "two_vehicle_fleet" in examples
    assert examples["two_vehicle_fleet"]["value"]["vehicles"]
