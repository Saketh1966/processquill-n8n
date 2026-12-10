# ProcessQuill — Novelty & Portfolio Differentiation Audit

**GitHub Account Audited:** `https://github.com/Saketh1966` (30 repositories inspected on 2026-12-10)  
**Repository Name:** `processquill-n8n` (distinct from `processquill/processquill.github.io`, a pharmaceutical validation consultancy site)  
**Audit Verdict:** **PASS — 100% Novelty across Business Problem, Core Algorithms, and Automation Platform**

---

## 1. Comparison Against Closest Existing Repositories in `Saketh1966`

| Existing Repo | What It Does | Why ProcessQuill (`processquill-n8n`) Is Fundamentally Different |
|---|---|---|
| `vykoryn-lineage-engine` | Parses DuckDB SQL ASTs with SQLGlot into NetworkX column-level data lineage graphs and validates YAML data contracts for CI PR gates. | ProcessQuill operates on **temporal business event logs** (`case_id`, `activity`, `timestamp`), uses **PM4Py** (Inductive Miner Petri nets, Directly-Follows Graphs, token-based replay conformance, sojourn-time bottleneck discovery), and synthesizes **importable n8n workflow JSONs**. Zero SQL AST or warehouse contract overlap. |
| `datapilot` | Interactive single-table EDA profiling (CSV/Excel/Parquet), read-only NL2SQL, and AST-sandboxed Python snippets. | ProcessQuill performs **multi-case process discovery and conformance checking** against normative Petri net models and compiles operational workflows into **n8n**. |
| `agentforge` | Visual LangGraph drag-and-drop builder for LLM agent graphs with MCP tool calls. | ProcessQuill is **not** an LLM agent builder. It mines historical business process logs deterministically via PM4Py and generates **n8n** enterprise integration workflows (`webhook`, `postgres`, `code`, `if`, `httpRequest`, `errorTrigger`). |
| `api-sentinel` | Runtime HTTP API observability with Z-score latency anomaly detection and OpenTelemetry traces. | ProcessQuill analyzes **end-to-end business process traces** (Order-to-Cash, ITSM, Claims) for queue wait bottlenecks, rework ping-pong loops, and Petri-net conformance violations. |

## 2. New Capabilities Added to Portfolio
1. **PM4Py Process Mining & Conformance Checking:** Directly-Follows Graphs, Inductive Miner Petri nets, variant Pareto analysis, and token-based replay trace fitness.
2. **n8n Native Workflow Engineering:** Programmatic synthesis of importable n8n v2/v3 workflow JSONs (`executionOrder: "v1"`), strict schema/DAG/secret-safety validation, and deterministic fault/idempotency simulation.
3. **Enterprise Process Optimization Use Cases:** Order-to-Cash (O2C) credit/approval bottleneck compression, ITSM L1/L2 ping-pong rework elimination, and real-time pre-flight conformance gating.
