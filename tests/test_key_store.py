import os
import json
from unittest.mock import MagicMock, patch
import pytest

@pytest.fixture(autouse=True)
def reset_firestore_client():
    import db.key_store as ks
    ks._firestore_client = None
    yield
    ks._firestore_client = None

def test_firestore_backend_helpers(monkeypatch):
    fake_creds = {
        "type": "service_account",
        "project_id": "test-project",
        "private_key_id": "123",
        "private_key": "-----BEGIN PRIVATE KEY-----\\nMIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQC3\\n-----END PRIVATE KEY-----\\n",
        "client_email": "test@test-project.iam.gserviceaccount.com"
    }
    monkeypatch.setenv("FIREBASE_CREDENTIALS_JSON", json.dumps(fake_creds))

    mock_db = MagicMock()
    mock_collection = MagicMock()
    mock_doc = MagicMock()

    mock_db.collection.return_value = mock_collection
    mock_collection.document.return_value = mock_doc

    # Mock document get for get_key_record and increment_usage
    mock_snapshot = MagicMock()
    mock_snapshot.exists = True
    mock_snapshot.to_dict.return_value = {
        "email": "firestore_user@example.com",
        "monthly_quota": 500,
        "usage_count": 2,
        "created_at": "2026-06-01T00:00:00+00:00"
    }
    mock_doc.get.return_value = mock_snapshot

    with patch("firebase_admin.initialize_app") as mock_init_app, \
         patch("firebase_admin.credentials.Certificate") as mock_cert, \
         patch("firebase_admin.firestore.client", return_value=mock_db):

        import db.key_store as ks
        # Force initialization
        ks.init_db()

        # Test create_api_key
        res = ks.create_api_key("new_fs@example.com", monthly_quota=1000)
        assert res["email"] == "new_fs@example.com"
        assert res["monthly_quota"] == 1000
        assert res["usage_count"] == 0
        assert res["api_key"].startswith("gk_live_")
        mock_doc.set.assert_called_once()

        # Test get_key_record
        record = ks.get_key_record(res["api_key"])
        assert record is not None
        assert record["email"] == "firestore_user@example.com"
        assert record["usage_count"] == 2

        # Test increment_usage (atomic +1 field transform)
        from firebase_admin import firestore as fb_firestore
        ks.increment_usage(res["api_key"])
        mock_doc.update.assert_called_once_with({"usage_count": fb_firestore.Increment(1)})

        # Test get_usage helper
        usage = ks.get_usage(res["api_key"])
        assert usage is not None
        assert usage["usage_count"] == 2

def test_sqlite_fallback():
    if "FIREBASE_CREDENTIALS_JSON" in os.environ:
        del os.environ["FIREBASE_CREDENTIALS_JSON"]
    
    import db.key_store as ks
    ks.init_db()

    res = ks.create_api_key("sqlite_user@example.com", monthly_quota=300)
    assert res["email"] == "sqlite_user@example.com"
    assert res["plan"] == "free"
    assert res["monthly_quota"] == 300
    assert res["usage_count"] == 0

    record = ks.get_key_record(res["api_key"])
    assert record is not None
    assert record["email"] == "sqlite_user@example.com"
    assert record["usage_count"] == 0

    ks.increment_usage(res["api_key"])
    record2 = ks.get_key_record(res["api_key"])
    assert record2["usage_count"] == 1

    usage = ks.get_usage(res["api_key"])
    assert usage["usage_count"] == 1


def test_sqlite_upgrade_key_plan(monkeypatch):
    monkeypatch.delenv("FIREBASE_CREDENTIALS_JSON", raising=False)

    import db.key_store as ks
    ks.init_db()

    res = ks.create_api_key("sqlite_upgrade_user@example.com", plan="free")
    assert res["plan"] == "free"
    assert res["monthly_quota"] == 1000

    upgraded = ks.upgrade_key_plan(res["api_key"], plan="pro")
    assert upgraded is not None
    assert upgraded["plan"] == "pro"
    assert upgraded["monthly_quota"] == 50000

    record = ks.get_key_record(res["api_key"])
    assert record["plan"] == "pro"
    assert record["monthly_quota"] == 50000

    assert ks.upgrade_key_plan("gk_live_missing", plan="pro") is None
