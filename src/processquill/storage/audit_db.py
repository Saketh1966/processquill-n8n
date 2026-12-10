"""SQLite repository for datasets, synthesized workflows, HITL approvals, and SHA-256 hash-chained audit logs."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from processquill.models import (
    AuditEventRecord,
    EventRecord,
    N8nWorkflow,
    ProcessDomain,
    ValidationReport,
)

REDACT_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{12,}"),
    re.compile(r"gh[opsu]_[A-Za-z0-9]{12,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-_\.]{12,}"),
    re.compile(r"(?i)(api_key|password|secret)\s*[:=]\s*['\"]?[^'\"\s,}]{4,}['\"]?"),
]


def redact_sensitive_text(text: str) -> str:
    """Mask secrets or tokens before persisting audit payloads."""
    out = text
    for pat in REDACT_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


class ProcessQuillStore:
    """Thread-safe SQLite store with tamper-evident SHA-256 hash-chained audit logging."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS datasets (
                    dataset_id TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    event_count INTEGER NOT NULL,
                    events_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    approval_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
                    reviewer TEXT,
                    review_notes TEXT,
                    validation_score REAL NOT NULL,
                    is_valid INTEGER NOT NULL,
                    workflow_json TEXT NOT NULL,
                    validation_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    record_hash TEXT NOT NULL
                );
                """
            )

    def save_dataset(self, dataset_id: str, domain: ProcessDomain, events: list[EventRecord]) -> None:
        now = datetime.now(UTC).isoformat()
        payload = json.dumps([e.model_dump(mode="json") for e in events])
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO datasets (dataset_id, domain, event_count, events_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(dataset_id) DO UPDATE SET
                    domain=excluded.domain,
                    event_count=excluded.event_count,
                    events_json=excluded.events_json,
                    created_at=excluded.created_at
                """,
                (dataset_id, domain.value, len(events), payload, now),
            )

    def get_dataset(self, dataset_id: str) -> tuple[ProcessDomain, list[EventRecord]] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT domain, events_json FROM datasets WHERE dataset_id = ?",
                (dataset_id,),
            ).fetchone()
        if not row:
            return None
        domain = ProcessDomain(row["domain"])
        events = [EventRecord.model_validate(item) for item in json.loads(row["events_json"])]
        return domain, events

    def list_datasets(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT dataset_id, domain, event_count, created_at FROM datasets ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def save_workflow(
        self,
        workflow_id: str,
        domain: ProcessDomain,
        workflow: N8nWorkflow,
        validation: ValidationReport,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflows (
                    workflow_id, name, domain, approval_status, validation_score,
                    is_valid, workflow_json, validation_json, created_at, updated_at
                )
                VALUES (?, ?, ?, 'PENDING_REVIEW', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    name=excluded.name,
                    validation_score=excluded.validation_score,
                    is_valid=excluded.is_valid,
                    workflow_json=excluded.workflow_json,
                    validation_json=excluded.validation_json,
                    updated_at=excluded.updated_at
                """,
                (
                    workflow_id,
                    workflow.name,
                    domain.value,
                    validation.score,
                    1 if validation.is_valid else 0,
                    workflow.model_dump_json(),
                    validation.model_dump_json(),
                    now,
                    now,
                ),
            )

    def get_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workflows WHERE workflow_id = ?",
                (workflow_id,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["workflow"] = N8nWorkflow.model_validate_json(d.pop("workflow_json"))
        d["validation"] = ValidationReport.model_validate_json(d.pop("validation_json"))
        d["is_valid"] = bool(d["is_valid"])
        return d

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT workflow_id, name, domain, approval_status, reviewer,
                       validation_score, is_valid, created_at, updated_at
                FROM workflows ORDER BY updated_at DESC
                """
            ).fetchall()
        return [dict(r) | {"is_valid": bool(r["is_valid"])} for r in rows]

    def update_workflow_approval(
        self,
        workflow_id: str,
        decision: str,
        reviewer: str,
        notes: str,
    ) -> bool:
        status = "APPROVED" if decision == "APPROVE" else "REJECTED"
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE workflows
                SET approval_status = ?, reviewer = ?, review_notes = ?, updated_at = ?
                WHERE workflow_id = ?
                """,
                (status, reviewer, redact_sensitive_text(notes), now, workflow_id),
            )
            return cur.rowcount > 0

    def append_audit(
        self,
        actor: str,
        action: str,
        resource_id: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> AuditEventRecord:
        ts = datetime.now(UTC).isoformat()
        clean_details = redact_sensitive_text(json.dumps(details or {}, sort_keys=True))
        with self._connect() as conn:
            last = conn.execute(
                "SELECT record_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = last["record_hash"] if last else ("0" * 64)
            canonical = f"{ts}|{actor}|{action}|{resource_id}|{status}|{clean_details}|{prev_hash}"
            rec_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            cur = conn.execute(
                """
                INSERT INTO audit_events (timestamp, actor, action, resource_id, status, details_json, prev_hash, record_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, actor, action, resource_id, status, clean_details, prev_hash, rec_hash),
            )
            seq = int(cur.lastrowid)
        return AuditEventRecord(
            seq=seq,
            timestamp=ts,
            actor=actor,
            action=action,
            resource_id=resource_id,
            status=status,
            details_json=clean_details,
            prev_hash=prev_hash,
            record_hash=rec_hash,
        )

    def list_audit_events(self, limit: int = 100) -> list[AuditEventRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY seq DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [AuditEventRecord(**dict(r)) for r in rows]

    def verify_audit_chain(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM audit_events ORDER BY seq ASC").fetchall()
        expected_prev = "0" * 64
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return {"valid": False, "checked_records": len(rows), "broken_seq": row["seq"]}
            canonical = (
                f"{row['timestamp']}|{row['actor']}|{row['action']}|"
                f"{row['resource_id']}|{row['status']}|{row['details_json']}|{row['prev_hash']}"
            )
            recomputed = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if recomputed != row["record_hash"]:
                return {"valid": False, "checked_records": len(rows), "broken_seq": row["seq"]}
            expected_prev = row["record_hash"]
        return {"valid": True, "checked_records": len(rows), "broken_seq": None}
