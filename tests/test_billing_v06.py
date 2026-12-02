import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def force_sqlite_backend(monkeypatch):
    """Keep billing tests deterministic by using the SQLite fallback."""
    monkeypatch.delenv("FIREBASE_CREDENTIALS_JSON", raising=False)
    import db.key_store as ks

    ks._firestore_client = None
    yield
    ks._firestore_client = None


def _generate_key(email: str) -> str:
    response = client.post("/keys/generate", json={"email": email})
    assert response.status_code == 200
    return response.json()["api_key"]


def _razorpay_signature(body: bytes, secret: str = "dev_razorpay_secret") -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _razorpay_payload(api_key: str) -> dict:
    return {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_test_123",
                    "notes": {"api_key": api_key},
                }
            }
        },
    }


# --- GET /config -----------------------------------------------------------


def test_config_returns_env_billing_settings(monkeypatch):
    monkeypatch.setenv("PRO_CHECKOUT_URL", "https://rzp.io/l/grid-pro")
    monkeypatch.setenv("PRO_UPI_ID", "gridapi@upi")

    response = client.get("/config")

    assert response.status_code == 200
    assert response.json() == {
        "pro_checkout_url": "https://rzp.io/l/grid-pro",
        "upi_id": "gridapi@upi",
    }


def test_config_defaults_to_empty_strings(monkeypatch):
    monkeypatch.delenv("PRO_CHECKOUT_URL", raising=False)
    monkeypatch.delenv("PRO_UPI_ID", raising=False)

    response = client.get("/config")

    assert response.status_code == 200
    assert response.json() == {"pro_checkout_url": "", "upi_id": ""}


# --- POST /billing/razorpay-webhook ---------------------------------------


def test_razorpay_webhook_upgrades_key_with_valid_signature(monkeypatch):
    monkeypatch.delenv("RAZORPAY_WEBHOOK_SECRET", raising=False)
    api_key = _generate_key("razorpay-user@example.com")

    body = json.dumps(_razorpay_payload(api_key)).encode("utf-8")
    response = client.post(
        "/billing/razorpay-webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _razorpay_signature(body),
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["plan"] == "pro"
    assert data["monthly_quota"] == 50000

    usage = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert usage["plan"] == "pro"
    assert usage["monthly_quota"] == 50000


def test_razorpay_webhook_uses_configured_secret(monkeypatch):
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "whsec_production")
    api_key = _generate_key("razorpay-secret-user@example.com")

    body = json.dumps(_razorpay_payload(api_key)).encode("utf-8")
    response = client.post(
        "/billing/razorpay-webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _razorpay_signature(body, "whsec_production"),
        },
    )

    assert response.status_code == 200
    assert response.json()["plan"] == "pro"


def test_razorpay_webhook_rejects_invalid_signature(monkeypatch):
    monkeypatch.delenv("RAZORPAY_WEBHOOK_SECRET", raising=False)
    api_key = _generate_key("razorpay-bad-signature@example.com")

    body = json.dumps(_razorpay_payload(api_key)).encode("utf-8")
    response = client.post(
        "/billing/razorpay-webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": "0" * 64,
        },
    )

    assert response.status_code == 401
    usage = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert usage["plan"] == "free"
    assert usage["monthly_quota"] == 1000


def test_razorpay_webhook_requires_signature(monkeypatch):
    monkeypatch.delenv("RAZORPAY_WEBHOOK_SECRET", raising=False)
    api_key = _generate_key("razorpay-missing-signature@example.com")

    body = json.dumps(_razorpay_payload(api_key)).encode("utf-8")
    response = client.post(
        "/billing/razorpay-webhook",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 401


def test_razorpay_webhook_rejects_payload_without_api_key(monkeypatch):
    monkeypatch.delenv("RAZORPAY_WEBHOOK_SECRET", raising=False)

    body = json.dumps({"event": "payment.captured", "payload": {}}).encode("utf-8")
    response = client.post(
        "/billing/razorpay-webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _razorpay_signature(body),
        },
    )

    assert response.status_code == 400


# --- POST /billing/upi-request --------------------------------------------


def test_upi_request_stores_pending_request_and_admin_can_upgrade():
    api_key = _generate_key("upi-user@example.com")

    response = client.post(
        "/billing/upi-request",
        json={
            "api_key": api_key,
            "utr": "123456789012",
            "email": "upi-user@example.com",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "pending"
    assert data["utr"] == "123456789012"
    assert data["plan"] == "pro"
    assert data["request_id"].startswith("ur_")

    import db.key_store as ks

    stored = ks.get_upgrade_request(data["request_id"])
    assert stored is not None
    assert stored["api_key"] == api_key
    assert stored["utr"] == "123456789012"
    assert stored["email"] == "upi-user@example.com"
    assert stored["status"] == "pending"

    # The key is not upgraded until an admin verifies the UTR.
    usage = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert usage["plan"] == "free"

    admin_response = client.post(
        "/billing/webhook",
        json={"api_key": api_key, "plan": "pro"},
        headers={"X-Billing-Webhook-Secret": "dev_webhook_secret"},
    )
    assert admin_response.status_code == 200
    assert admin_response.json()["plan"] == "pro"

    usage_after = client.get("/keys/usage", headers={"X-API-Key": api_key}).json()
    assert usage_after["plan"] == "pro"
    assert usage_after["monthly_quota"] == 50000


def test_upi_request_rejects_unknown_api_key():
    response = client.post(
        "/billing/upi-request",
        json={
            "api_key": "gk_live_does_not_exist",
            "utr": "123456789012",
            "email": "unknown@example.com",
        },
    )

    assert response.status_code == 404


def test_upi_request_requires_12_digit_utr():
    api_key = _generate_key("bad-utr@example.com")

    response = client.post(
        "/billing/upi-request",
        json={
            "api_key": api_key,
            "utr": "12345",
            "email": "bad-utr@example.com",
        },
    )

    assert response.status_code == 422
