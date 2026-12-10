# ProcessQuill Architecture

## 1. System Overview

ProcessQuill bridges **data-driven process mining (PM4Py)** with **visual enterprise orchestration (n8n)** through a deterministic discovery -> conformance -> synthesis -> validation -> simulation pipeline.

```mermaid
flowchart LR
    Logs["Synthetic / Uploaded Event Logs\n(O2C, ITSM, Claims CSV/JSON)"] --> PM["PM4Py Discovery Engine\n(DFG, Inductive Miner Petri Net, Variants)"]
    PM --> BN["Bottleneck & Rework Scorer\n(Incoming Wait, Rework Ratio, Coverage)"]
    Logs --> CF["Token-Based Replay Conformance\n(Normative Petri Net, Trace Fitness)"]
    BN --> OPP["Automation Opportunity Ranker"]
    CF --> OPP
    OPP --> SYN["n8n Workflow Synthesizer\n(Webhook, Idempotency, IF/Switch, Retry, ErrorTrigger)"]
    SYN --> VAL["Strict n8n Schema & DAG Validator\n(Topology, Cycles, Retries, Secret Scan)"]
    VAL --> HITL["HITL Approval Gate & SQLite Store\n(SHA-256 Hash-Chained Audit Log)"]
    HITL --> SIM["Local n8n DAG Simulator\n(Fault Injection & Deduplication)"]
    HITL --> N8N["Live n8n Server\n(Docker Compose importable JSON)"]
```

## 2. Why n8n Over Alternative Platforms?

| Criterion | **n8n (Selected)** | **Temporal** | **Apache Airflow** |
|---|---|---|---|
| **Primary Paradigm** | Visual node-based workflow automation & SaaS/API integration | Code-first durable execution engine for distributed sagas | Batch DAG scheduler for data engineering ETL |
| **Fit for ProcessQuill** | **Best fit:** Process mining outputs map naturally to visual conditional nodes (`webhook`, `if`, `switch`, `postgres`, `httpRequest`, `respondToWebhook`, `errorTrigger`) that business/ops teams can inspect, import, and customize in seconds. | Overkill for visual webhook/CRM/ERP routing; lacks a declarative JSON graph import format for ops teams. | Designed for scheduled batch data jobs, not sub-second event-driven webhook conformance gates (`respondToWebhook`). |
| **Self-Hosted & Free** | Open/fair-code self-hosted Docker (`n8nio/n8n`) with PostgreSQL persistence. | Open-source self-hosted, heavier cluster footprint for simple API glue. | Open-source self-hosted, poor low-latency webhook ergonomics. |

## 3. Core Subsystems

### 3.1 Process Discovery (`src/processquill/mining/discovery.py`)
- Converts event records into PM4Py-standard `case:concept:name`, `concept:name`, `time:timestamp` DataFrames.
- Computes Directly-Follows Graphs (`pm4py.discover_dfg`, `pm4py.discover_performance_dfg`) and Petri nets (`pm4py.discover_petri_net_inductive`).
- Calculates exact per-transition mean and P95 waiting times, within-case rework counts, and a normalized `[0, 100]` heuristic bottleneck priority score (`0.60 * wait_norm + 0.25 * rework_norm + 0.15 * coverage`).

### 3.2 Conformance Checking (`src/processquill/mining/conformance.py`)
- Constructs normative domain Petri nets via Inductive Miner from documented reference traces (`O2C`, `ITSM`, `CLAIMS`).
- Executes `pm4py.conformance_diagnostics_token_based_replay` to compute per-case `trace_fitness`, missing/remaining tokens, and domain-specific deviation codes (`SKIPPED_CREDIT_CHECK`, `UNAPPROVED_DISPATCH`, `SKIPPED_VERIFICATION`, `SKIPPED_FRAUD_SCREEN`, `UNAPPROVED_PAYOUT`, `REWORK_LOOP`).

### 3.3 n8n Workflow Synthesis & Strict Validation (`src/processquill/n8n/`)
- Generates importable n8n `executionOrder: "v1"` workflow JSONs across three patterns:
  1. `BOTTLENECK_AUTO_APPROVAL`: Webhook -> Idempotency Ledger -> Risk Policy Code -> Auto-Approve vs Human Review Queue -> Respond.
  2. `REWORK_SMART_ROUTING`: Webhook -> Idempotency Ledger -> Complexity Classifier -> Direct L2 vs L1 Auto-Resolve -> Respond.
  3. `CONFORMANCE_PREFLIGHT_GATE`: Webhook -> Idempotency Ledger -> `/conformance/evaluate-case` -> Approve vs Quarantine Hold -> Respond.
- Every external I/O node (`httpRequest`, `postgres`) enforces `retryOnFail: true`, `maxTries >= 2`, and an `errorTrigger` -> DLQ branch.
- `validate_n8n_workflow()` verifies top-level schema, unique node IDs/names, referential integrity of connections, reachability from triggers, acyclic DAG property (`networkx.simple_cycles`), retry policies, and absence of hardcoded secrets or unsafe JS (`eval`, `child_process`).
