import os
import sqlite3
import secrets
from typing import Dict, Any, Optional

DB_PATH = os.getenv("SQLITE_DB_PATH", "keys.db")

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    if os.getenv("FIREBASE_CREDENTIALS_JSON"):
        # Firestore mode can be initialized here if needed
        pass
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
    if os.getenv("FIREBASE_CREDENTIALS_JSON"):
        # Firestore implementation placeholder / fallback
        raise NotImplementedError("Firestore storage not fully configured for this helper yet.")
    
    api_key = f"gk_live_{secrets.token_hex(16)}"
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
    if os.getenv("FIREBASE_CREDENTIALS_JSON"):
        return None
    
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM api_keys WHERE api_key = ?", (api_key,)).fetchone()
    conn.close()
    if not row:
        return None
    return dict(row)

def increment_usage(api_key: str) -> None:
    if os.getenv("FIREBASE_CREDENTIALS_JSON"):
        return
    
    conn = get_db_connection()
    conn.execute("UPDATE api_keys SET usage_count = usage_count + 1 WHERE api_key = ?", (api_key,))
    conn.commit()
    conn.close()
