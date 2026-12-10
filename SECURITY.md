# Security Policy & Controls

## 1. Threat Model & Implemented Controls

| Threat | Implemented Control |
|---|---|
| **Hardcoded Credentials in Synthesized n8n Workflows** | `synthesizer.py` exclusively emits n8n environment expressions (`$env.PROCESSQUILL_API_KEY`). `validator.py` scans all node parameters for `sk-`, `gho_`/`ghp_`, `AKIA`, `Bearer` tokens, and literal `password`/`api_key` assignments (`HARDCODED_SECRET_DETECTED`). |
| **Unsafe JavaScript Injection in n8n Code Nodes** | `validator.py` rejects `child_process`, `eval(`, `new Function(`, and `require('fs')` inside `n8n-nodes-base.code` nodes (`UNSAFE_JS_CODE`). |
| **Unauthenticated Mutating API Calls** | Optional `X-API-Key` header verification via constant-time `hmac.compare_digest` (`PROCESSQUILL_REQUIRE_API_KEY=true`). |
| **Secret Leakage in Audit Logs** | `redact_sensitive_text()` masks API keys, GitHub tokens, bearer tokens, and passwords prior to SQLite persistence. |
| **Post-Hoc Audit Log Tampering** | `audit_events` rows are SHA-256 hash-chained (`prev_hash` -> `record_hash`) and verifiable via `GET /audit/verify`. |
| **Unreviewed Automation Promotion** | Synthesized workflows start in `PENDING_REVIEW` and cannot be approved (`POST /workflows/{id}/approval`) if validation fails. |
| **Oversized Payload / DoS** | `IngestLogRequest` bounds uploads to `50,000` events (`PROCESSQUILL_MAX_EVENTS_PER_UPLOAD`) with strict Pydantic v2 `extra="forbid"`. |

## 2. Synthetic Data & Local Safety
- All bundled datasets and demo endpoints (`/integrations/erp/*`, `/integrations/itsm/*`, `/workflows/quarantine`) operate purely on synthetic records (`is_synthetic: true`) and never mutate external ERPs, CRMs, or cloud accounts.
- Never commit `.env` or real API keys. Use `.env.example` as a template.
