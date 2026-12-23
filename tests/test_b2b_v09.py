from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def force_sqlite_backend(monkeypatch):
    monkeypatch.delenv("FIREBASE_CREDENTIALS_JSON", raising=False)
    import db.key_store as ks

    ks._firestore_client = None
    yield
    ks._firestore_client = None


def _valid_inquiry(**overrides):
    payload = {
        "company_name": "Acme Energy Pvt Ltd",
        "contact_email": "ops@acme-energy.example",
        "use_case": "White-label solar and battery calculator for our C&I customers.",
        "utr_reference": "123456789012",
    }
    payload.update(overrides)
    return payload


def test_b2b_inquiry_saves_to_local_sqlite_fallback():
    response = client.post("/b2b/inquiry", json=_valid_inquiry())
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "received"
    assert data["inquiry_id"].startswith("b2b_")
    assert data["company_name"] == "Acme Energy Pvt Ltd"
    assert data["contact_email"] == "ops@acme-energy.example"
    assert data["use_case"].startswith("White-label solar")
    assert data["utr_reference"] == "123456789012"
    assert "message" in data

    import db.key_store as ks

    stored = ks.get_b2b_inquiry(data["inquiry_id"])
    assert stored is not None
    assert stored["company_name"] == "Acme Energy Pvt Ltd"
    assert stored["contact_email"] == "ops@acme-energy.example"
    assert stored["use_case"].startswith("White-label solar")
    assert stored["utr_reference"] == "123456789012"
    assert stored["status"] == "received"


def test_b2b_inquiry_validation_errors():
    for payload in (
        _valid_inquiry(company_name=""),
        _valid_inquiry(contact_email="not-an-email"),
        _valid_inquiry(use_case=""),
        _valid_inquiry(utr_reference=""),
    ):
        response = client.post("/b2b/inquiry", json=payload)
        assert response.status_code == 422

    missing = client.post(
        "/b2b/inquiry",
        json={"company_name": "Only Name"},
    )
    assert missing.status_code == 422


def test_b2b_inquiry_writes_to_firestore_when_configured(monkeypatch):
    import db.key_store as ks

    fake_db = MagicMock()
    fake_doc = MagicMock()
    fake_collection = MagicMock()
    fake_db.collection.return_value = fake_collection
    fake_collection.document.return_value = fake_doc

    monkeypatch.setattr(ks, "get_firestore_client", lambda: fake_db)

    response = client.post("/b2b/inquiry", json=_valid_inquiry())
    assert response.status_code == 200
    data = response.json()

    fake_db.collection.assert_called_with("b2b_inquiries")
    fake_collection.document.assert_called_with(data["inquiry_id"])
    fake_doc.set.assert_called_once()
    stored_payload = fake_doc.set.call_args.args[0]
    assert stored_payload["company_name"] == "Acme Energy Pvt Ltd"
    assert stored_payload["contact_email"] == "ops@acme-energy.example"
    assert stored_payload["use_case"].startswith("White-label solar")
    assert stored_payload["utr_reference"] == "123456789012"
    assert stored_payload["status"] == "received"
    assert "created_at" in stored_payload

    # get_b2b_inquiry reads the same Firestore document shape.
    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = {
        "company_name": "Acme Energy Pvt Ltd",
        "contact_email": "ops@acme-energy.example",
        "use_case": "White-label solar and battery calculator for our C&I customers.",
        "utr_reference": "123456789012",
        "status": "received",
    }
    fake_doc.get.return_value = snapshot
    fetched = ks.get_b2b_inquiry(data["inquiry_id"])
    assert fetched["inquiry_id"] == data["inquiry_id"]
    assert fetched["status"] == "received"


def test_homepage_has_branded_upi_qr_pipeline_and_b2b_inquiry_form():
    body = client.get("/").text

    # Pro and B2B modals include dynamic QR containers and UPI URI builder.
    assert 'id="upi-qr"' in body
    assert 'id="b2b-qr"' in body
    assert "qrcode.min.js" in body
    assert "function buildUpiUri" in body
    assert "function renderUpiQr" in body
    assert "upi://pay?pa=" in body
    assert "pn=GridAPI" in body
    assert "cu=INR" in body
    assert "GridAPI-B2B-Order" in body
    assert "₹4,999" in body
    assert "₹35,000" in body
    assert "₹17,500" in body
    assert "₹95,000" in body
    assert "$59" in body
    assert "$450" in body
    assert "$1,150" in body

    # Custom B2B inquiry form is wired to POST /b2b/inquiry.
    assert 'id="b2b-form"' in body
    assert "/b2b/inquiry" in body
    for field in ("company_name", "contact_email", "use_case", "utr_reference"):
        assert field in body or field.replace("_", "-") in body
    assert "Send B2B Inquiry" in body

    # Branding and v0.9.2 badge stay intact.
    assert "GridAPI" in body
    assert "v0.9.2" in body
