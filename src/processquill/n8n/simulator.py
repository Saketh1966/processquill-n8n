"""Deterministic local n8n DAG execution simulator for testing retry, idempotency, and DLQ behavior.

Note: This executes workflow graphs locally in Python against simulated endpoint/DB
handlers so workflow topology, retry policies, idempotency deduplication, and error-branch
recovery can be verified deterministically without claiming live n8n server execution.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from processquill.models import (
    N8nNode,
    N8nWorkflow,
    NodeExecutionTrace,
    SimulationRunResult,
)
from processquill.n8n.validator import validate_n8n_workflow


class LocalN8nSimulator:
    """In-process simulator for n8n workflow DAGs with idempotency store and fault injection."""

    def __init__(self) -> None:
        self._seen_event_ids: set[str] = set()

    def clear_idempotency_cache(self) -> None:
        self._seen_event_ids.clear()

    def execute(
        self,
        workflow: N8nWorkflow,
        workflow_id: str,
        payload: dict[str, Any],
        event_id: str | None = None,
        inject_transient_failures: int = 0,
        inject_fatal_error: bool = False,
    ) -> SimulationRunResult:
        validation = validate_n8n_workflow(workflow)
        if not validation.is_valid:
            raise ValueError(f"Cannot simulate invalid workflow: {validation.issues}")

        t0 = time.perf_counter()
        run_id = f"sim-{uuid.uuid4().hex[:10]}"
        node_map = {n.name: n for n in workflow.nodes}

        # Find primary trigger
        primary_triggers = [
            n for n in workflow.nodes
            if n.type in {"n8n-nodes-base.webhook", "n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.manualTrigger"}
        ]
        start_node = primary_triggers[0]

        ctx: dict[str, Any] = dict(payload)
        if event_id:
            ctx["event_id"] = event_id
        else:
            case_id = str(ctx.get("case_id", "CASE-SIM"))
            act = str(ctx.get("activity", "EVENT"))
            ctx["event_id"] = f"{case_id}:{act}:{ctx.get('timestamp', 't0')}"

        traces: list[NodeExecutionTrace] = []
        total_attempts = 0
        retries_executed = 0
        deduplicated = False
        dlq_triggered = False
        transient_remaining = inject_transient_failures
        had_recovery = False

        queue: list[str] = [start_node.name]
        visited_guard = 0

        try:
            while queue:
                visited_guard += 1
                if visited_guard > 100:
                    raise RuntimeError("Exceeded maximum simulation hop limit (100).")

                cur_name = queue.pop(0)
                node = node_map[cur_name]
                branch_idx, transient_remaining, node_attempts, node_retries, recovered, is_dup = (
                    self._execute_node(
                        node=node,
                        ctx=ctx,
                        transient_remaining=transient_remaining,
                        inject_fatal_error=inject_fatal_error,
                        traces=traces,
                    )
                )
                total_attempts += node_attempts
                retries_executed += node_retries
                if recovered:
                    had_recovery = True
                if is_dup:
                    deduplicated = True

                port_map = workflow.connections.get(cur_name, {})
                main_branches = port_map.get("main", [])
                if branch_idx is not None and branch_idx < len(main_branches):
                    for edge in main_branches[branch_idx]:
                        tgt = edge.get("node")
                        if tgt and tgt in node_map:
                            queue.append(tgt)
        except Exception as exc:
            # Route to errorTrigger -> DLQ branch if defined
            err_triggers = [n for n in workflow.nodes if n.type == "n8n-nodes-base.errorTrigger"]
            if err_triggers:
                dlq_triggered = True
                err_node = err_triggers[0]
                traces.append(
                    NodeExecutionTrace(
                        node_name=err_node.name,
                        node_type=err_node.type,
                        attempt=1,
                        status="SUCCESS",
                        duration_ms=0.2,
                        output_summary=f"Captured error: {exc}",
                    )
                )
                err_edges = workflow.connections.get(err_node.name, {}).get("main", [[]])
                if err_edges and err_edges[0]:
                    for edge in err_edges[0]:
                        tgt = node_map.get(edge["node"])
                        if tgt:
                            total_attempts += 1
                            traces.append(
                                NodeExecutionTrace(
                                    node_name=tgt.name,
                                    node_type=tgt.type,
                                    attempt=1,
                                    status="SUCCESS",
                                    duration_ms=0.5,
                                    output_summary="Event written to DLQ for operator replay",
                                )
                            )
            status = "FAILED_TO_DLQ"
        else:
            if deduplicated:
                status = "DUPLICATE_SKIPPED"
            elif had_recovery:
                status = "RECOVERED"
            else:
                status = "COMPLETED"

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return SimulationRunResult(
            run_id=run_id,
            workflow_id=workflow_id,
            workflow_name=workflow.name,
            status=status,
            total_attempts=total_attempts,
            retries_executed=retries_executed,
            deduplicated=deduplicated,
            dlq_triggered=dlq_triggered,
            elapsed_ms=elapsed_ms,
            traces=traces,
        )

    def _execute_node(
        self,
        node: N8nNode,
        ctx: dict[str, Any],
        transient_remaining: int,
        inject_fatal_error: bool,
        traces: list[NodeExecutionTrace],
    ) -> tuple[int | None, int, int, int, bool, bool]:
        max_tries = (node.maxTries or 1) if node.retryOnFail else 1
        attempts = 0
        retries = 0
        recovered = False
        is_dup = False

        if node.type == "n8n-nodes-base.postgres":
            ev_key = f"{node.id}:{ctx.get('event_id')}"
            if ev_key in self._seen_event_ids:
                ctx["_is_new_event"] = False
                is_dup = True
            else:
                self._seen_event_ids.add(ev_key)
                ctx["_is_new_event"] = True

        elif node.type == "n8n-nodes-base.code":
            val = float(ctx.get("case_value_usd", 1200.0))
            risk = float(ctx.get("risk_score", 0.1))
            bounces = int(ctx.get("rework_count", 0))
            ctx["auto_approve"] = val <= 5000.0 and risk < 0.35
            ctx["target_tier"] = "L2_SPECIALIST" if (bounces >= 1 or float(ctx.get("severity_score", 0)) >= 7) else "L1_AUTO_RESOLVE"

        elif node.type == "n8n-nodes-base.httpRequest":
            if inject_fatal_error and "dlq" not in node.name.lower():
                attempts = 1
                traces.append(
                    NodeExecutionTrace(
                        node_name=node.name,
                        node_type=node.type,
                        attempt=1,
                        status="ERROR",
                        duration_ms=0.8,
                        output_summary="Fatal downstream HTTP 500 error injected",
                    )
                )
                raise RuntimeError(f"Fatal HTTP error at node '{node.name}'")

            while attempts < max_tries:
                attempts += 1
                if transient_remaining > 0:
                    transient_remaining -= 1
                    traces.append(
                        NodeExecutionTrace(
                            node_name=node.name,
                            node_type=node.type,
                            attempt=attempts,
                            status="RETRIED" if attempts < max_tries else "ERROR",
                            duration_ms=0.6,
                            output_summary=f"Transient HTTP 503 on attempt {attempts}/{max_tries}",
                        )
                    )
                    if attempts < max_tries:
                        retries += 1
                        continue
                    raise RuntimeError(f"Exhausted {max_tries} retries at node '{node.name}'")
                if attempts > 1:
                    recovered = True
                traces.append(
                    NodeExecutionTrace(
                        node_name=node.name,
                        node_type=node.type,
                        attempt=attempts,
                        status="SUCCESS",
                        duration_ms=0.9,
                        output_summary=f"HTTP call succeeded on attempt {attempts}",
                    )
                )
                return 0, transient_remaining, attempts, retries, recovered, is_dup

        # Non-HTTP nodes complete in 1 attempt
        attempts = 1
        branch_idx = 0
        summary = "Node executed"

        if node.type == "n8n-nodes-base.if":
            if "New Event" in node.name:
                is_new = bool(ctx.get("_is_new_event", True))
                branch_idx = 0 if is_new else 1
                summary = f"is_new_event={is_new} -> branch {branch_idx}"
            elif "Conformance" in node.name:
                is_conf = bool(ctx.get("is_conformant", True))
                branch_idx = 0 if is_conf else 1
                summary = f"is_conformant={is_conf} -> branch {branch_idx}"
            elif "L2" in node.name:
                is_l2 = ctx.get("target_tier") == "L2_SPECIALIST"
                branch_idx = 0 if is_l2 else 1
                summary = f"target_tier={ctx.get('target_tier')} -> branch {branch_idx}"
            elif "Auto-Approval" in node.name:
                auto_ok = bool(ctx.get("auto_approve", True))
                branch_idx = 0 if auto_ok else 1
                summary = f"auto_approve={auto_ok} -> branch {branch_idx}"
        elif node.type == "n8n-nodes-base.postgres":
            summary = "Duplicate blocked" if is_dup else "Event key recorded"
        elif node.type == "n8n-nodes-base.respondToWebhook":
            branch_idx = None
            summary = "Webhook response returned"

        traces.append(
            NodeExecutionTrace(
                node_name=node.name,
                node_type=node.type,
                attempt=attempts,
                status="DEDUP_BLOCKED" if is_dup else "SUCCESS",
                duration_ms=0.4,
                output_summary=summary,
            )
        )
        return branch_idx, transient_remaining, attempts, retries, recovered, is_dup
