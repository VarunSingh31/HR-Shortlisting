from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from utils.parsers import mask_pii


_LOCK = threading.Lock()
_LOG_DIR = Path(os.getenv("OUTPUT_DIR", "./output")) / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
_DB_PATH = _LOG_DIR / "audit.db"
_JSONL_PATH = _LOG_DIR / "audit_log.jsonl"


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("hr-shortlist")


def _init_db() -> None:
    with sqlite3.connect(_DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                event_type TEXT NOT NULL,
                run_id TEXT,
                candidate_id TEXT,
                payload_json TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS hr_overrides (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                run_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                original_score REAL,
                override_score REAL,
                reason TEXT,
                user TEXT
            )
            """
        )
        conn.commit()


_init_db()


def _mask_payload(payload: Any) -> Any:
    if isinstance(payload, str):
        return mask_pii(payload)
    if isinstance(payload, dict):
        return {k: _mask_payload(v) for k, v in payload.items()}
    if isinstance(payload, list):
        return [_mask_payload(v) for v in payload]
    return payload


def log_event(
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
    candidate_id: str | None = None,
) -> None:
    ts = datetime.utcnow().isoformat() + "Z"
    safe_payload = _mask_payload(payload or {})
    record = {
        "ts": ts,
        "event_type": event_type,
        "run_id": run_id,
        "candidate_id": candidate_id,
        "payload": safe_payload,
    }
    with _LOCK:
        try:
            with sqlite3.connect(_DB_PATH) as conn:
                conn.execute(
                    "INSERT INTO audit_events (ts, event_type, run_id, candidate_id, payload_json) VALUES (?, ?, ?, ?, ?)",
                    (ts, event_type, run_id, candidate_id, json.dumps(safe_payload)),
                )
                conn.commit()
        except sqlite3.Error as e:
            logger.warning("audit_db_write_failed: %s", e)
        try:
            with _JSONL_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError as e:
            logger.warning("audit_jsonl_write_failed: %s", e)
    logger.info("%s | run=%s | cand=%s", event_type, run_id, candidate_id)


def log_hr_override(
    *,
    run_id: str,
    candidate_id: str,
    original_score: float | None,
    override_score: float | None,
    reason: str,
    user: str = "anonymous",
) -> None:
    ts = datetime.utcnow().isoformat() + "Z"
    safe_reason = mask_pii(reason or "")
    with _LOCK:
        try:
            with sqlite3.connect(_DB_PATH) as conn:
                conn.execute(
                    """INSERT INTO hr_overrides
                       (ts, run_id, candidate_id, original_score, override_score, reason, user)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (ts, run_id, candidate_id, original_score, override_score, safe_reason, user),
                )
                conn.commit()
        except sqlite3.Error as e:
            logger.warning("override_db_write_failed: %s", e)
    log_event(
        "hr_override",
        {
            "original_score": original_score,
            "override_score": override_score,
            "reason": safe_reason,
            "user": user,
        },
        run_id=run_id,
        candidate_id=candidate_id,
    )


def list_overrides(run_id: str | None = None) -> list[dict[str, Any]]:
    with sqlite3.connect(_DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if run_id:
            rows = conn.execute(
                "SELECT * FROM hr_overrides WHERE run_id = ? ORDER BY ts DESC", (run_id,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM hr_overrides ORDER BY ts DESC LIMIT 200").fetchall()
    return [dict(r) for r in rows]
