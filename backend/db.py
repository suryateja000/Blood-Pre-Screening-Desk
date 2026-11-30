"""SQLite database initialization and connection helpers."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

DB_PATH = Path(os.getenv("DB_PATH", Path(__file__).resolve().parent / "blood_desk.db"))


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def mask_phone(phone: str | None) -> str:
    if not phone:
        return "Walk-in (N/A)"
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) >= 4:
        return f"{digits[:2]}XXXXXX{digits[-2:]}"
    return "XXXXXXXX"


def init_db(conn: sqlite3.Connection | None = None) -> None:
    close_after = conn is None
    if conn is None:
        conn = get_connection()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS donors (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            gender TEXT NOT NULL,
            blood_group TEXT NOT NULL,
            age INTEGER NOT NULL,
            weight_kg REAL NOT NULL,
            preferred_language TEXT NOT NULL,
            is_first_time INTEGER NOT NULL DEFAULT 0,
            city TEXT NOT NULL DEFAULT 'Visakhapatnam',
            city_status TEXT NOT NULL DEFAULT 'IN_CITY',
            last_wb_date TEXT,
            last_sdp_date TEXT,
            sdp_count_last_7_days INTEGER NOT NULL DEFAULT 0,
            last_nsaid_at TEXT,
            wb_lock_date TEXT,
            sdp_lock_date TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS donor_private (
            donor_id TEXT PRIMARY KEY,
            phone_number TEXT NOT NULL,
            FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS screenings (
            id TEXT PRIMARY KEY,
            donor_id TEXT,
            donor_name TEXT NOT NULL,
            component TEXT NOT NULL,
            language TEXT NOT NULL,
            status TEXT NOT NULL,
            failed_rule TEXT,
            outcome_reason TEXT,
            answers_json TEXT NOT NULL,
            checklist_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS registry_log (
            id TEXT PRIMARY KEY,
            donor_id TEXT,
            donor_name TEXT NOT NULL,
            field_name TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            note TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'Self-reported',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_log (
            id TEXT PRIMARY KEY,
            action TEXT NOT NULL,
            donor_id TEXT,
            actor TEXT NOT NULL,
            reason TEXT,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    if close_after:
        conn.close()
