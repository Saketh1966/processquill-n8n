# ProcessQuill REST API Reference

Base URL: `http://127.0.0.1:8000` (OpenAPI docs at `/docs`).

| Method | Path | Purpose | Auth Required (when `PROCESSQUILL_REQUIRE_API_KEY=true`) |
|---|---|---|---|
| `GET` | `/health` | Service health, dataset/workflow counts | No |
| `POST` | `/logs/generate` | Generate deterministic synthetic event log (`o2c`, `itsm`, `claims`) | Yes |
| `POST` | `/logs/ingest` | Ingest custom JSON event log (`max_events_per_upload` enforced) | Yes |
| `GET` | `/logs` | List stored event log datasets | No |
| `POST` | `/mine/{dataset_id}` | Run PM4Py DFG, Inductive Miner Petri net, and bottleneck scoring | Yes |
| `POST` | `/conformance/{dataset_id}` | Run PM4Py token-based replay conformance diagnostics | Yes |
| `POST` | `/conformance/evaluate-case` | Real-time single-case pre-flight conformance webhook endpoint for n8n | No (webhook) |
| `GET` | `/opportunities/{dataset_id}` | Rank automation opportunities from mining + conformance results | No |
| `POST` | `/workflows/synthesize` | Synthesize & validate an importable n8n workflow JSON | Yes |
| `POST` | `/workflows/validate` | Validate an arbitrary n8n workflow JSON payload | No |
| `GET` | `/workflows` | List stored workflows and HITL approval status | No |
| `GET` | `/workflows/{workflow_id}/export` | Download raw importable n8n workflow JSON | No |
| `POST` | `/workflows/{workflow_id}/approval` | Human-in-the-loop `APPROVE` / `REJECT` gate | Yes |
| `POST` | `/simulate` | Simulate n8n DAG execution with fault injection & idempotency | Yes |
| `GET` | `/audit/events` | Retrieve redacted audit trail events | No |
| `GET` | `/audit/verify` | Verify SHA-256 hash chain integrity across all audit rows | No |
