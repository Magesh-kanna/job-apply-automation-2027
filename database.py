import sqlite3
import datetime
from typing import Set, Dict, Any, Optional

DB_FILE = "history.db"

def init_db(db_path: str = DB_FILE):
    """Initializes the SQLite database table for outreach history."""
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS outreach_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                profile_url TEXT,
                company TEXT,
                position TEXT,
                message_body TEXT,
                status TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_profile_url ON outreach_history(profile_url);
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_full_name ON outreach_history(full_name);
        """)
        conn.commit()


def get_contacted_identifiers(db_path: str = DB_FILE) -> Set[str]:
    """
    Returns a set of all URLs and full names that have already been contacted or attempted,
    excluding those with status 'FAILED'.
    """
    init_db(db_path)
    contacted = set()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT full_name, profile_url, status 
            FROM outreach_history 
            WHERE status IN ('SENT', 'SIMULATED_DRY_RUN', 'SKIPPED_EXISTING_MESSAGES')
        """)
        for name, url, status in cursor.fetchall():
            if url:
                contacted.add(url.strip().rstrip("/"))
            if name:
                contacted.add(name.strip().lower())
    return contacted


def record_outreach(
    connection: Dict[str, str],
    message: str,
    status: str,
    db_path: str = DB_FILE
):
    """Records an outreach attempt into the database."""
    init_db(db_path)
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO outreach_history (
                full_name, profile_url, company, position, message_body, status, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
        """, (
            connection.get("full_name", ""),
            connection.get("url", "").rstrip("/"),
            connection.get("company", ""),
            connection.get("position", ""),
            message,
            status
        ))
        conn.commit()


def get_today_sent_count(db_path: str = DB_FILE) -> int:
    """Returns how many messages were successfully sent today."""
    init_db(db_path)
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT COUNT(*) FROM outreach_history 
            WHERE status = 'SENT' 
            AND date(timestamp) = date('now')
        """)
        row = cursor.fetchone()
        return row[0] if row else 0

