"""FastAPI REST API for ProcessQuill process mining, conformance gates, and n8n workflows."""

from __future__ import annotations

import hmac
import uuid
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status

from processquill import __version__
from processquill.config import Settings, get_settings
from processquill.data_gen import DOMAIN_NORMATIVE_TRACES, generate_synthetic_event_log
from processquill.mining.conformance import _classify_deviations, run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.mining.opportunities import identify_automation_opportunities
from processquill.models import (
    ApprovalDecisionRequest,
    AutomationOpportunity,
    ConformanceReport,
    GenerateDatasetRequest,
    IngestLogRequest,
    MiningReport,
    ProcessDomain,
    SimulationRequest,
    SimulationRunResult,
    SynthesizeWorkflowRequest,
    ValidationReport,
)
from processquill.n8n.simulator import LocalN8nSimulator
from processquill.n8n.synthesizer import synthesize_n8n_workflow
from processquill.n8n.validator import validate_n8n_workflow
from processquill.storage.audit_db import ProcessQuillStore


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    store = ProcessQuillStore(cfg.db_path)
    simulator = LocalN8nSimulator()

    app = FastAPI(
        title="ProcessQuill API",
        version=__version__,
        description="Intelligent Process Mining, Conformance Checking, and Validated n8n Workflow Synthesis.",
    )
    app.state.store = store
    app.state.simulator = simulator
    app.state.settings = cfg

    def verify_api_key(x_api_key: str | None = Header(default=None)) -> str:
        if not cfg.require_api_key:
            return "local-dev"
        if not x_api_key or not hmac.compare_digest(x_api_key, cfg.api_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing X-API-Key header.",
            )
        return "authenticated-client"

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "simulate_only": cfg.simulate_only,
            "datasets": len(store.list_datasets()),
            "workflows": len(store.list_workflows()),
        }

    @app.post("/logs/generate")
    def generate_logs(
        req: GenerateDatasetRequest,
        actor: str = Depends(verify_api_key),
    ) -> dict[str, Any]:
        ds = generate_synthetic_event_log(
            domain=req.domain,
            num_cases=req.num_cases,
            seed=req.seed,
            deviation_rate=req.deviation_rate,
            bottleneck_rate=req.bottleneck_rate,
        )
        store.save_dataset(ds.dataset_id, ds.domain, ds.events)
        store.append_audit(
            actor=actor,
            action="GENERATE_SYNTHETIC_LOG",
            resource_id=ds.dataset_id,
            status="SUCCESS",
            details={"domain": ds.domain.value, "cases": req.num_cases, "events": len(ds.events)},
        )
        return {
            "dataset_id": ds.dataset_id,
            "domain": ds.domain.value,
            "num_cases": req.num_cases,
            "num_events": len(ds.events),
            "is_synthetic": True,
        }

    @app.post("/logs/ingest")
    def ingest_logs(
        req: IngestLogRequest,
        actor: str = Depends(verify_api_key),
    ) -> dict[str, Any]:
        if len(req.events) > cfg.max_events_per_upload:
            raise HTTPException(status_code=413, detail="Exceeded max_events_per_upload.")
        dataset_id = f"{req.domain.value}_{req.dataset_name.lower().replace(' ', '_')}"
        store.save_dataset(dataset_id, req.domain, req.events)
        store.append_audit(
            actor=actor,
            action="INGEST_EVENT_LOG",
            resource_id=dataset_id,
            status="SUCCESS",
            details={"events": len(req.events)},
        )
        return {"dataset_id": dataset_id, "num_events": len(req.events)}

    @app.get("/logs")
    def list_logs() -> list[dict[str, Any]]:
        return store.list_datasets()

    @app.post("/mine/{dataset_id}", response_model=MiningReport)
    def mine_dataset(dataset_id: str, actor: str = Depends(verify_api_key)) -> MiningReport:
        loaded = store.get_dataset(dataset_id)
        if not loaded:
            raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found.")
        domain, events = loaded
        report = run_process_discovery(dataset_id, domain, events)
        store.append_audit(
            actor=actor,
            action="PROCESS_DISCOVERY",
            resource_id=dataset_id,
            status="SUCCESS",
            details={"variants": report.unique_variants, "mean_cycle_min": report.mean_cycle_minutes},
        )
        return report

    @app.post("/conformance/evaluate-case")
    def evaluate_single_case(payload: dict[str, Any]) -> dict[str, Any]:
        """Single-case pre-flight conformance endpoint invoked by n8n webhook gates."""
        domain_str = str(payload.get("domain", "o2c")).lower()
        try:
            domain = ProcessDomain(domain_str)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Unsupported domain: {domain_str}") from exc
        case_id = str(payload.get("case_id", "UNKNOWN"))
        trace = [str(x) for x in payload.get("trace", [])]
        if not trace:
            raise HTTPException(status_code=422, detail="'trace' must be a non-empty list of activities.")
        codes = _classify_deviations(domain, trace, 0, 0)
        normative = DOMAIN_NORMATIVE_TRACES[domain]
        # Compute simple trace coverage overlap alongside deterministic deviation codes
        overlap = len(set(trace) & set(normative)) / max(len(normative), 1)
        is_conformant = len(codes) == 0 and overlap >= 0.5
        return {
            "case_id": case_id,
            "domain": domain.value,
            "is_conformant": is_conformant,
            "trace_fitness": round(overlap if is_conformant else max(0.0, overlap - 0.25), 4),
            "deviation_codes": codes,
        }

    @app.post("/conformance/{dataset_id}", response_model=ConformanceReport)
    def conformance_dataset(dataset_id: str, actor: str = Depends(verify_api_key)) -> ConformanceReport:
        loaded = store.get_dataset(dataset_id)
        if not loaded:
            raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found.")
        domain, events = loaded
        report = run_conformance_check(dataset_id, domain, events)
        store.append_audit(
            actor=actor,
            action="CONFORMANCE_CHECK",
            resource_id=dataset_id,
            status="SUCCESS",
            details={"conformance_rate": report.conformance_rate, "mean_fitness": report.mean_fitness},
        )
        return report

    @app.get("/opportunities/{dataset_id}", response_model=list[AutomationOpportunity])
    def get_opportunities(dataset_id: str) -> list[AutomationOpportunity]:
        loaded = store.get_dataset(dataset_id)
        if not loaded:
            raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found.")
        domain, events = loaded
        mining = run_process_discovery(dataset_id, domain, events)
        conf = run_conformance_check(dataset_id, domain, events)
        return identify_automation_opportunities(mining, conf)

    @app.post("/workflows/synthesize")
    def synthesize_workflow(
        req: SynthesizeWorkflowRequest,
        actor: str = Depends(verify_api_key),
    ) -> dict[str, Any]:
        loaded = store.get_dataset(req.dataset_id)
        if not loaded:
            raise HTTPException(status_code=404, detail=f"Dataset '{req.dataset_id}' not found.")
        domain, events = loaded
        mining = run_process_discovery(req.dataset_id, domain, events)
        conf = run_conformance_check(req.dataset_id, domain, events)
        opps = identify_automation_opportunities(mining, conf)
        if not opps:
            raise HTTPException(status_code=422, detail="No automation opportunities identified.")

        chosen = opps[0]
        if req.opportunity_id:
            matches = [o for o in opps if o.opportunity_id == req.opportunity_id]
            if not matches:
                raise HTTPException(status_code=404, detail=f"Opportunity '{req.opportunity_id}' not found.")
            chosen = matches[0]

        wf = synthesize_n8n_workflow(
            domain=domain,
            opportunity=chosen,
            workflow_name=req.workflow_name,
            include_idempotency_guard=req.include_idempotency_guard,
            include_error_branch=req.include_error_branch,
        )
        validation = validate_n8n_workflow(wf)
        workflow_id = f"wf-{uuid.uuid4().hex[:10]}"
        store.save_workflow(workflow_id, domain, wf, validation)
        store.append_audit(
            actor=actor,
            action="SYNTHESIZE_N8N_WORKFLOW",
            resource_id=workflow_id,
            status="SUCCESS" if validation.is_valid else "INVALID",
            details={"opportunity_id": chosen.opportunity_id, "score": validation.score},
        )
        return {
            "workflow_id": workflow_id,
            "opportunity": chosen.model_dump(),
            "validation": validation.model_dump(),
            "workflow": wf.model_dump(),
        }

    @app.post("/workflows/validate", response_model=ValidationReport)
    def validate_raw_workflow(workflow_json: dict[str, Any]) -> ValidationReport:
        return validate_n8n_workflow(workflow_json)

    @app.get("/workflows")
    def list_workflows() -> list[dict[str, Any]]:
        return store.list_workflows()

    @app.get("/workflows/{workflow_id}")
    def get_workflow(workflow_id: str) -> dict[str, Any]:
        rec = store.get_workflow(workflow_id)
        if not rec:
            raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
        rec["workflow"] = rec["workflow"].model_dump()
        rec["validation"] = rec["validation"].model_dump()
        return rec

    @app.get("/workflows/{workflow_id}/export")
    def export_workflow_json(workflow_id: str) -> dict[str, Any]:
        rec = store.get_workflow(workflow_id)
        if not rec:
            raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
        return rec["workflow"].model_dump()

    @app.post("/workflows/{workflow_id}/approval")
    def decide_workflow_approval(
        workflow_id: str,
        req: ApprovalDecisionRequest,
        actor: str = Depends(verify_api_key),
    ) -> dict[str, Any]:
        rec = store.get_workflow(workflow_id)
        if not rec:
            raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
        if req.decision == "APPROVE" and not rec["is_valid"]:
            raise HTTPException(
                status_code=422,
                detail="Cannot approve a workflow that failed strict n8n validation.",
            )
        store.update_workflow_approval(workflow_id, req.decision, req.reviewer, req.notes)
        store.append_audit(
            actor=f"{actor}:{req.reviewer}",
            action=f"WORKFLOW_{req.decision}",
            resource_id=workflow_id,
            status="SUCCESS",
            details={"notes": req.notes},
        )
        return {"workflow_id": workflow_id, "approval_status": "APPROVED" if req.decision == "APPROVE" else "REJECTED"}

    @app.post("/simulate", response_model=SimulationRunResult)
    def simulate_workflow(
        req: SimulationRequest,
        actor: str = Depends(verify_api_key),
    ) -> SimulationRunResult:
        rec = store.get_workflow(req.workflow_id)
        if not rec:
            raise HTTPException(status_code=404, detail=f"Workflow '{req.workflow_id}' not found.")
        result = simulator.execute(
            workflow=rec["workflow"],
            workflow_id=req.workflow_id,
            payload=req.payload,
            event_id=req.event_id,
            inject_transient_failures=req.inject_transient_failures,
            inject_fatal_error=req.inject_fatal_error,
        )
        store.append_audit(
            actor=actor,
            action="SIMULATE_N8N_WORKFLOW",
            resource_id=req.workflow_id,
            status=result.status,
            details={
                "run_id": result.run_id,
                "retries": result.retries_executed,
                "deduplicated": result.deduplicated,
                "dlq": result.dlq_triggered,
            },
        )
        return result

    # Simulated target endpoints called by n8n workflows when running via Docker Compose
    @app.post("/workflows/quarantine")
    def quarantine_case(payload: dict[str, Any]) -> dict[str, Any]:
        case_id = str(payload.get("case_id", "UNKNOWN"))
        store.append_audit("n8n-webhook", "QUARANTINE_CASE", case_id, "HOLD", payload)
        return {"status": "quarantined", "case_id": case_id, "is_synthetic": True}

    @app.post("/workflows/dlq")
    def record_dlq(payload: dict[str, Any]) -> dict[str, Any]:
        wf_name = str(payload.get("workflow", "unknown"))
        store.append_audit("n8n-error-trigger", "DLQ_CAPTURED", wf_name, "DLQ", payload)
        return {"status": "recorded_in_dlq", "workflow": wf_name}

    @app.post("/integrations/erp/approve")
    def sim_erp_approve(payload: dict[str, Any]) -> dict[str, Any]:
        return {"status": "simulated_erp_approved", "case_id": payload.get("case_id"), "is_synthetic": True}

    @app.post("/integrations/erp/review-queue")
    def sim_erp_review(payload: dict[str, Any]) -> dict[str, Any]:
        return {"status": "simulated_review_queued", "case_id": payload.get("case_id"), "is_synthetic": True}

    @app.post("/integrations/itsm/assign")
    def sim_itsm_assign(payload: dict[str, Any]) -> dict[str, Any]:
        return {"status": "simulated_ticket_assigned", "case_id": payload.get("case_id"), "queue": payload.get("queue")}

    @app.get("/audit/events")
    def get_audit_events(limit: int = 100) -> list[dict[str, Any]]:
        return [e.model_dump() for e in store.list_audit_events(limit=limit)]

    @app.get("/audit/verify")
    def verify_audit() -> dict[str, Any]:
        return store.verify_audit_chain()

    return app


app = create_app()
