"""Synthesizes importable n8n workflow JSONs from ProcessQuill mining & conformance insights."""

from __future__ import annotations

import uuid

from processquill.models import (
    AutomationOpportunity,
    N8nNode,
    N8nWorkflow,
    ProcessDomain,
)


def _det_uuid(seed_key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"processquill.n8n.{seed_key}"))


def synthesize_n8n_workflow(
    domain: ProcessDomain,
    opportunity: AutomationOpportunity,
    workflow_name: str | None = None,
    include_idempotency_guard: bool = True,
    include_error_branch: bool = True,
) -> N8nWorkflow:
    """Synthesize a complete, importable n8n workflow JSON addressing a mined opportunity."""
    pattern = opportunity.pattern_type
    name = workflow_name or f"ProcessQuill [{domain.value.upper()}] - {opportunity.title}"
    slug = opportunity.opportunity_id.lower().replace("_", "-")

    nodes: list[N8nNode] = []
    connections: dict[str, dict[str, list[list[dict[str, object]]]]] = {}

    def link(src: str, tgt: str, branch: int = 0) -> None:
        conn = connections.setdefault(src, {"main": []})
        while len(conn["main"]) <= branch:
            conn["main"].append([])
        conn["main"][branch].append({"node": tgt, "type": "main", "index": 0})

    # 1. Webhook Trigger
    trigger_name = "Case Event Webhook"
    nodes.append(
        N8nNode(
            id=_det_uuid(f"{slug}.trigger"),
            name=trigger_name,
            type="n8n-nodes-base.webhook",
            typeVersion=2,
            position=[180, 300],
            parameters={
                "httpMethod": "POST",
                "path": f"processquill/{domain.value}/{slug}",
                "responseMode": "responseNode",
                "options": {"rawBody": False},
            },
        )
    )

    prev_node = trigger_name
    x_pos = 420

    # 2. Optional Idempotency Guard (Postgres check + IF duplicate)
    if include_idempotency_guard:
        norm_name = "Normalize & Hash Event"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.normalize"),
                name=norm_name,
                type="n8n-nodes-base.code",
                typeVersion=2,
                position=[x_pos, 300],
                parameters={
                    "jsCode": (
                        "// Deterministic idempotency key for safe n8n replay\n"
                        "return $input.all().map(item => {\n"
                        "  const body = item.json.body || item.json;\n"
                        "  const caseId = String(body.case_id || 'UNKNOWN');\n"
                        "  const activity = String(body.activity || 'UNKNOWN');\n"
                        "  const eventId = String(body.event_id || `${caseId}:${activity}:${body.timestamp || ''}`);\n"
                        "  return { json: { ...body, case_id: caseId, activity, event_id: eventId } };\n"
                        "});"
                    )
                },
            )
        )
        link(prev_node, norm_name)
        x_pos += 240

        dedup_name = "Check Idempotency Ledger"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.dedup"),
                name=dedup_name,
                type="n8n-nodes-base.postgres",
                typeVersion=2.5,
                position=[x_pos, 300],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=1500,
                parameters={
                    "operation": "executeQuery",
                    "query": (
                        "INSERT INTO n8n_idempotency_keys (event_id, workflow_slug, received_at) "
                        "VALUES ($1, $2, NOW()) ON CONFLICT (event_id) DO NOTHING RETURNING event_id;"
                    ),
                    "options": {"queryReplacement": "={{ [$json.event_id, $workflow.id] }}"},
                },
            )
        )
        link(norm_name, dedup_name)
        x_pos += 240

        dup_if = "Is New Event?"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.is_new"),
                name=dup_if,
                type="n8n-nodes-base.if",
                typeVersion=2,
                position=[x_pos, 300],
                parameters={
                    "conditions": {
                        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                        "conditions": [
                            {
                                "id": _det_uuid(f"{slug}.cond.new"),
                                "leftValue": "={{ $json.event_id }}",
                                "rightValue": "",
                                "operator": {"type": "string", "operation": "notEmpty"},
                            }
                        ],
                        "combinator": "and",
                    }
                },
            )
        )
        link(dedup_name, dup_if)

        dup_resp = "Respond Duplicate Skipped"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.dup_resp"),
                name=dup_resp,
                type="n8n-nodes-base.respondToWebhook",
                typeVersion=1.1,
                position=[x_pos + 240, 480],
                parameters={
                    "respondWith": "json",
                    "responseBody": '={{ { "status": "duplicate_skipped", "event_id": $json.event_id } }}',
                    "options": {"responseCode": 200},
                },
            )
        )
        link(dup_if, dup_resp, branch=1)
        prev_node = dup_if
        x_pos += 260

    # 3. Pattern-Specific Intelligent Action Nodes
    if pattern == "CONFORMANCE_PREFLIGHT_GATE":
        eval_name = "ProcessQuill Conformance Gate"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.conf_api"),
                name=eval_name,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[x_pos, 260],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=2000,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/conformance/evaluate-case' }}",
                    "sendHeaders": True,
                    "headerParameters": {
                        "parameters": [
                            {"name": "X-API-Key", "value": "={{ $env.PROCESSQUILL_API_KEY }}"},
                            {"name": "Content-Type", "value": "application/json"},
                        ]
                    },
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "domain": "' + domain.value + '", "case_id": $json.case_id, "trace": $json.trace || [$json.activity] } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(prev_node, eval_name, branch=0)
        x_pos += 240

        gate_if = "Conformance Passed?"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.conf_if"),
                name=gate_if,
                type="n8n-nodes-base.if",
                typeVersion=2,
                position=[x_pos, 260],
                parameters={
                    "conditions": {
                        "conditions": [
                            {
                                "id": _det_uuid(f"{slug}.cond.fit"),
                                "leftValue": "={{ $json.is_conformant }}",
                                "rightValue": True,
                                "operator": {"type": "boolean", "operation": "true"},
                            }
                        ],
                        "combinator": "and",
                    }
                },
            )
        )
        link(eval_name, gate_if)
        x_pos += 240

        allow_resp = "Respond Conformant Proceed"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.allow"),
                name=allow_resp,
                type="n8n-nodes-base.respondToWebhook",
                typeVersion=1.1,
                position=[x_pos, 160],
                parameters={
                    "respondWith": "json",
                    "responseBody": '={{ { "status": "approved", "case_id": $json.case_id, "fitness": $json.trace_fitness } }}',
                    "options": {"responseCode": 200},
                },
            )
        )
        link(gate_if, allow_resp, branch=0)

        quarantine_name = "Quarantine Non-Conformant Case"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.quarantine"),
                name=quarantine_name,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[x_pos, 340],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=2000,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/workflows/quarantine' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "case_id": $json.case_id, "deviations": $json.deviation_codes, "action": "HOLD_FOR_COMPLIANCE" } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(gate_if, quarantine_name, branch=1)

        block_resp = "Respond Quarantine Hold"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.block"),
                name=block_resp,
                type="n8n-nodes-base.respondToWebhook",
                typeVersion=1.1,
                position=[x_pos + 240, 340],
                parameters={
                    "respondWith": "json",
                    "responseBody": '={{ { "status": "quarantined", "case_id": $json.case_id, "reason": $json.deviation_codes } }}',
                    "options": {"responseCode": 422},
                },
            )
        )
        link(quarantine_name, block_resp)

    elif pattern == "REWORK_SMART_ROUTING":
        score_node = "Compute Ticket Complexity & Routing"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.score"),
                name=score_node,
                type="n8n-nodes-base.code",
                typeVersion=2,
                position=[x_pos, 260],
                parameters={
                    "jsCode": (
                        "return $input.all().map(item => {\n"
                        "  const d = item.json;\n"
                        "  const bounces = Number(d.rework_count || 0);\n"
                        "  const targetTier = (bounces >= 1 || Number(d.severity_score || 0) >= 7) ? 'L2_SPECIALIST' : 'L1_AUTO_RESOLVE';\n"
                        "  return { json: { ...d, target_tier: targetTier } };\n"
                        "});"
                    )
                },
            )
        )
        link(prev_node, score_node, branch=0)
        x_pos += 240

        route_if = "Route Directly to L2?"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.route_if"),
                name=route_if,
                type="n8n-nodes-base.if",
                typeVersion=2,
                position=[x_pos, 260],
                parameters={
                    "conditions": {
                        "conditions": [
                            {
                                "id": _det_uuid(f"{slug}.cond.l2"),
                                "leftValue": "={{ $json.target_tier }}",
                                "rightValue": "L2_SPECIALIST",
                                "operator": {"type": "string", "operation": "equals"},
                            }
                        ],
                        "combinator": "and",
                    }
                },
            )
        )
        link(score_node, route_if)
        x_pos += 240

        l2_req = "Dispatch to L2 Specialist Queue"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.l2"),
                name=l2_req,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[x_pos, 180],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=1500,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/integrations/itsm/assign' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "case_id": $json.case_id, "queue": "L2_SPECIALIST", "bypass_l1_bounce": true } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(route_if, l2_req, branch=0)

        l1_req = "Trigger L1 Auto-Resolution"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.l1"),
                name=l1_req,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[x_pos, 340],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=1500,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/integrations/itsm/assign' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "case_id": $json.case_id, "queue": "L1_AUTO_RESOLVE", "bypass_l1_bounce": false } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(route_if, l1_req, branch=1)

        resp_node = "Respond Routing Decision"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.rw_resp"),
                name=resp_node,
                type="n8n-nodes-base.respondToWebhook",
                typeVersion=1.1,
                position=[x_pos + 240, 260],
                parameters={
                    "respondWith": "json",
                    "responseBody": '={{ { "status": "routed", "case_id": $json.case_id, "tier": $json.target_tier } }}',
                    "options": {"responseCode": 200},
                },
            )
        )
        link(l2_req, resp_node)
        link(l1_req, resp_node)

    else:
        # BOTTLENECK_AUTO_APPROVAL
        risk_node = "Evaluate Auto-Approval Risk Policy"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.risk"),
                name=risk_node,
                type="n8n-nodes-base.code",
                typeVersion=2,
                position=[x_pos, 260],
                parameters={
                    "jsCode": (
                        "return $input.all().map(item => {\n"
                        "  const d = item.json;\n"
                        "  const val = Number(d.case_value_usd || 0);\n"
                        "  const risk = Number(d.risk_score || 0.1);\n"
                        "  const autoApprove = val <= 5000 && risk < 0.35;\n"
                        "  return { json: { ...d, auto_approve: autoApprove, target_activity: '" + opportunity.target_activity + "' } };\n"
                        "});"
                    )
                },
            )
        )
        link(prev_node, risk_node, branch=0)
        x_pos += 240

        approve_if = "Eligible for Straight-Through Auto-Approval?"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.approve_if"),
                name=approve_if,
                type="n8n-nodes-base.if",
                typeVersion=2,
                position=[x_pos, 260],
                parameters={
                    "conditions": {
                        "conditions": [
                            {
                                "id": _det_uuid(f"{slug}.cond.auto"),
                                "leftValue": "={{ $json.auto_approve }}",
                                "rightValue": True,
                                "operator": {"type": "boolean", "operation": "true"},
                            }
                        ],
                        "combinator": "and",
                    }
                },
            )
        )
        link(risk_node, approve_if)
        x_pos += 240

        auto_exec = "Execute Straight-Through Approval"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.auto_exec"),
                name=auto_exec,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[x_pos, 180],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=2000,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/integrations/erp/approve' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "case_id": $json.case_id, "mode": "STRAIGHT_THROUGH", "activity": $json.target_activity } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(approve_if, auto_exec, branch=0)

        hitl_exec = "Queue for Human Reviewer Approval"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.hitl_exec"),
                name=hitl_exec,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[x_pos, 340],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=2000,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/integrations/erp/review-queue' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "case_id": $json.case_id, "mode": "HUMAN_REVIEW", "case_value_usd": $json.case_value_usd } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(approve_if, hitl_exec, branch=1)

        bn_resp = "Respond Approval Outcome"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.bn_resp"),
                name=bn_resp,
                type="n8n-nodes-base.respondToWebhook",
                typeVersion=1.1,
                position=[x_pos + 240, 260],
                parameters={
                    "respondWith": "json",
                    "responseBody": '={{ { "status": $json.auto_approve ? "auto_approved" : "queued_for_review", "case_id": $json.case_id } }}',
                    "options": {"responseCode": 200},
                },
            )
        )
        link(auto_exec, bn_resp)
        link(hitl_exec, bn_resp)

    # 4. Optional Error Trigger -> DLQ Branch
    if include_error_branch:
        err_trig = "Workflow Error Trigger"
        dlq_node = "Publish Failed Event to DLQ"
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.err_trig"),
                name=err_trig,
                type="n8n-nodes-base.errorTrigger",
                typeVersion=1,
                position=[180, 620],
                parameters={},
            )
        )
        nodes.append(
            N8nNode(
                id=_det_uuid(f"{slug}.dlq"),
                name=dlq_node,
                type="n8n-nodes-base.httpRequest",
                typeVersion=4.2,
                position=[440, 620],
                retryOnFail=True,
                maxTries=3,
                waitBetweenTries=1000,
                parameters={
                    "method": "POST",
                    "url": "={{ ($env.PROCESSQUILL_API_URL || 'http://processquill-api:8000') + '/workflows/dlq' }}",
                    "sendBody": True,
                    "specifyBody": "json",
                    "jsonBody": '={{ { "workflow": $workflow.name, "error": $json.execution?.error?.message || "execution_error" } }}',
                    "options": {"timeout": 5000},
                },
            )
        )
        link(err_trig, dlq_node)

    return N8nWorkflow(
        name=name,
        nodes=nodes,
        connections=connections,
        active=False,
        settings={
            "executionOrder": "v1",
            "saveManualExecutions": True,
            "callerPolicy": "workflowsFromSameOwner",
        },
        versionId=_det_uuid(f"{slug}.version.1"),
        meta={
            "generatedBy": "ProcessQuill",
            "domain": domain.value,
            "opportunityId": opportunity.opportunity_id,
            "patternType": pattern,
        },
    )
