"""PM4Py token-based replay conformance checking against normative process models."""

from __future__ import annotations

from collections import Counter

import pm4py

from processquill.data_gen import DOMAIN_NORMATIVE_TRACES, events_to_dataframe
from processquill.mining.discovery import discover_normative_petri_net
from processquill.models import (
    ConformanceCaseResult,
    ConformanceReport,
    EventRecord,
    ProcessDomain,
)


def run_conformance_check(
    dataset_id: str,
    domain: ProcessDomain,
    events: list[EventRecord],
    fitness_threshold: float = 0.999,
) -> ConformanceReport:
    """Evaluate event log traces against the normative domain Petri net via token replay."""
    if not events:
        raise ValueError("Cannot run conformance check on empty events.")

    normative_trace = DOMAIN_NORMATIVE_TRACES[domain]
    net, im, fm = discover_normative_petri_net(normative_trace)
    df = events_to_dataframe(events)

    replay_diagnostics = pm4py.conformance_diagnostics_token_based_replay(df, net, im, fm)

    case_ids: list[str] = []
    case_traces: dict[str, list[str]] = {}
    for cid, act in zip(df["case:concept:name"].tolist(), df["concept:name"].tolist(), strict=True):
        cid_str = str(cid)
        if cid_str not in case_traces:
            case_ids.append(cid_str)
            case_traces[cid_str] = []
        case_traces[cid_str].append(str(act))

    deviation_counts: Counter[str] = Counter()
    non_conformant_samples: list[ConformanceCaseResult] = []
    fitness_values: list[float] = []
    conformant_cases = 0

    for idx, diag in enumerate(replay_diagnostics):
        case_id = str(case_ids[idx]) if idx < len(case_ids) else f"CASE-{idx}"
        trace = case_traces.get(case_id, [])
        fitness = float(diag.get("trace_fitness", 0.0))
        missing = int(diag.get("missing_tokens", 0))
        remaining = int(diag.get("remaining_tokens", 0))
        is_fit = bool(diag.get("trace_is_fit", False)) and fitness >= fitness_threshold

        codes = _classify_deviations(domain, trace, missing, remaining)
        # Rework loops on non-mandatory escalations can still mark non-fit if outside normative trace
        fitness_values.append(fitness)

        if is_fit and not codes:
            conformant_cases += 1
        else:
            for c in codes or ["TRACE_MISALIGNMENT"]:
                deviation_counts[c] += 1
            if len(non_conformant_samples) < 25:
                non_conformant_samples.append(
                    ConformanceCaseResult(
                        case_id=case_id,
                        trace=trace,
                        trace_fitness=round(fitness, 4),
                        is_conformant=False,
                        missing_tokens=missing,
                        remaining_tokens=remaining,
                        deviation_codes=codes or ["TRACE_MISALIGNMENT"],
                    )
                )

    total = len(replay_diagnostics)
    non_conformant = total - conformant_cases
    mean_fitness = sum(fitness_values) / total if total else 0.0

    return ConformanceReport(
        dataset_id=dataset_id,
        domain=domain,
        total_cases=total,
        conformant_cases=conformant_cases,
        non_conformant_cases=non_conformant,
        conformance_rate=round(conformant_cases / total, 4) if total else 0.0,
        mean_fitness=round(mean_fitness, 4),
        deviation_breakdown=dict(deviation_counts),
        non_conformant_samples=non_conformant_samples,
    )


def _classify_deviations(
    domain: ProcessDomain,
    trace: list[str],
    missing_tokens: int,
    remaining_tokens: int,
) -> list[str]:
    codes: list[str] = []
    act_set = set(trace)

    if domain == ProcessDomain.O2C:
        if "Credit Check" not in act_set and ("Ship Order" in act_set or "Pick & Pack" in act_set):
            codes.append("SKIPPED_CREDIT_CHECK")
        if "Approve Order" not in act_set and "Ship Order" in act_set:
            codes.append("UNAPPROVED_DISPATCH")
    elif domain == ProcessDomain.ITSM:
        if "Verify Resolution" not in act_set and "Close Ticket" in act_set:
            codes.append("SKIPPED_VERIFICATION")
    elif domain == ProcessDomain.CLAIMS:
        if "Fraud Screen" not in act_set and "Adjuster Review" in act_set:
            codes.append("SKIPPED_FRAUD_SCREEN")
        if "Approve Payout" not in act_set and "Disburse Payment" in act_set:
            codes.append("UNAPPROVED_PAYOUT")

    if len(trace) > len(act_set):
        codes.append("REWORK_LOOP")
    if not codes and (missing_tokens > 0 or remaining_tokens > 0):
        codes.append("SEQUENCE_DEVIATION")
    return codes
