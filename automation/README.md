# Native n8n Automation Workflows (`automation/`)

This directory contains **importable n8n workflow JSON files** (`executionOrder: "v1"`, deterministic `versionId`s, explicit retry policies, and `errorTrigger` dead-letter branches).

## Workflow Inventory

1. **`workflows/01_event_log_ingestion_mining.json`** — *Scheduled Event Log Extraction & PM4Py Process Mining*
   - Triggers every 15 minutes (`scheduleTrigger`) or via manual execution.
   - Queries watermarked event records from PostgreSQL (`postgres`), normalizes fields to PM4Py XES column conventions (`case:concept:name`, `concept:name`, `time:timestamp`), calls ProcessQuill `/logs/ingest` + `/mine/{dataset_id}` (`httpRequest` with `retryOnFail: true`, `maxTries: 3`), checks SLA/bottleneck thresholds (`if`), and dispatches bottleneck alerts or routes failures via `errorTrigger` to `/workflows/dlq`.
2. **`workflows/02_conformance_gate_remediation.json`** — *Real-Time Webhook Conformance Gate & Quarantine*
   - Listens on `POST /webhook/processquill/conformance-gate` (`webhook`).
   - Normalizes event payload and enforces idempotency via PostgreSQL `ON CONFLICT DO NOTHING` deduplication (`postgres` + `if`).
   - Invokes `POST /conformance/evaluate-case`, branches on `is_conformant` (`if`), approves compliant orders (`respondToWebhook` HTTP 200), or quarantines deviant cases (`/workflows/quarantine` -> HTTP 422).
3. **`workflows/03_o2c_optimized_bottleneck_workflow.json`** — Generated directly by ProcessQuill's synthesizer from O2C bottleneck discovery (`Credit Check` / `Approve Order` straight-through vs HITL queue).
4. **`workflows/04_itsm_rework_auto_triage.json`** — Generated directly by ProcessQuill's synthesizer from ITSM ping-pong rework discovery.

## Running with Live n8n (Docker Compose)

> **Verification Transparency:** In environments where the Docker daemon is not running, ProcessQuill validates all workflow JSONs structurally/topologically via `processquill validate` and exercises retry, idempotency, and error-branch routing via `LocalN8nSimulator`. Live `n8nio/n8n` container execution is verified when running `docker compose up --build`.

```bash
# 1. Start PostgreSQL, n8n, ProcessQuill API, and Streamlit UI
docker compose up --build

# 2. Open n8n UI at http://localhost:5678
# 3. Import any JSON file from automation/workflows/ via Workflows -> Import from File
# 4. Configure Postgres credential and set PROCESSQUILL_API_KEY in n8n environment
```
