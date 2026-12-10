"""Tests for local n8n DAG execution simulator: retries, idempotency, and DLQ recovery."""

from processquill.models import AutomationOpportunity, ProcessDomain
from processquill.n8n.simulator import LocalN8nSimulator
from processquill.n8n.synthesizer import synthesize_n8n_workflow


def _sample_workflow():
    opp = AutomationOpportunity(
        opportunity_id="OPP-SIM-1",
        title="Auto Approve Credit Check",
        pattern_type="BOTTLENECK_AUTO_APPROVAL",
        target_activity="Credit Check",
        severity="HIGH",
        impact_score=85.0,
        estimated_minutes_saved_per_case=40.0,
        affected_cases=80,
        recommended_n8n_pattern="Webhook -> Risk -> Approve",
        rationale="Test",
    )
    return synthesize_n8n_workflow(ProcessDomain.O2C, opp)


def test_simulator_recovers_from_transient_failures_within_retry_budget() -> None:
    wf = _sample_workflow()
    sim = LocalN8nSimulator()
    res = sim.execute(
        wf,
        workflow_id="wf-sim",
        payload={"case_id": "O2C-101", "case_value_usd": 1200},
        event_id="evt-retry-1",
        inject_transient_failures=2,
    )
    assert res.status == "RECOVERED"
    assert res.retries_executed == 2
    assert not res.dlq_triggered


def test_simulator_blocks_duplicate_webhook_event() -> None:
    wf = _sample_workflow()
    sim = LocalN8nSimulator()
    first = sim.execute(wf, "wf-sim", {"case_id": "O2C-102"}, event_id="evt-dup-1")
    second = sim.execute(wf, "wf-sim", {"case_id": "O2C-102"}, event_id="evt-dup-1")
    assert first.status == "COMPLETED"
    assert second.status == "DUPLICATE_SKIPPED"
    assert second.deduplicated is True


def test_simulator_routes_fatal_error_to_dlq() -> None:
    wf = _sample_workflow()
    sim = LocalN8nSimulator()
    res = sim.execute(
        wf,
        workflow_id="wf-sim",
        payload={"case_id": "O2C-103"},
        event_id="evt-fatal-1",
        inject_fatal_error=True,
    )
    assert res.status == "FAILED_TO_DLQ"
    assert res.dlq_triggered is True
