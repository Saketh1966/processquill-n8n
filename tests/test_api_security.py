"""Integration and security tests for FastAPI endpoints, API key gate, HITL, and audit chain."""

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from processquill.api.app import create_app
from processquill.config import Settings


def test_api_key_authentication_and_audit_redaction(tmp_path: Path) -> None:
    db_file = tmp_path / "sec.db"
    settings = Settings(
        db_path=db_file,
        require_api_key=True,
        api_key="test-secret-api-key-999",
    )
    app = create_app(settings)
    client = TestClient(app)

    # Unauthorized without key
    r_unauth = client.post("/logs/generate", json={"domain": "o2c", "num_cases": 30, "seed": 42})
    assert r_unauth.status_code == 401

    # Authorized with key
    headers = {"X-API-Key": "test-secret-api-key-999"}
    r_gen = client.post("/logs/generate", json={"domain": "o2c", "num_cases": 30, "seed": 42}, headers=headers)
    assert r_gen.status_code == 200
    ds_id = r_gen.json()["dataset_id"]

    # Synthesize & test HITL approval with secret redaction
    r_syn = client.post("/workflows/synthesize", json={"dataset_id": ds_id}, headers=headers)
    assert r_syn.status_code == 200
    wf_id = r_syn.json()["workflow_id"]

    r_app = client.post(
        f"/workflows/{wf_id}/approval",
        json={"reviewer": "sec_lead", "decision": "APPROVE", "notes": "Approved; never store sk-secret1234567890abcdef"},
        headers=headers,
    )
    assert r_app.status_code == 200

    # Verify audit redaction & hash chain integrity
    events = client.get("/audit/events").json()
    assert any("[REDACTED]" in e["details_json"] for e in events)
    assert all("sk-secret1234567890abcdef" not in e["details_json"] for e in events)
    assert client.get("/audit/verify").json()["valid"] is True

    # Tamper with SQLite audit row directly and ensure verify_audit detects tampering
    with sqlite3.connect(db_file) as conn:
        conn.execute("UPDATE audit_events SET status = 'TAMPERED' WHERE seq = 1")
    verify_after = client.get("/audit/verify").json()
    assert verify_after["valid"] is False
    assert verify_after["broken_seq"] == 1
