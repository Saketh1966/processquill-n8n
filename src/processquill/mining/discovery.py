"""PM4Py-backed process discovery, DFG performance analysis, and bottleneck scoring."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pm4py

from processquill.data_gen import events_to_dataframe
from processquill.models import (
    ActivityMetric,
    DFGEdge,
    EventRecord,
    MiningReport,
    ProcessDomain,
    ProcessVariant,
)


def run_process_discovery(
    dataset_id: str,
    domain: ProcessDomain,
    events: list[EventRecord],
) -> MiningReport:
    """Discover DFG, Inductive Miner Petri net, variants, and bottlenecks via PM4Py."""
    if not events:
        raise ValueError("Cannot run process discovery on an empty event list.")

    df = events_to_dataframe(events)

    # 1. PM4Py DFG & Inductive Miner Petri net discovery
    dfg_freq, _, _ = pm4py.discover_dfg(df)
    perf_dfg, _, _ = pm4py.discover_performance_dfg(df)
    net, _im, _fm = pm4py.discover_petri_net_inductive(df)

    # 2. Compute exact transition durations & rework per case in a single linear pass
    # (df is already sorted by ["case:concept:name", "time:timestamp"])
    edge_durations: dict[tuple[str, str], list[float]] = defaultdict(list)
    activity_waits: dict[str, list[float]] = defaultdict(list)
    activity_counts: dict[str, int] = defaultdict(int)
    activity_cases: dict[str, set[str]] = defaultdict(set)
    activity_rework: dict[str, int] = defaultdict(int)
    case_cycles_min: list[float] = []
    variant_cases: dict[tuple[str, ...], list[float]] = defaultdict(list)

    case_col = df["case:concept:name"].tolist()
    act_col = df["concept:name"].tolist()
    ts_col = df["time:timestamp"].tolist()

    current_case: str | None = None
    case_acts: list[str] = []
    case_times: list[pd.Timestamp] = []

    def _flush_case(cid: str, acts: list[str], times: list[pd.Timestamp]) -> None:
        cycle_min = max(0.0, (times[-1] - times[0]).total_seconds() / 60.0)
        case_cycles_min.append(cycle_min)
        variant_cases[tuple(acts)].append(cycle_min)
        seen_in_case: set[str] = set()
        for idx, act in enumerate(acts):
            activity_counts[act] += 1
            activity_cases[act].add(cid)
            if act in seen_in_case:
                activity_rework[act] += 1
            seen_in_case.add(act)
            if idx > 0:
                delta_min = max(0.0, (times[idx] - times[idx - 1]).total_seconds() / 60.0)
                edge_durations[(acts[idx - 1], act)].append(delta_min)
                activity_waits[act].append(delta_min)

    for cid, act, ts_val in zip(case_col, act_col, ts_col, strict=True):
        cid_str = str(cid)
        if current_case is not None and cid_str != current_case:
            _flush_case(current_case, case_acts, case_times)
            case_acts = []
            case_times = []
        current_case = cid_str
        case_acts.append(str(act))
        case_times.append(ts_val)
    if current_case is not None and case_acts:
        _flush_case(current_case, case_acts, case_times)

    # 3. Assemble DFG edges combining PM4Py frequency/perf with P95 latency
    dfg_edges: list[DFGEdge] = []
    for (src, tgt), freq in sorted(dfg_freq.items(), key=lambda x: (-x[1], x[0])):
        durs = edge_durations.get((src, tgt), [])
        if durs:
            mean_min = float(np.mean(durs))
            p95_min = float(np.percentile(durs, 95))
        else:
            perf_entry = perf_dfg.get((src, tgt), {})
            mean_min = float(perf_entry.get("mean", 0.0)) / 60.0 if isinstance(perf_entry, dict) else 0.0
            p95_min = mean_min
        dfg_edges.append(
            DFGEdge(
                source=src,
                target=tgt,
                frequency=int(freq),
                mean_duration_minutes=round(mean_min, 2),
                p95_duration_minutes=round(p95_min, 2),
            )
        )

    total_cases = len(case_cycles_min)
    max_wait = max(
        (float(np.mean(w)) for w in activity_waits.values() if w),
        default=1.0,
    )
    max_rework = max(activity_rework.values(), default=1)

    activity_metrics: list[ActivityMetric] = []
    for act in sorted(activity_counts.keys()):
        waits = activity_waits.get(act, [])
        mean_wait = float(np.mean(waits)) if waits else 0.0
        p95_wait = float(np.percentile(waits, 95)) if waits else 0.0
        rework = activity_rework.get(act, 0)
        coverage = len(activity_cases[act]) / total_cases if total_cases else 0.0
        # Heuristic [0, 100] operational bottleneck index (wait + rework + coverage)
        wait_norm = mean_wait / max(max_wait, 1e-6)
        rework_norm = rework / max(max_rework, 1)
        bottleneck_score = round(100.0 * (0.60 * wait_norm + 0.25 * rework_norm + 0.15 * coverage), 2)
        activity_metrics.append(
            ActivityMetric(
                activity=act,
                event_count=activity_counts[act],
                case_coverage=round(coverage, 4),
                mean_incoming_wait_minutes=round(mean_wait, 2),
                p95_incoming_wait_minutes=round(p95_wait, 2),
                rework_count=rework,
                bottleneck_score=bottleneck_score,
            )
        )
    activity_metrics.sort(key=lambda m: -m.bottleneck_score)

    # 4. Top process variants
    sorted_variants = sorted(variant_cases.items(), key=lambda x: -len(x[1]))
    top_variants: list[ProcessVariant] = []
    for idx, (trace, cycles) in enumerate(sorted_variants[:10], start=1):
        top_variants.append(
            ProcessVariant(
                variant_id=f"V-{idx:02d}",
                trace=list(trace),
                case_count=len(cycles),
                share_pct=round(100.0 * len(cycles) / total_cases, 2) if total_cases else 0.0,
                mean_cycle_minutes=round(float(np.mean(cycles)), 2),
            )
        )

    cycles_arr = np.array(case_cycles_min, dtype=float)
    return MiningReport(
        dataset_id=dataset_id,
        domain=domain,
        total_cases=total_cases,
        total_events=len(events),
        unique_activities=len(activity_counts),
        unique_variants=len(variant_cases),
        mean_cycle_minutes=round(float(np.mean(cycles_arr)), 2),
        p50_cycle_minutes=round(float(np.percentile(cycles_arr, 50)), 2),
        p95_cycle_minutes=round(float(np.percentile(cycles_arr, 95)), 2),
        p99_cycle_minutes=round(float(np.percentile(cycles_arr, 99)), 2),
        petri_net_places=len(net.places),
        petri_net_transitions=len(net.transitions),
        petri_net_arcs=len(net.arcs),
        dfg_edges=dfg_edges,
        activity_metrics=activity_metrics,
        top_variants=top_variants,
        discovered_at=datetime.now(UTC),
    )


def discover_normative_petri_net(normative_trace: list[str]) -> tuple[object, object, object]:
    """Build a reference Petri net from a normative ordered trace via Inductive Miner."""
    base = pd.Timestamp("2026-01-01T00:00:00Z")
    rows = [
        {
            "case:concept:name": "NORMATIVE-REF-001",
            "concept:name": act,
            "time:timestamp": base + pd.Timedelta(minutes=idx * 5),
        }
        for idx, act in enumerate(normative_trace)
    ]
    ref_df = pd.DataFrame(rows)
    return pm4py.discover_petri_net_inductive(ref_df)
