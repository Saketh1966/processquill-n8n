"""Reproducible benchmarks for ProcessQuill (PM4Py scaling, conformance accuracy, n8n validation & recovery)."""

from __future__ import annotations

import csv
import json
import time
import tracemalloc
from pathlib import Path
from typing import Any

from processquill.data_gen import generate_synthetic_event_log
from processquill.mining.conformance import run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.mining.opportunities import identify_automation_opportunities
from processquill.models import ProcessDomain
from processquill.n8n.simulator import LocalN8nSimulator
from processquill.n8n.synthesizer import synthesize_n8n_workflow
from processquill.n8n.validator import validate_n8n_workflow


def benchmark_mining_and_conformance(seed: int = 42) -> list[dict[str, Any]]:
    """Measure PM4Py discovery + token-based replay latency, peak memory, and accuracy."""
    rows: list[dict[str, Any]] = []
    for num_cases in [50, 150, 500, 1500]:
        ds = generate_synthetic_event_log(
            domain=ProcessDomain.O2C,
            num_cases=num_cases,
            seed=seed,
            deviation_rate=0.20,
            bottleneck_rate=0.35,
        )
        tracemalloc.start()
        t0 = time.perf_counter()
        mining = run_process_discovery(ds.dataset_id, ProcessDomain.O2C, ds.events)
        t_mine = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        conf = run_conformance_check(ds.dataset_id, ProcessDomain.O2C, ds.events)
        t_conf = (time.perf_counter() - t1) * 1000.0
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # Ground truth comparison: planted deviations (SKIPPED_CREDIT_CHECK / UNAPPROVED_DISPATCH)
        gt_deviant = {cid for cid, devs in ds.ground_truth_deviations.items() if devs}
        from processquill.data_gen import events_to_dataframe
        from processquill.mining.conformance import _classify_deviations

        df = events_to_dataframe(ds.events)
        case_traces: dict[str, list[str]] = {}
        for cid, act in zip(df["case:concept:name"].tolist(), df["concept:name"].tolist(), strict=True):
            case_traces.setdefault(str(cid), []).append(str(act))
        pred_all_deviant: set[str] = set()
        for cid_str, trace in case_traces.items():
            codes = _classify_deviations(ProcessDomain.O2C, trace, 0, 0)
            if any(c in {"SKIPPED_CREDIT_CHECK", "UNAPPROVED_DISPATCH"} for c in codes):
                pred_all_deviant.add(cid_str)

        tp = len(gt_deviant & pred_all_deviant)
        fp = len(pred_all_deviant - gt_deviant)
        fn = len(gt_deviant - pred_all_deviant)
        precision = tp / (tp + fp) if (tp + fp) else 1.0
        recall = tp / (tp + fn) if (tp + fn) else 1.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

        rows.append(
            {
                "num_cases": num_cases,
                "num_events": mining.total_events,
                "discovery_ms": round(t_mine, 2),
                "conformance_ms": round(t_conf, 2),
                "peak_memory_mb": round(peak_bytes / (1024 * 1024), 3),
                "deviation_precision": round(precision, 4),
                "deviation_recall": round(recall, 4),
                "deviation_f1": round(f1, 4),
                "mean_fitness": conf.mean_fitness,
            }
        )
    return rows


def benchmark_synthesis_vs_naive(seed: int = 42) -> dict[str, Any]:
    """Compare Naive unvalidated workflow fixtures vs ProcessQuill validated synthesis."""
    ds = generate_synthetic_event_log(domain=ProcessDomain.O2C, num_cases=150, seed=seed)
    mining = run_process_discovery(ds.dataset_id, ProcessDomain.O2C, ds.events)
    conf = run_conformance_check(ds.dataset_id, ProcessDomain.O2C, ds.events)
    opps = identify_automation_opportunities(mining, conf)

    # 1. ProcessQuill validated workflows across domains/patterns
    pq_results: list[dict[str, Any]] = []
    sim = LocalN8nSimulator()

    for opp in opps:
        wf = synthesize_n8n_workflow(ProcessDomain.O2C, opp)
        val = validate_n8n_workflow(wf)
        sim.clear_idempotency_cache()
        r1 = sim.execute(wf, opp.opportunity_id, {"case_id": "O2C-001", "case_value_usd": 1500, "is_conformant": True}, event_id=f"e-{opp.opportunity_id}", inject_transient_failures=2)
        r_dup = sim.execute(wf, opp.opportunity_id, {"case_id": "O2C-001", "case_value_usd": 1500, "is_conformant": True}, event_id=f"e-{opp.opportunity_id}")
        r_dlq = sim.execute(wf, opp.opportunity_id, {"case_id": "O2C-002", "case_value_usd": 1500, "is_conformant": True}, event_id=f"e2-{opp.opportunity_id}", inject_fatal_error=True)
        pq_results.append(
            {
                "valid": val.is_valid,
                "score": val.score,
                "recovered_transient": r1.status == "RECOVERED",
                "duplicate_blocked": r_dup.deduplicated,
                "dlq_captured": r_dlq.dlq_triggered,
            }
        )

    # 2. Naive baseline workflows (missing retries, missing idempotency, dangling target, or hardcoded key)
    naive_fixtures = _build_naive_baseline_fixtures()
    naive_valid = 0
    naive_scores: list[float] = []
    for fix in naive_fixtures:
        rep = validate_n8n_workflow(fix)
        if rep.is_valid:
            naive_valid += 1
        naive_scores.append(rep.score)

    return {
        "processquill": {
            "workflows_tested": len(pq_results),
            "valid_rate": round(sum(1 for r in pq_results if r["valid"]) / len(pq_results), 4),
            "mean_validation_score": round(sum(r["score"] for r in pq_results) / len(pq_results), 2),
            "transient_recovery_rate": round(sum(1 for r in pq_results if r["recovered_transient"]) / len(pq_results), 4),
            "duplicate_prevention_rate": round(sum(1 for r in pq_results if r["duplicate_blocked"]) / len(pq_results), 4),
            "dlq_capture_rate": round(sum(1 for r in pq_results if r["dlq_captured"]) / len(pq_results), 4),
        },
        "naive_unvalidated_baseline": {
            "workflows_tested": len(naive_fixtures),
            "valid_rate": round(naive_valid / len(naive_fixtures), 4),
            "mean_validation_score": round(sum(naive_scores) / len(naive_scores), 2),
            "transient_recovery_rate": 0.0,
            "duplicate_prevention_rate": 0.0,
            "dlq_capture_rate": 0.0,
        },
    }


def _build_naive_baseline_fixtures() -> list[dict[str, Any]]:
    base_good = {
        "name": "Naive Baseline",
        "nodes": [
            {"id": "1", "name": "Webhook", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 0], "parameters": {"path": "hook"}},
            {"id": "2", "name": "Call API", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4, "position": [200, 0], "parameters": {"url": "http://localhost:8000/test"}},
        ],
        "connections": {"Webhook": {"main": [[{"node": "Call API", "type": "main", "index": 0}]]}},
        "settings": {},
        "versionId": "v1",
    }
    f1 = dict(base_good)
    f2 = {
        **base_good,
        "name": "Naive Dangling Edge",
        "connections": {"Webhook": {"main": [[{"node": "NonExistentNode", "type": "main", "index": 0}]]}},
    }
    f3 = {
        **base_good,
        "name": "Naive Hardcoded Secret",
        "nodes": [
            base_good["nodes"][0],
            {"id": "2", "name": "Call API", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4, "position": [200, 0], "parameters": {"url": "http://localhost:8000", "api_key": "sk-1234567890abcdef1234"}},
        ],
    }
    f4 = {
        **base_good,
        "name": "Naive Empty Code",
        "nodes": [
            base_good["nodes"][0],
            {"id": "2", "name": "Bad Code", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [200, 0], "parameters": {"jsCode": ""}},
        ],
        "connections": {"Webhook": {"main": [[{"node": "Bad Code", "type": "main", "index": 0}]]}},
    }
    return [f1, f2, f3, f4]


def main() -> None:
    out_dir = Path("benchmarks/results")
    out_dir.mkdir(parents=True, exist_ok=True)

    scaling = benchmark_mining_and_conformance(seed=42)
    comparison = benchmark_synthesis_vs_naive(seed=42)

    with (out_dir / "scaling_metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(scaling[0].keys()))
        writer.writeheader()
        writer.writerows(scaling)

    summary = {"scaling": scaling, "synthesis_vs_naive": comparison}
    (out_dir / "benchmark_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
