"""Generate reproducible visualization PNGs from actual ProcessQuill mining and benchmark data."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from processquill.data_gen import generate_synthetic_event_log
from processquill.mining.conformance import run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.models import ProcessDomain


def main() -> None:
    out_dir = Path("docs/images")
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Bottleneck & Conformance Overview (O2C seed=42)
    ds = generate_synthetic_event_log(ProcessDomain.O2C, num_cases=150, seed=42)
    mining = run_process_discovery(ds.dataset_id, ProcessDomain.O2C, ds.events)
    conf = run_conformance_check(ds.dataset_id, ProcessDomain.O2C, ds.events)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    acts = [m.activity for m in reversed(mining.activity_metrics)]
    scores = [m.bottleneck_score for m in reversed(mining.activity_metrics)]
    waits = [m.mean_incoming_wait_minutes for m in reversed(mining.activity_metrics)]

    colors = ["#ef4444" if s >= 60 else "#f59e0b" if s >= 35 else "#3b82f6" for s in scores]
    ax1.barh(acts, scores, color=colors)
    ax1.set_title("O2C Activity Bottleneck Score [0-100]")
    ax1.set_xlabel("Heuristic Bottleneck Priority Score")
    for idx, (s, w) in enumerate(zip(scores, waits, strict=True)):
        ax1.text(s + 1.2, idx, f"{s:.1f} ({w:.0f}m)", va="center", fontsize=8)
    ax1.set_xlim(0, 118)

    devs = conf.deviation_breakdown or {"CONFORMANT": conf.conformant_cases}
    labels = list(devs.keys()) + ["CONFORMANT"]
    vals = list(devs.values()) + [conf.conformant_cases]
    bar_colors = ["#ef4444"] * len(devs) + ["#10b981"]
    ax2.bar(labels, vals, color=bar_colors)
    ax2.set_title(f"Token-Based Replay Conformance (Rate: {conf.conformance_rate:.1%})")
    ax2.set_ylabel("Cases")
    ax2.tick_params(axis="x", rotation=18)

    plt.tight_layout()
    plt.savefig(out_dir / "process_mining_overview.png", dpi=150)
    plt.close(fig)

    # 2. Benchmark Charts (if benchmark_summary.json exists)
    summary_path = Path("benchmarks/results/benchmark_summary.json")
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        scaling = summary["scaling"]
        comp = summary["synthesis_vs_naive"]

        fig2, (bx1, bx2) = plt.subplots(1, 2, figsize=(13, 5))
        cases = [r["num_cases"] for r in scaling]
        disc_ms = [r["discovery_ms"] for r in scaling]
        conf_ms = [r["conformance_ms"] for r in scaling]

        bx1.plot(cases, disc_ms, marker="o", label="PM4Py Discovery (ms)", linewidth=2)
        bx1.plot(cases, conf_ms, marker="s", label="Token Replay Conformance (ms)", linewidth=2)
        bx1.set_title("PM4Py Discovery & Conformance Scaling")
        bx1.set_xlabel("Number of Cases")
        bx1.set_ylabel("Wall Time (ms)")
        bx1.grid(True, linestyle="--", alpha=0.4)
        bx1.legend()

        metrics = ["valid_rate", "transient_recovery_rate", "duplicate_prevention_rate", "dlq_capture_rate"]
        metric_labels = ["Schema/DAG Valid", "Transient Retry", "Dedup Blocked", "DLQ Capture"]
        pq_vals = [comp["processquill"][m] * 100 for m in metrics]
        nv_vals = [comp["naive_unvalidated_baseline"][m] * 100 for m in metrics]

        x = np.arange(len(metric_labels))
        width = 0.35
        bx2.bar(x - width / 2, nv_vals, width, label="Naive Baseline", color="#94a3b8")
        bx2.bar(x + width / 2, pq_vals, width, label="ProcessQuill Validated", color="#2563eb")
        bx2.set_xticks(x)
        bx2.set_xticklabels(metric_labels, rotation=15)
        bx2.set_ylim(0, 115)
        bx2.set_ylabel("Rate (%)")
        bx2.set_title("ProcessQuill Synthesis vs Naive Baseline")
        bx2.legend()

        plt.tight_layout()
        plt.savefig(out_dir / "benchmark_comparison.png", dpi=150)
        plt.close(fig2)

    print("Generated charts in", out_dir)


if __name__ == "__main__":
    main()
