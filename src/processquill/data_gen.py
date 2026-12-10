"""Deterministic synthetic enterprise event log generator for ProcessQuill.

Generates Order-to-Cash (O2C), IT Service Management (ITSM), and Insurance Claims
event logs with controlled bottlenecks, rework loops, and conformance deviations
plus ground-truth deviation annotations for reproducible benchmarking.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd

from processquill.models import EventRecord, ProcessDomain


@dataclass(frozen=True)
class GeneratedDataset:
    dataset_id: str
    domain: ProcessDomain
    events: list[EventRecord]
    ground_truth_deviations: dict[str, list[str]]


DOMAIN_NORMATIVE_TRACES: dict[ProcessDomain, list[str]] = {
    ProcessDomain.O2C: [
        "Order Received",
        "Validate Customer",
        "Credit Check",
        "Approve Order",
        "Pick & Pack",
        "Ship Order",
        "Send Invoice",
        "Payment Received",
    ],
    ProcessDomain.ITSM: [
        "Ticket Created",
        "Auto Classify",
        "Assign L1 Support",
        "Diagnose Issue",
        "Apply Fix",
        "Verify Resolution",
        "Close Ticket",
    ],
    ProcessDomain.CLAIMS: [
        "Claim Submitted",
        "Verify Policy",
        "Fraud Screen",
        "Adjuster Review",
        "Approve Payout",
        "Disburse Payment",
        "Close Claim",
    ],
}


def generate_synthetic_event_log(
    domain: ProcessDomain = ProcessDomain.O2C,
    num_cases: int = 150,
    seed: int = 42,
    deviation_rate: float = 0.18,
    bottleneck_rate: float = 0.35,
) -> GeneratedDataset:
    """Generate a reproducible synthetic event log with planted bottlenecks and deviations."""
    rng = random.Random(seed)
    base_time = datetime(2026, 11, 1, 8, 0, 0, tzinfo=UTC)
    events: list[EventRecord] = []
    ground_truth: dict[str, list[str]] = {}

    for idx in range(1, num_cases + 1):
        case_id = f"{domain.value.upper()}-{idx:05d}"
        current_ts = base_time + timedelta(minutes=rng.randint(0, 14 * 24 * 60))
        is_deviant = rng.random() < deviation_rate
        has_bottleneck = rng.random() < bottleneck_rate
        deviations: list[str] = []

        if domain == ProcessDomain.O2C:
            case_events, deviations = _build_o2c_case(
                case_id, current_ts, rng, is_deviant, has_bottleneck
            )
        elif domain == ProcessDomain.ITSM:
            case_events, deviations = _build_itsm_case(
                case_id, current_ts, rng, is_deviant, has_bottleneck
            )
        else:
            case_events, deviations = _build_claims_case(
                case_id, current_ts, rng, is_deviant, has_bottleneck
            )

        events.extend(case_events)
        ground_truth[case_id] = deviations

    events.sort(key=lambda e: (e.timestamp, e.case_id))
    dataset_id = f"{domain.value}_n{num_cases}_s{seed}"
    return GeneratedDataset(
        dataset_id=dataset_id,
        domain=domain,
        events=events,
        ground_truth_deviations=ground_truth,
    )


def _build_o2c_case(
    case_id: str,
    ts: datetime,
    rng: random.Random,
    is_deviant: bool,
    has_bottleneck: bool,
) -> tuple[list[EventRecord], list[str]]:
    order_val = round(rng.uniform(450.0, 28_000.0), 2)
    deviations: list[str] = []
    steps: list[tuple[str, str, int, float]] = [
        ("Order Received", "erp_gateway", rng.randint(1, 5), 2.0),
        ("Validate Customer", "crm_bot", rng.randint(2, 12), 4.0),
    ]

    skip_credit = is_deviant and rng.random() < 0.55
    skip_approval = is_deviant and not skip_credit
    manual_rework = (not is_deviant) and has_bottleneck and rng.random() < 0.45

    if skip_credit:
        deviations.append("SKIPPED_CREDIT_CHECK")
    else:
        wait = rng.randint(95, 290) if has_bottleneck else rng.randint(5, 22)
        steps.append(("Credit Check", "finance_analyst", wait, 18.0))

    if skip_approval:
        deviations.append("UNAPPROVED_DISPATCH")
    else:
        wait = rng.randint(110, 340) if has_bottleneck else rng.randint(8, 30)
        steps.append(("Approve Order", "finance_manager", wait, 24.0))
        if manual_rework:
            steps.append(("Validate Customer", "crm_analyst", rng.randint(25, 65), 14.0))
            steps.append(("Approve Order", "finance_manager", rng.randint(20, 50), 18.0))

    steps.extend([
        ("Pick & Pack", "warehouse_ops", rng.randint(15, 45), 15.0),
        ("Ship Order", "logistics_carrier", rng.randint(20, 60), 12.0),
        ("Send Invoice", "billing_service", rng.randint(4, 15), 3.0),
        ("Payment Received", "payment_gateway", rng.randint(30, 180), 2.5),
    ])

    records: list[EventRecord] = []
    cur = ts
    for act, res, delta_min, cost in steps:
        cur = cur + timedelta(minutes=delta_min)
        records.append(
            EventRecord(
                case_id=case_id,
                activity=act,
                timestamp=cur,
                resource=res,
                department="order_to_cash",
                cost_usd=cost,
                sla_minutes=120.0,
                case_value_usd=order_val,
                is_synthetic=True,
            )
        )
    return records, deviations


def _build_itsm_case(
    case_id: str,
    ts: datetime,
    rng: random.Random,
    is_deviant: bool,
    has_bottleneck: bool,
) -> tuple[list[EventRecord], list[str]]:
    deviations: list[str] = []
    steps: list[tuple[str, str, int, float]] = [
        ("Ticket Created", "portal_intake", rng.randint(1, 3), 1.0),
        ("Auto Classify", "triage_service", rng.randint(1, 5), 1.5),
        ("Assign L1 Support", "l1_queue", rng.randint(35, 160) if has_bottleneck else rng.randint(4, 18), 8.0),
        ("Diagnose Issue", "l1_engineer", rng.randint(10, 35), 16.0),
    ]

    if has_bottleneck:
        # Ping-pong escalation rework loop
        steps.append(("Escalate L2", "l2_queue", rng.randint(80, 260), 22.0))
        steps.append(("Assign L1 Support", "l1_queue", rng.randint(20, 60), 12.0))
        steps.append(("Diagnose Issue", "l2_engineer", rng.randint(15, 45), 25.0))

    if is_deviant:
        deviations.append("SKIPPED_VERIFICATION")
        steps.append(("Apply Fix", "ops_engineer", rng.randint(10, 30), 18.0))
        steps.append(("Close Ticket", "l1_engineer", rng.randint(3, 10), 4.0))
    else:
        steps.append(("Apply Fix", "ops_engineer", rng.randint(10, 35), 18.0))
        steps.append(("Verify Resolution", "qa_analyst", rng.randint(12, 40), 12.0))
        steps.append(("Close Ticket", "service_desk", rng.randint(2, 8), 3.0))

    records: list[EventRecord] = []
    cur = ts
    for act, res, delta_min, cost in steps:
        cur = cur + timedelta(minutes=delta_min)
        records.append(
            EventRecord(
                case_id=case_id,
                activity=act,
                timestamp=cur,
                resource=res,
                department="it_operations",
                cost_usd=cost,
                sla_minutes=90.0,
                case_value_usd=0.0,
                is_synthetic=True,
            )
        )
    return records, deviations


def _build_claims_case(
    case_id: str,
    ts: datetime,
    rng: random.Random,
    is_deviant: bool,
    has_bottleneck: bool,
) -> tuple[list[EventRecord], list[str]]:
    claim_val = round(rng.uniform(600.0, 45_000.0), 2)
    deviations: list[str] = []
    steps: list[tuple[str, str, int, float]] = [
        ("Claim Submitted", "claims_portal", rng.randint(1, 5), 2.0),
        ("Verify Policy", "policy_engine", rng.randint(3, 12), 4.0),
    ]

    if is_deviant and rng.random() < 0.5:
        deviations.append("SKIPPED_FRAUD_SCREEN")
    else:
        steps.append(("Fraud Screen", "siu_scorer", rng.randint(5, 20), 6.0))

    wait = rng.randint(140, 420) if has_bottleneck else rng.randint(15, 45)
    steps.append(("Adjuster Review", "claims_adjuster", wait, 32.0))

    if is_deviant and not deviations:
        deviations.append("UNAPPROVED_PAYOUT")
    else:
        steps.append(("Approve Payout", "claims_supervisor", rng.randint(25, 110) if has_bottleneck else rng.randint(8, 25), 20.0))

    steps.extend([
        ("Disburse Payment", "ach_gateway", rng.randint(10, 35), 5.0),
        ("Close Claim", "claims_ops", rng.randint(2, 8), 2.0),
    ])

    records: list[EventRecord] = []
    cur = ts
    for act, res, delta_min, cost in steps:
        cur = cur + timedelta(minutes=delta_min)
        records.append(
            EventRecord(
                case_id=case_id,
                activity=act,
                timestamp=cur,
                resource=res,
                department="claims_processing",
                cost_usd=cost,
                sla_minutes=180.0,
                case_value_usd=claim_val,
                is_synthetic=True,
            )
        )
    return records, deviations


def events_to_dataframe(events: list[EventRecord]) -> pd.DataFrame:
    """Convert EventRecord list to PM4Py-formatted DataFrame."""
    rows: list[dict[str, Any]] = [
        {
            "case:concept:name": e.case_id,
            "concept:name": e.activity,
            "time:timestamp": pd.Timestamp(e.timestamp),
            "org:resource": e.resource,
            "department": e.department,
            "cost_usd": e.cost_usd,
            "sla_minutes": e.sla_minutes,
            "case_value_usd": e.case_value_usd,
            "is_synthetic": e.is_synthetic,
        }
        for e in events
    ]
    df = pd.DataFrame(rows)
    df["time:timestamp"] = pd.to_datetime(df["time:timestamp"], utc=True)
    return df.sort_values(["case:concept:name", "time:timestamp"]).reset_index(drop=True)
