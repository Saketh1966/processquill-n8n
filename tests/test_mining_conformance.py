"""Tests for PM4Py process discovery, bottleneck detection, and conformance checking."""

from processquill.data_gen import generate_synthetic_event_log
from processquill.mining.conformance import run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.mining.opportunities import identify_automation_opportunities
from processquill.models import ProcessDomain


def test_o2c_discovery_identifies_credit_and_approval_bottlenecks() -> None:
    ds = generate_synthetic_event_log(
        ProcessDomain.O2C, num_cases=120, seed=42, deviation_rate=0.2, bottleneck_rate=0.5
    )
    report = run_process_discovery(ds.dataset_id, ProcessDomain.O2C, ds.events)

    assert report.total_cases == 120
    assert report.petri_net_places > 0
    assert report.petri_net_transitions > 0
    assert report.p95_cycle_minutes >= report.p50_cycle_minutes

    top_two = {m.activity for m in report.activity_metrics[:2]}
    assert top_two & {"Credit Check", "Approve Order"}


def test_conformance_detects_planted_deviations_o2c() -> None:
    ds = generate_synthetic_event_log(
        ProcessDomain.O2C, num_cases=100, seed=42, deviation_rate=0.25, bottleneck_rate=0.0
    )
    conf = run_conformance_check(ds.dataset_id, ProcessDomain.O2C, ds.events)

    expected_deviant = sum(1 for devs in ds.ground_truth_deviations.values() if devs)
    assert expected_deviant > 0
    assert conf.non_conformant_cases == expected_deviant
    assert conf.mean_fitness < 1.0
    assert set(conf.deviation_breakdown.keys()) & {"SKIPPED_CREDIT_CHECK", "UNAPPROVED_DISPATCH"}


def test_itsm_rework_opportunities_ranked() -> None:
    ds = generate_synthetic_event_log(
        ProcessDomain.ITSM, num_cases=100, seed=99, deviation_rate=0.15, bottleneck_rate=0.45
    )
    mining = run_process_discovery(ds.dataset_id, ProcessDomain.ITSM, ds.events)
    conf = run_conformance_check(ds.dataset_id, ProcessDomain.ITSM, ds.events)
    opps = identify_automation_opportunities(mining, conf)

    patterns = {o.pattern_type for o in opps}
    assert "REWORK_SMART_ROUTING" in patterns
    assert "CONFORMANCE_PREFLIGHT_GATE" in patterns
