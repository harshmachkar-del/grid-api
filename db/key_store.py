import os
import sqlite3
import secrets
import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional

DB_PATH = os.getenv("SQLITE_DB_PATH", "keys.db")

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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
        conn.close()

init_db()

def create_api_key(email: str, monthly_quota: int = 1000) -> Dict[str, Any]:
    api_key = f"gk_live_{secrets.token_hex(16)}"
    db = get_firestore_client()
    
    if db is not None:
        created_at = datetime.now(timezone.utc).isoformat()
        doc_ref = db.collection("api_keys").document(api_key)
        doc_ref.set({
            "email": email,
            "monthly_quota": monthly_quota,
            "usage_count": 0,
            "created_at": created_at
        })
        return {
            "api_key": api_key,
            "email": email,
            "usage_count": 0,
            "monthly_quota": monthly_quota,
            "created_at": created_at
        }
    
    conn = get_db_connection()
    conn.execute(
        "INSERT INTO api_keys (api_key, email, usage_count, monthly_quota) VALUES (?, ?, 0, ?)",
        (api_key, email, monthly_quota)
    )
    conn.commit()
    conn.close()
    return {
        "api_key": api_key,
        "email": email,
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
        return data
    
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM api_keys WHERE api_key = ?", (api_key,)).fetchone()
    conn.close()
    if not row:
        return None
    return dict(row)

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
