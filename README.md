# ProcessQuill — Intelligent Process Mining & Validated n8n Workflow Platform

[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/release/python-3121/)
[![Tests](https://img.shields.io/badge/Tests-15%2F15%20Passing-22c55e.svg)](tests/)
[![Coverage](https://img.shields.io/badge/Coverage-92%25-22c55e.svg)](pyproject.toml)
[![n8n Workflows](https://img.shields.io/badge/n8n-executionOrder%20v1-ff6d5a.svg)](automation/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**ProcessQuill** (`processquill-n8n`) is an open-source, local-first process intelligence and automation engineering platform that analyzes enterprise event logs using **PM4Py**, discovers queue bottlenecks, rework ping-pong loops, and Petri-net conformance deviations, and synthesizes **importable, strictly validated n8n workflow JSONs** equipped with idempotency guards, retry policies, and dead-letter error branches.

> **Synthetic Data & Execution Scope Notice:** All bundled event logs (`O2C`, `ITSM`, `CLAIMS`) and integration targets (`/integrations/erp/*`, `/integrations/itsm/*`, `/workflows/quarantine`) use seeded synthetic data (`seed=42`, `is_synthetic: true`). Workflow DAG execution, transient retry recovery, duplicate webhook blocking, and DLQ routing were verified locally using `LocalN8nSimulator` and FastAPI/Pytest; live `n8nio/n8n` container execution is configured via [docker-compose.yml](docker-compose.yml) for hosts with a running Docker daemon. Note that `pm4py` is licensed under AGPLv3.

---

## 1. Business Problem & Unique Capabilities

Operations teams frequently build n8n workflows by hand without empirical visibility into which handoffs cause P95 SLA delays, which tickets bounce repeatedly between support tiers, or which transactions silently bypass compliance controls. Conversely, naive LLM-generated n8n JSON often fails import or drops events under retries and duplicate webhooks.

**ProcessQuill** closes the loop from **process discovery -> conformance checking -> validated n8n synthesis -> governance & simulation**:

- **PM4Py Process Discovery & Bottleneck Scoring:** Extracts Directly-Follows Graphs (DFGs), Inductive Miner Petri nets, variant Pareto distributions, P50/P95/P99 cycle times, within-case rework counts, and a weighted `[0, 100]` operational bottleneck priority score (`0.60 * wait + 0.25 * rework + 0.15 * coverage`).
- **Token-Based Replay Conformance Checking:** Evaluates traces against normative domain Petri nets (`pm4py.conformance_diagnostics_token_based_replay`) to measure trace fitness and classify deviations (`SKIPPED_CREDIT_CHECK`, `UNAPPROVED_DISPATCH`, `SKIPPED_VERIFICATION`, `SKIPPED_FRAUD_SCREEN`, `UNAPPROVED_PAYOUT`, `REWORK_LOOP`).
- **Native n8n Workflow Synthesis:** Compiles top automation opportunities into importable `executionOrder: "v1"` n8n JSONs across `BOTTLENECK_AUTO_APPROVAL`, `REWORK_SMART_ROUTING`, and `CONFORMANCE_PREFLIGHT_GATE` patterns (`webhook`, `scheduleTrigger`, `postgres`, `code`, `if`, `httpRequest`, `respondToWebhook`, `errorTrigger`).
- **Strict Structural, Topological & Security Validator:** Enforces unique node IDs/names, connection referential integrity, reachability from triggers, acyclic DAG validation (`networkx.simple_cycles`), `retryOnFail` + `maxTries >= 2` on external I/O nodes, and scans for hardcoded secret literals (`sk-`, `gho_`, `AKIA`, `Bearer`, literal passwords) and unsafe JS (`eval`, `child_process`, `fs`).
- **Human-in-the-Loop (HITL) Gate & Hash-Chained Audit Log:** Synthesized workflows enter `PENDING_REVIEW`, cannot be approved if validation fails, and log every action to a redacted, SHA-256 hash-chained SQLite audit trail (`GET /audit/verify`).

---

## 2. Architecture

```mermaid
flowchart LR
    Logs["Event Logs\n(O2C / ITSM / Claims)"] --> Disc["PM4Py Discovery\n(DFG + Inductive Miner)"]
    Logs --> Conf["Token-Based Replay\nConformance"]
    Disc --> Opp["Automation Opportunity\nRanker"]
    Conf --> Opp
    Opp --> Syn["n8n Workflow\nSynthesizer"]
    Syn --> Val["Schema, DAG & Secret\nValidator"]
    Val --> Store["SQLite HITL Queue +\nSHA-256 Audit Chain"]
    Store --> Sim["Local n8n DAG\nSimulator"]
    Store --> N8N["Live n8n Container\n(Docker Compose)"]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for platform selection trade-offs (n8n vs Temporal vs Apache Airflow) and subsystem details.

---

## 3. Visualizations (Actual Measured Data)

### Process Mining Bottlenecks & Conformance (`O2C`, `n=150`, `seed=42`)
![Process Mining Overview](docs/images/process_mining_overview.png)

### Scaling & Validation Reliability Benchmarks
![Benchmark Comparison](docs/images/benchmark_comparison.png)

---

## 4. Installation & Quick Start

### Prerequisites
- Python **3.12** (64-bit)
- Optional: Docker Desktop / Docker Compose (`v2+`) to run live `n8nio/n8n` + PostgreSQL containers

### Local Setup
```bash
git clone https://github.com/Saketh1966/processquill-n8n.git
cd processquill-n8n

# Create Python 3.12 virtual environment and install dependencies
uv venv --python 3.12 .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

uv pip install -e ".[dev]"
```

### CLI Examples
```bash
# Generate synthetic event log CSV
processquill generate --domain o2c --num-cases 150 --seed 42 --output data/sample_logs/o2c_sample.csv

# Discover bottlenecks & conformance rate via PM4Py
processquill mine --domain o2c --num-cases 60

# Synthesize & validate an importable n8n workflow JSON
processquill synthesize --domain o2c --num-cases 150 --output automation/workflows/custom_o2c.json

# Validate any n8n workflow JSON file
processquill validate automation/workflows/02_conformance_gate_remediation.json

# Simulate fault recovery (transient failures + retry policy)
processquill simulate --domain o2c --transient-failures 2
```

### Run FastAPI Backend & Streamlit Studio
```bash
# Terminal 1: FastAPI API (http://127.0.0.1:8000/docs)
uvicorn processquill.api.app:app --host 127.0.0.1 --port 8000

# Terminal 2: Streamlit Interactive Dashboard (http://127.0.0.1:8501)
streamlit run frontend/app.py --server.port 8501
```

### Run with Live n8n & PostgreSQL (Docker Compose)
```bash
docker compose up --build
# n8n UI: http://localhost:5678  |  FastAPI: http://localhost:8000/docs  |  UI: http://localhost:8501
```
Import any workflow from [automation/workflows/](automation/workflows/) (`01_event_log_ingestion_mining.json`, `02_conformance_gate_remediation.json`, `03_o2c_optimized_bottleneck_workflow.json`, `04_itsm_rework_auto_triage.json`). See [automation/README.md](automation/README.md).

---

## 5. Verified Test & Benchmark Results

### Automated Quality & Tests (Observed Local Run)
- **Ruff Linter (`ruff check .`):** `All checks passed!` (0 errors)
- **Pytest (`pytest -v --cov=src/processquill --cov-report=term-missing`):** **15 passed** in `17.41s`, **92% total branch+statement coverage** across `src/processquill`
- **Native n8n Workflows (`processquill validate`):** All **4/4** JSON workflows in `automation/workflows/` passed with `is_valid: true` and `score: 100.0`
- **Live FastAPI Probe (`uvicorn`):** `GET /health` returned `{"status":"ok","version":"0.1.0","simulate_only":true,"datasets":0,"workflows":0}`

### Benchmark 1: PM4Py Discovery & Conformance Scaling (`O2C`, `seed=42`)
Measured via `python benchmarks/run_benchmarks.py` (`benchmarks/results/benchmark_summary.json`):

| Cases | Events | Discovery (ms) | Conformance Replay (ms) | Peak Traced Memory (MB) | Deviation Precision | Deviation Recall | Deviation F1 | Mean Trace Fitness |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 50 | 405 | 150.92 | 193.17 | 2.002 | 1.0000 | 1.0000 | 1.0000 | 0.9434 |
| 150 | 1,196 | 129.62 | 67.23 | 0.817 | 1.0000 | 1.0000 | 1.0000 | 0.9506 |
| 500 | 4,000 | 264.39 | 150.95 | 2.466 | 1.0000 | 1.0000 | 1.0000 | 0.9534 |
| 1,500 | 12,044 | 781.39 | 511.40 | 7.271 | 1.0000 | 1.0000 | 1.0000 | 0.9521 |

### Benchmark 2: ProcessQuill Validated Synthesis vs Naive Unvalidated Baseline
| Approach | Workflows Tested | Schema/DAG Valid Rate | Mean Validation Score | Transient Retry Recovery Rate | Duplicate Event Prevention Rate | DLQ Capture Rate |
|---|---:|---:|---:|---:|---:|---:|
| **Naive Unvalidated Baseline** | 4 | 0.0% | 50.0 / 100 | 0.0% | 0.0% | 0.0% |
| **ProcessQuill Validated Synthesis** | 5 | **100.0%** | **100.0 / 100** | **100.0%** | **100.0%** | **100.0%** |

---

## 6. Known Limitations & Future Enhancements

- **Live n8n Execution:** Docker Compose definitions for `n8nio/n8n` + `postgres` are included, while automated CI tests verify workflow topology, retry recovery, idempotency, and DLQ routing via `LocalN8nSimulator` because Docker Desktop daemon execution is not active in this sandbox.
- **SQLite Storage Scope:** Default local persistence uses SQLite (`data/runtime/processquill.db`) for zero-config startup; multi-worker deployments should migrate event storage to PostgreSQL or DuckDB.
- **Optional LLM Explanation Layer:** Future enhancement can add optional local Ollama summarization of conformance root causes constrained behind ProcessQuill's deterministic validation gate.

---

## 7. Additional Documentation

- [System Architecture & Platform Trade-Offs](ARCHITECTURE.md)
- [Security Controls & Threat Model](SECURITY.md)
- [Portfolio Novelty Audit](NOVELTY_AUDIT.md)
- [Career & Technical Interview Guide](CAREER.md)
- [REST API Reference](docs/api_reference.md)
- [CI Workflow Reference](docs/ci_workflow.yml) (copy to `.github/workflows/ci.yml` when pushing with `workflow` OAuth scope)
