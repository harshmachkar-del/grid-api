from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert "EV-Fleet-LP" in data["engine"]
    assert "Industrial-Thermal-LP" in data["engine"]
    assert data["version"] == "1.0.0"


def test_root_serves_developer_portal():
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert "Grid & Battery Optimization" in body
    assert 'href="/docs"' in body
    assert "Get Free API Key" in body
    assert "Check API Usage" in body
    assert "GridClient" in body


def test_generate_key_and_check_usage():
    gen_res = client.post("/keys/generate", json={"email": "portal-user@example.com"})
    assert gen_res.status_code == 200
    api_key = gen_res.json()["api_key"]
    assert api_key.startswith("gk_live_")

    usage_res = client.get("/keys/usage", headers={"X-API-Key": api_key})
    assert usage_res.status_code == 200
    usage = usage_res.json()
    assert usage["plan"] == "free"
    assert usage["monthly_quota"] == 1000
    assert usage["remaining_quota"] == 1000 - usage["usage_count"]


def test_optimize_increments_usage_count():
    gen_res = client.post("/keys/generate", json={"email": "metered-user@example.com"})
    assert gen_res.status_code == 200
    api_key = gen_res.json()["api_key"]

    before = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert before["usage_count"] == 0

    opt_res = client.post(
        "/optimize/24h",
        json={
            "hourly_tariffs": [1.0] * 24,
            "hourly_load_kwh": [10.0] * 24,
        },
        headers={"X-API-Key": api_key},
    )
    assert opt_res.status_code == 200

    after = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert after["usage_count"] == before["usage_count"] + 1
    assert after["remaining_quota"] == after["monthly_quota"] - after["usage_count"]


def test_usage_response_includes_plan_tier():
    gen_res = client.post("/keys/generate", json={"email": "plan-field-user@example.com"})
    assert gen_res.status_code == 200
    api_key = gen_res.json()["api_key"]

    usage = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert usage["plan"] == "free"
    assert usage["monthly_quota"] == 1000
    assert usage["remaining_quota"] == 1000 - usage["usage_count"]


def test_billing_webhook_upgrades_free_key_to_pro():
    gen_res = client.post("/keys/generate", json={"email": "upgrade-user@example.com"})
    assert gen_res.status_code == 200
    api_key = gen_res.json()["api_key"]

    before = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert before["plan"] == "free"
    assert before["monthly_quota"] == 1000

    webhook_res = client.post(
        "/billing/webhook",
        json={"api_key": api_key, "plan": "pro"},
        headers={"X-Billing-Webhook-Secret": "dev_webhook_secret"},
    )
    assert webhook_res.status_code == 200
    payload = webhook_res.json()
    assert payload["plan"] == "pro"
    assert payload["monthly_quota"] == 50000

    after = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert after["plan"] == "pro"
    assert after["monthly_quota"] == 50000
    assert after["remaining_quota"] == 50000 - after["usage_count"]


def test_billing_webhook_rejects_invalid_secret():
    gen_res = client.post("/keys/generate", json={"email": "bad-secret-user@example.com"})
    api_key = gen_res.json()["api_key"]

    response = client.post(
        "/billing/webhook",
        json={"api_key": api_key, "plan": "pro"},
        headers={"X-Billing-Webhook-Secret": "wrong_secret"},
    )
    assert response.status_code == 401

    usage = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert usage["plan"] == "free"
    assert usage["monthly_quota"] == 1000


def test_billing_webhook_accepts_billing_secret_header_alias():
    gen_res = client.post("/keys/generate", json={"email": "alias-secret-user@example.com"})
    api_key = gen_res.json()["api_key"]

    response = client.post(
        "/billing/webhook",
        json={"api_key": api_key, "plan": "pro"},
        headers={"BILLING_WEBHOOK_SECRET": "dev_webhook_secret"},
    )
    assert response.status_code == 200
    assert response.json()["monthly_quota"] == 50000
