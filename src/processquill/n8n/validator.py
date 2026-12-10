"""Strict structural, topological, reliability, and security validator for n8n workflow JSONs."""

from __future__ import annotations

import json
import re
from typing import Any

import networkx as nx

from processquill.models import N8nWorkflow, ValidationIssue, ValidationReport

TRIGGER_NODE_TYPES = {
    "n8n-nodes-base.webhook",
    "n8n-nodes-base.scheduleTrigger",
    "n8n-nodes-base.manualTrigger",
    "n8n-nodes-base.errorTrigger",
    "n8n-nodes-base.cron",
}

EXTERNAL_IO_TYPES = {
    "n8n-nodes-base.httpRequest",
    "n8n-nodes-base.postgres",
    "n8n-nodes-base.slack",
}

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"gh[opsu]_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9\-_\.]{20,}"),
    re.compile(r"(?i)(password|secret|api_key)\s*[:=]\s*['\"][^'\"]{6,}['\"]"),
]

UNSAFE_CODE_PATTERNS = [
    re.compile(r"\bchild_process\b"),
    re.compile(r"\beval\s*\("),
    re.compile(r"\bnew\s+Function\s*\("),
    re.compile(r"require\s*\(\s*['\"]fs['\"]\s*\)"),
]


def validate_n8n_workflow(workflow: N8nWorkflow | dict[str, Any]) -> ValidationReport:
    """Validate an n8n workflow JSON across schema, DAG topology, retries, and secret safety."""
    issues: list[ValidationIssue] = []
    checks_passed: list[str] = []

    if isinstance(workflow, dict):
        try:
            wf = N8nWorkflow.model_validate(workflow)
        except Exception as exc:
            return ValidationReport(
                workflow_name=str(workflow.get("name", "unknown")),
                is_valid=False,
                score=0.0,
                error_count=1,
                warning_count=0,
                checks_passed=[],
                issues=[
                    ValidationIssue(
                        severity="ERROR",
                        code="INVALID_TOP_LEVEL_SCHEMA",
                        message=f"Workflow JSON failed n8n schema validation: {exc}",
                    )
                ],
            )
    else:
        wf = workflow

    # 1. Settings & versionId checks
    if wf.settings.get("executionOrder") != "v1":
        issues.append(
            ValidationIssue(
                severity="WARNING",
                code="MISSING_EXECUTION_ORDER_V1",
                message="settings.executionOrder should be 'v1' for deterministic n8n v2/v3 execution.",
            )
        )
    else:
        checks_passed.append("execution_order_v1")

    if not wf.versionId.strip():
        issues.append(
            ValidationIssue(
                severity="ERROR",
                code="EMPTY_VERSION_ID",
                message="versionId must be a non-empty identifier.",
            )
        )
    else:
        checks_passed.append("version_id_present")

    # 2. Node uniqueness & per-node parameter integrity
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    node_map: dict[str, Any] = {}
    trigger_nodes: list[str] = []

    for node in wf.nodes:
        if node.id in seen_ids:
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_NODE_ID",
                    node_name=node.name,
                    message=f"Duplicate node id '{node.id}'.",
                )
            )
        seen_ids.add(node.id)

        if node.name in seen_names:
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DUPLICATE_NODE_NAME",
                    node_name=node.name,
                    message=f"Duplicate node name '{node.name}' breaks connection resolution.",
                )
            )
        seen_names.add(node.name)
        node_map[node.name] = node

        if node.type in TRIGGER_NODE_TYPES:
            trigger_nodes.append(node.name)

        _validate_node_parameters(node, issues)
        _scan_node_security(node, issues)

    if not any(n.type in TRIGGER_NODE_TYPES - {"n8n-nodes-base.errorTrigger"} for n in wf.nodes):
        issues.append(
            ValidationIssue(
                severity="ERROR",
                code="MISSING_PRIMARY_TRIGGER",
                message="Workflow must contain at least one primary trigger (webhook, scheduleTrigger, manualTrigger).",
            )
        )
    else:
        checks_passed.append("primary_trigger_present")

    # 3. Connection graph & DAG topology validation
    graph = nx.DiGraph()
    for n in wf.nodes:
        graph.add_node(n.name)

    for src_name, port_map in wf.connections.items():
        if src_name not in node_map:
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="DANGLING_CONNECTION_SOURCE",
                    node_name=src_name,
                    message=f"Connection source '{src_name}' does not match any node.",
                )
            )
            continue

        for _port_type, branches in port_map.items():
            for branch in branches:
                for edge in branch:
                    tgt_name = edge.get("node")
                    if not tgt_name or tgt_name not in node_map:
                        issues.append(
                            ValidationIssue(
                                severity="ERROR",
                                code="DANGLING_CONNECTION_TARGET",
                                node_name=src_name,
                                message=f"Connection from '{src_name}' targets missing node '{tgt_name}'.",
                            )
                        )
                    else:
                        graph.add_edge(src_name, tgt_name)

    if not any(i.code.startswith("DANGLING_CONNECTION") for i in issues):
        checks_passed.append("connections_referential_integrity")

    # Reachability from triggers
    if trigger_nodes:
        reachable: set[str] = set()
        for trig in trigger_nodes:
            if trig in graph:
                reachable.add(trig)
                reachable.update(nx.descendants(graph, trig))
        orphans = sorted(set(node_map.keys()) - reachable)
        for orphan in orphans:
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="UNREACHABLE_ORPHAN_NODE",
                    node_name=orphan,
                    message=f"Node '{orphan}' is unreachable from any trigger node.",
                )
            )
        if not orphans:
            checks_passed.append("all_nodes_reachable")

    # Cycle detection (DAG check)
    cycles = list(nx.simple_cycles(graph))
    if cycles:
        issues.append(
            ValidationIssue(
                severity="ERROR",
                code="UNBOUNDED_WORKFLOW_CYCLE",
                message=f"Detected cycle(s) in workflow connections: {cycles[0]}",
            )
        )
    else:
        checks_passed.append("acyclic_dag")

    # 4. Reliability, Webhook Response & Error Handling checks
    has_webhook = any(n.type == "n8n-nodes-base.webhook" for n in wf.nodes)
    has_respond = any(n.type == "n8n-nodes-base.respondToWebhook" for n in wf.nodes)
    if has_webhook and not has_respond:
        issues.append(
            ValidationIssue(
                severity="WARNING",
                code="WEBHOOK_WITHOUT_RESPOND_NODE",
                message="Webhook trigger lacks a respondToWebhook node for synchronous status feedback.",
            )
        )
    elif has_webhook:
        checks_passed.append("webhook_response_configured")

    if not any(n.type == "n8n-nodes-base.errorTrigger" for n in wf.nodes):
        issues.append(
            ValidationIssue(
                severity="WARNING",
                code="MISSING_ERROR_TRIGGER_BRANCH",
                message="Workflow lacks an errorTrigger DLQ branch for failed-execution capture.",
            )
        )
    else:
        checks_passed.append("error_trigger_dlq_present")

    for node in wf.nodes:
        if node.type in EXTERNAL_IO_TYPES:
            if not node.retryOnFail or (node.maxTries or 0) < 2:
                issues.append(
                    ValidationIssue(
                        severity="ERROR",
                        code="MISSING_RETRY_POLICY",
                        node_name=node.name,
                        message=f"External I/O node '{node.name}' ({node.type}) must configure retryOnFail=True and maxTries>=2.",
                    )
                )

    if not any(i.code == "MISSING_RETRY_POLICY" for i in issues):
        checks_passed.append("external_io_retries_configured")

    if not any(i.code in {"HARDCODED_SECRET_DETECTED", "UNSAFE_JS_CODE"} for i in issues):
        checks_passed.append("secret_and_code_safety")

    error_count = sum(1 for i in issues if i.severity == "ERROR")
    warning_count = sum(1 for i in issues if i.severity == "WARNING")
    score = max(0.0, round(100.0 - error_count * 20.0 - warning_count * 5.0, 1))

    return ValidationReport(
        workflow_name=wf.name,
        is_valid=error_count == 0,
        score=score,
        error_count=error_count,
        warning_count=warning_count,
        checks_passed=checks_passed,
        issues=issues,
    )


def _validate_node_parameters(node: Any, issues: list[ValidationIssue]) -> None:
    params = node.parameters or {}
    if node.type == "n8n-nodes-base.webhook":
        if not str(params.get("path", "")).strip():
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="MISSING_WEBHOOK_PATH",
                    node_name=node.name,
                    message="Webhook node requires a non-empty 'path' parameter.",
                )
            )
    elif node.type == "n8n-nodes-base.httpRequest":
        url = str(params.get("url", "")).strip()
        if not url:
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="MISSING_HTTP_URL",
                    node_name=node.name,
                    message="httpRequest node requires a non-empty 'url' parameter.",
                )
            )
    elif node.type == "n8n-nodes-base.code":
        if not str(params.get("jsCode", "")).strip():
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="EMPTY_CODE_NODE",
                    node_name=node.name,
                    message="Code node requires non-empty 'jsCode'.",
                )
            )
    elif node.type == "n8n-nodes-base.postgres":
        if not str(params.get("query", "")).strip() and not str(params.get("operation", "")).strip():
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="MISSING_POSTGRES_OP",
                    node_name=node.name,
                    message="Postgres node requires 'operation' or 'query'.",
                )
            )
    elif node.type == "n8n-nodes-base.if":
        conds = params.get("conditions", {})
        if not isinstance(conds, dict) or not conds.get("conditions"):
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="EMPTY_IF_CONDITIONS",
                    node_name=node.name,
                    message="IF node must define at least one condition.",
                )
            )


def _scan_node_security(node: Any, issues: list[ValidationIssue]) -> None:
    serialized = json.dumps(node.parameters or {})
    for pat in SECRET_PATTERNS:
        if pat.search(serialized):
            issues.append(
                ValidationIssue(
                    severity="ERROR",
                    code="HARDCODED_SECRET_DETECTED",
                    node_name=node.name,
                    message=f"Node '{node.name}' appears to contain a hardcoded credential/secret literal. Use $env or n8n credentials.",
                )
            )
            break

    if node.type == "n8n-nodes-base.code":
        js_code = str((node.parameters or {}).get("jsCode", ""))
        for pat in UNSAFE_CODE_PATTERNS:
            if pat.search(js_code):
                issues.append(
                    ValidationIssue(
                        severity="ERROR",
                        code="UNSAFE_JS_CODE",
                        node_name=node.name,
                        message=f"Code node '{node.name}' uses restricted/unsafe JS construct ({pat.pattern}).",
                    )
                )
                break
