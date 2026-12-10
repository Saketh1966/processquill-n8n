"""End-to-end API pipeline test: generate -> mine -> conformance -> synthesize -> approve -> simulate."""

from pathlib import Path

from fastapi.testclient import TestClient

from processquill.api.app import create_app
from processquill.config import Settings


def test_full_e2e_processquill_pipeline(tmp_path: Path) -> None:
    app = create_app(Settings(db_path=tmp_path / "e2e.db", require_api_key=False))
    client = TestClient(app)

    assert client.get("/health").json()["status"] == "ok"

    gen = client.post("/logs/generate", json={"domain": "itsm", "num_cases": 80, "seed": 42}).json()
    ds_id = gen["dataset_id"]

    mining = client.post(f"/mine/{ds_id}").json()
    assert mining["total_cases"] == 80
    assert len(mining["dfg_edges"]) > 0

    conf = client.post(f"/conformance/{ds_id}").json()
    assert conf["total_cases"] == 80

    # Single-case conformance gate check
    gate_bad = client.post(
        "/conformance/evaluate-case",
        json={"domain": "o2c", "case_id": "O2C-BAD", "trace": ["Order Received", "Pick & Pack", "Ship Order"]},
    ).json()
    assert gate_bad["is_conformant"] is False
    assert "SKIPPED_CREDIT_CHECK" in gate_bad["deviation_codes"]

    syn = client.post("/workflows/synthesize", json={"dataset_id": ds_id}).json()
    assert syn["validation"]["is_valid"] is True
    wf_id = syn["workflow_id"]

    sim = client.post(
        "/simulate",
        json={"workflow_id": wf_id, "payload": {"case_id": "ITSM-1", "rework_count": 2}, "event_id": "e2e-1", "inject_transient_failures": 1},
    ).json()
    assert sim["status"] == "RECOVERED"
    assert sim["retries_executed"] == 1
