import os
import sqlite3
import secrets
import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional

DB_PATH = os.getenv("SQLITE_DB_PATH", "keys.db")

# Monthly call quotas for each self-serve plan tier.
PLAN_QUOTAS = {
    "free": 1000,
    "pro": 50000,
}

_firestore_client = None

def get_firestore_client():
    global _firestore_client
    if _firestore_client is not None:
        return _firestore_client
    
    cred_json_str = os.getenv("FIREBASE_CREDENTIALS_JSON")
    if not cred_json_str:
        return None
    
    import firebase_admin
    from firebase_admin import credentials, firestore
    
    cred_dict = json.loads(cred_json_str)
    if "private_key" in cred_dict:
        cred_dict["private_key"] = cred_dict["private_key"].replace("\\n", "\n")
    
    if not firebase_admin._apps:
        cred = credentials.Certificate(cred_dict)
        firebase_admin.initialize_app(cred)
    
    _firestore_client = firestore.client()
    return _firestore_client

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    if os.getenv("FIREBASE_CREDENTIALS_JSON"):
        # Initialize firestore client connection if needed
        get_firestore_client()
    else:
        conn = get_db_connection()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_keys (
                api_key TEXT PRIMARY KEY,
                email TEXT NOT NULL,
                usage_count INTEGER DEFAULT 0,
                monthly_quota INTEGER DEFAULT 1000,
                plan TEXT DEFAULT 'free',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS upgrade_requests (
                id TEXT PRIMARY KEY,
                api_key TEXT NOT NULL,
                utr TEXT NOT NULL,
                email TEXT NOT NULL,
                plan TEXT DEFAULT 'pro',
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS b2b_inquiries (
                id TEXT PRIMARY KEY,
                company_name TEXT NOT NULL,
                contact_email TEXT NOT NULL,
                use_case TEXT NOT NULL,
                utr_reference TEXT NOT NULL,
                status TEXT DEFAULT 'received',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migrate databases created before plan tiers existed.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(api_keys)").fetchall()}
        if "plan" not in columns:
            conn.execute("ALTER TABLE api_keys ADD COLUMN plan TEXT DEFAULT 'free'")
        conn.commit()
        conn.close()

init_db()

def _resolve_plan_quota(plan: str, monthly_quota: Optional[int] = None) -> int:
    if plan not in PLAN_QUOTAS:
        raise ValueError(f"Unknown plan '{plan}'. Valid plans: {', '.join(PLAN_QUOTAS)}.")
    return PLAN_QUOTAS[plan] if monthly_quota is None else monthly_quota


def create_api_key(
    email: str,
    monthly_quota: Optional[int] = None,
    plan: str = "free"
) -> Dict[str, Any]:
    monthly_quota = _resolve_plan_quota(plan, monthly_quota)
    api_key = f"gk_live_{secrets.token_hex(16)}"
    db = get_firestore_client()
    
    if db is not None:
        created_at = datetime.now(timezone.utc).isoformat()
        doc_ref = db.collection("api_keys").document(api_key)
        doc_ref.set({
            "email": email,
            "plan": plan,
            "monthly_quota": monthly_quota,
            "usage_count": 0,
            "created_at": created_at
        })
        return {
            "api_key": api_key,
            "email": email,
            "plan": plan,
            "usage_count": 0,
            "monthly_quota": monthly_quota,
            "created_at": created_at
        }
    
    conn = get_db_connection()
    conn.execute(
        "INSERT INTO api_keys (api_key, email, usage_count, monthly_quota, plan) VALUES (?, ?, 0, ?, ?)",
        (api_key, email, monthly_quota, plan)
    )
    conn.commit()
    conn.close()
    return {
        "api_key": api_key,
        "email": email,
        "plan": plan,
        "usage_count": 0,
        "monthly_quota": monthly_quota
    }

def get_key_record(api_key: str) -> Optional[Dict[str, Any]]:
    db = get_firestore_client()
    if db is not None:
        doc_ref = db.collection("api_keys").document(api_key)
        doc = doc_ref.get()
        if not doc.exists:
            return None
        data = doc.to_dict()
        data["api_key"] = api_key
        data.setdefault("plan", "free")
        return data
    
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM api_keys WHERE api_key = ?", (api_key,)).fetchone()
    conn.close()
    if not row:
        return None
    record = dict(row)
    record.setdefault("plan", "free")
    return record

def increment_usage(api_key: str) -> None:
    db = get_firestore_client()
    if db is not None:
        from firebase_admin import firestore

        doc_ref = db.collection("api_keys").document(api_key)
        if not doc_ref.get().exists:
            return
        # Atomic field transform: guarantees +1 even under concurrent requests,
        # unlike a read-modify-write which can lose updates.
        doc_ref.update({"usage_count": firestore.Increment(1)})
        return
    
    conn = get_db_connection()
    conn.execute("UPDATE api_keys SET usage_count = usage_count + 1 WHERE api_key = ?", (api_key,))
    conn.commit()
    conn.close()

def get_usage(api_key: str) -> Optional[Dict[str, Any]]:
    return get_key_record(api_key)


def upgrade_key_plan(api_key: str, plan: str = "pro") -> Optional[Dict[str, Any]]:
    """Update an API key's plan and monthly quota in Firestore or SQLite.

    Returns the updated record, or None when the key does not exist.
    """
    monthly_quota = _resolve_plan_quota(plan)

    db = get_firestore_client()
    if db is not None:
        doc_ref = db.collection("api_keys").document(api_key)
        snapshot = doc_ref.get()
        if not snapshot.exists:
            return None
        doc_ref.update({"plan": plan, "monthly_quota": monthly_quota})
        data = snapshot.to_dict()
        data["api_key"] = api_key
        data["plan"] = plan
        data["monthly_quota"] = monthly_quota
        return data

    conn = get_db_connection()
    row = conn.execute("SELECT * FROM api_keys WHERE api_key = ?", (api_key,)).fetchone()
    if not row:
        conn.close()
        return None
    conn.execute(
        "UPDATE api_keys SET plan = ?, monthly_quota = ? WHERE api_key = ?",
        (plan, monthly_quota, api_key)
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM api_keys WHERE api_key = ?", (api_key,)).fetchone()
    conn.close()
    return dict(updated) if updated else None


def create_upgrade_request(
    api_key: str,
    utr: str,
    email: str,
    plan: str = "pro"
) -> Dict[str, Any]:
    """Store a manual UPI upgrade request for admin verification.

    Requests are written to the ``upgrade_requests`` Firestore collection when
    Firebase is configured, and to the local SQLite database otherwise.
    """
    request_id = f"ur_{secrets.token_hex(8)}"
    created_at = datetime.now(timezone.utc).isoformat()
    record = {
        "request_id": request_id,
        "api_key": api_key,
        "utr": utr,
        "email": email,
        "plan": plan,
        "status": "pending",
        "created_at": created_at,
    }

    db = get_firestore_client()
    if db is not None:
        db.collection("upgrade_requests").document(request_id).set({
            "api_key": api_key,
            "utr": utr,
            "email": email,
            "plan": plan,
            "status": "pending",
            "created_at": created_at,
        })
        return record

    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO upgrade_requests (id, api_key, utr, email, plan, status, created_at)
        VALUES (?, ?, ?, ?, ?, 'pending', ?)
        """,
        (request_id, api_key, utr, email, plan, created_at)
    )
    conn.commit()
    conn.close()
    return record


def get_upgrade_request(request_id: str) -> Optional[Dict[str, Any]]:
    """Return a stored upgrade request, or None when it does not exist."""
    db = get_firestore_client()
    if db is not None:
        doc = db.collection("upgrade_requests").document(request_id).get()
        if not doc.exists:
            return None
        data = doc.to_dict()
        data["request_id"] = request_id
        return data

    conn = get_db_connection()
    row = conn.execute(
        "SELECT * FROM upgrade_requests WHERE id = ?", (request_id,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    record = dict(row)
    record["request_id"] = record.pop("id")
    return record


def create_b2b_inquiry(
    company_name: str,
    contact_email: str,
    use_case: str,
    utr_reference: str,
) -> Dict[str, Any]:
    """Store a Custom B2B Integration inquiry for sales follow-up.

    Uses the ``b2b_inquiries`` Firestore collection when Firebase is configured
    and falls back to the local SQLite database otherwise.
    """
    inquiry_id = f"b2b_{secrets.token_hex(8)}"
    created_at = datetime.now(timezone.utc).isoformat()
    record = {
        "inquiry_id": inquiry_id,
        "company_name": company_name,
        "contact_email": contact_email,
        "use_case": use_case,
        "utr_reference": utr_reference,
        "status": "received",
        "created_at": created_at,
    }

    db = get_firestore_client()
    if db is not None:
        db.collection("b2b_inquiries").document(inquiry_id).set({
            "company_name": company_name,
            "contact_email": contact_email,
            "use_case": use_case,
            "utr_reference": utr_reference,
            "status": "received",
            "created_at": created_at,
        })
        return record

    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO b2b_inquiries (id, company_name, contact_email, use_case, utr_reference, status, created_at)
        VALUES (?, ?, ?, ?, ?, 'received', ?)
        """,
        (
            inquiry_id,
            company_name,
            contact_email,
            use_case,
            utr_reference,
            created_at,
        ),
    )
    conn.commit()
    conn.close()
    return record


def get_b2b_inquiry(inquiry_id: str) -> Optional[Dict[str, Any]]:
    """Return a stored B2B inquiry, or None when it does not exist."""
    db = get_firestore_client()
    if db is not None:
        doc = db.collection("b2b_inquiries").document(inquiry_id).get()
        if not doc.exists:
            return None
        data = doc.to_dict()
        data["inquiry_id"] = inquiry_id
        return data

    conn = get_db_connection()
    row = conn.execute(
        "SELECT * FROM b2b_inquiries WHERE id = ?", (inquiry_id,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    record = dict(row)
    record["inquiry_id"] = record.pop("id")
    return record
