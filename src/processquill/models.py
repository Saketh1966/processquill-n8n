"""Pydantic v2 domain, mining, conformance, and n8n workflow schemas."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProcessDomain(str, Enum):
    O2C = "o2c"
    ITSM = "itsm"
    CLAIMS = "claims"


class EventRecord(BaseModel):
    """Single business process event aligned with XES/PM4Py semantics."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(..., min_length=1, max_length=128)
    activity: str = Field(..., min_length=1, max_length=128)
    timestamp: datetime
    resource: str = Field(default="system", max_length=128)
    department: str = Field(default="operations", max_length=128)
    cost_usd: float = Field(default=0.0, ge=0.0, le=1_000_000.0)
    sla_minutes: float = Field(default=60.0, gt=0.0)
    case_value_usd: float = Field(default=0.0, ge=0.0)
    is_synthetic: bool = True


class GenerateDatasetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: ProcessDomain = ProcessDomain.O2C
    num_cases: int = Field(default=150, ge=10, le=5000)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    deviation_rate: float = Field(default=0.18, ge=0.0, le=0.8)
    bottleneck_rate: float = Field(default=0.35, ge=0.0, le=0.9)


class IngestLogRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(..., min_length=1, max_length=128)
    domain: ProcessDomain = ProcessDomain.O2C
    events: list[EventRecord] = Field(..., min_length=1, max_length=50_000)


class DFGEdge(BaseModel):
    source: str
    target: str
    frequency: int
    mean_duration_minutes: float
    p95_duration_minutes: float


class ActivityMetric(BaseModel):
    activity: str
    event_count: int
    case_coverage: float
    mean_incoming_wait_minutes: float
    p95_incoming_wait_minutes: float
    rework_count: int
    bottleneck_score: float


class ProcessVariant(BaseModel):
    variant_id: str
    trace: list[str]
    case_count: int
    share_pct: float
    mean_cycle_minutes: float


class MiningReport(BaseModel):
    dataset_id: str
    domain: ProcessDomain
    total_cases: int
    total_events: int
    unique_activities: int
    unique_variants: int
    mean_cycle_minutes: float
    p50_cycle_minutes: float
    p95_cycle_minutes: float
    p99_cycle_minutes: float
    petri_net_places: int
    petri_net_transitions: int
    petri_net_arcs: int
    dfg_edges: list[DFGEdge]
    activity_metrics: list[ActivityMetric]
    top_variants: list[ProcessVariant]
    discovered_at: datetime


class ConformanceCaseResult(BaseModel):
    case_id: str
    trace: list[str]
    trace_fitness: float
    is_conformant: bool
    missing_tokens: int
    remaining_tokens: int
    deviation_codes: list[str]


class ConformanceReport(BaseModel):
    dataset_id: str
    domain: ProcessDomain
    total_cases: int
    conformant_cases: int
    non_conformant_cases: int
    conformance_rate: float
    mean_fitness: float
    deviation_breakdown: dict[str, int]
    non_conformant_samples: list[ConformanceCaseResult]


class AutomationOpportunity(BaseModel):
    opportunity_id: str
    title: str
    pattern_type: str
    target_activity: str
    severity: str
    impact_score: float
    estimated_minutes_saved_per_case: float
    affected_cases: int
    recommended_n8n_pattern: str
    rationale: str


class N8nNode(BaseModel):
    id: str
    name: str
    type: str
    typeVersion: float | int = 1
    position: list[int] = Field(default_factory=lambda: [250, 300])
    parameters: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, Any] | None = None
    retryOnFail: bool | None = None
    maxTries: int | None = None
    waitBetweenTries: int | None = None
    onError: str | None = None


class N8nWorkflow(BaseModel):
    name: str
    nodes: list[N8nNode]
    connections: dict[str, dict[str, list[list[dict[str, Any]]]]]
    active: bool = False
    settings: dict[str, Any] = Field(default_factory=dict)
    versionId: str
    meta: dict[str, Any] = Field(default_factory=dict)


class ValidationIssue(BaseModel):
    severity: str  # ERROR | WARNING
    code: str
    node_name: str | None = None
    message: str


class ValidationReport(BaseModel):
    workflow_name: str
    is_valid: bool
    score: float
    error_count: int
    warning_count: int
    checks_passed: list[str]
    issues: list[ValidationIssue]


class SynthesizeWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(..., min_length=1, max_length=128)
    opportunity_id: str | None = None
    workflow_name: str | None = Field(default=None, max_length=128)
    include_idempotency_guard: bool = True
    include_error_branch: bool = True


class NodeExecutionTrace(BaseModel):
    node_name: str
    node_type: str
    attempt: int
    status: str  # SUCCESS | RETRIED | SKIPPED | ERROR | DEDUP_BLOCKED
    duration_ms: float
    output_summary: str


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(..., min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    event_id: str | None = Field(default=None, max_length=128)
    inject_transient_failures: int = Field(default=0, ge=0, le=5)
    inject_fatal_error: bool = False


class SimulationRunResult(BaseModel):
    run_id: str
    workflow_id: str
    workflow_name: str
    status: str  # COMPLETED | RECOVERED | DUPLICATE_SKIPPED | FAILED_TO_DLQ
    total_attempts: int
    retries_executed: int
    deduplicated: bool
    dlq_triggered: bool
    elapsed_ms: float
    traces: list[NodeExecutionTrace]


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(..., min_length=2, max_length=64)
    decision: str = Field(..., pattern="^(APPROVE|REJECT)$")
    notes: str = Field(default="", max_length=500)


class AuditEventRecord(BaseModel):
    seq: int
    timestamp: str
    actor: str
    action: str
    resource_id: str
    status: str
    details_json: str
    prev_hash: str
    record_hash: str
