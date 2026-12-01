from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert data["engine"] == "24h-LP-Optimizer"
    assert data["version"] == "0.3.0"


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
    assert usage["monthly_quota"] == 1000
    assert usage["remaining_quota"] == 1000 - usage["usage_count"]
