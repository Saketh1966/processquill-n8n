"""Tests for n8n workflow synthesis and strict schema/DAG/security validation."""

import json
from pathlib import Path

from processquill.data_gen import generate_synthetic_event_log
from processquill.mining.conformance import run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.mining.opportunities import identify_automation_opportunities
from processquill.models import AutomationOpportunity, ProcessDomain
from processquill.n8n.synthesizer import synthesize_n8n_workflow
from processquill.n8n.validator import validate_n8n_workflow


def test_synthesized_workflows_pass_strict_validation() -> None:
    ds = generate_synthetic_event_log(ProcessDomain.O2C, num_cases=100, seed=42)
    mining = run_process_discovery(ds.dataset_id, ProcessDomain.O2C, ds.events)
    conf = run_conformance_check(ds.dataset_id, ProcessDomain.O2C, ds.events)
    opps = identify_automation_opportunities(mining, conf)

    for pattern in ["BOTTLENECK_AUTO_APPROVAL", "REWORK_SMART_ROUTING", "CONFORMANCE_PREFLIGHT_GATE"]:
        opp = next(
            (o for o in opps if o.pattern_type == pattern),
            AutomationOpportunity(
                opportunity_id=f"OPP-{pattern}",
                title=f"Test {pattern}",
                pattern_type=pattern,
                target_activity="Credit Check",
                severity="HIGH",
                impact_score=80.0,
                estimated_minutes_saved_per_case=25.0,
                affected_cases=50,
                recommended_n8n_pattern="Webhook -> Logic",
                rationale="Test rationale",
            ),
        )
        wf = synthesize_n8n_workflow(ProcessDomain.O2C, opp)
        report = validate_n8n_workflow(wf)
        assert report.is_valid, f"Pattern {pattern} invalid: {report.issues}"
        assert report.score == 100.0


def test_validator_rejects_dangling_edges_cycles_secrets_and_missing_retries() -> None:
    # 1. Hardcoded secret & missing retry
    bad_secret = {
        "name": "Bad Secret Workflow",
        "nodes": [
            {"id": "1", "name": "Hook", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 0], "parameters": {"path": "test"}},
            {"id": "2", "name": "API", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4, "position": [200, 0], "parameters": {"url": "https://example.com", "token": "sk-abcdefghijklmnopqrstuvwxyz1234"}},
        ],
        "connections": {"Hook": {"main": [[{"node": "API", "type": "main", "index": 0}]]}},
        "settings": {"executionOrder": "v1"},
        "versionId": "v1",
    }
    rep = validate_n8n_workflow(bad_secret)
    codes = {i.code for i in rep.issues}
    assert not rep.is_valid
    assert "HARDCODED_SECRET_DETECTED" in codes
    assert "MISSING_RETRY_POLICY" in codes

    # 2. Cycle & orphan node
    bad_cycle = {
        "name": "Cycle Workflow",
        "nodes": [
            {"id": "1", "name": "Hook", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 0], "parameters": {"path": "test"}},
            {"id": "2", "name": "StepA", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [200, 0], "parameters": {"jsCode": "return $input.all();"}},
            {"id": "3", "name": "Orphan", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [400, 0], "parameters": {"jsCode": "return $input.all();"}},
        ],
        "connections": {
            "Hook": {"main": [[{"node": "StepA", "type": "main", "index": 0}]]},
            "StepA": {"main": [[{"node": "StepA", "type": "main", "index": 0}]]},
        },
        "settings": {"executionOrder": "v1"},
        "versionId": "v1",
    }
    rep_cycle = validate_n8n_workflow(bad_cycle)
    cycle_codes = {i.code for i in rep_cycle.issues}
    assert "UNBOUNDED_WORKFLOW_CYCLE" in cycle_codes
    assert "UNREACHABLE_ORPHAN_NODE" in cycle_codes


def test_static_automation_workflow_files_are_valid() -> None:
    wf_dir = Path("automation/workflows")
    files = list(wf_dir.glob("*.json"))
    assert len(files) >= 2
    for fp in files:
        data = json.loads(fp.read_text(encoding="utf-8"))
        rep = validate_n8n_workflow(data)
        assert rep.is_valid, f"{fp.name} failed validation: {rep.issues}"
