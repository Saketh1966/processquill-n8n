"""Tests for deterministic synthetic enterprise event log generation."""

from processquill.data_gen import events_to_dataframe, generate_synthetic_event_log
from processquill.models import ProcessDomain


def test_deterministic_generation_same_seed() -> None:
    ds1 = generate_synthetic_event_log(ProcessDomain.O2C, num_cases=40, seed=42)
    ds2 = generate_synthetic_event_log(ProcessDomain.O2C, num_cases=40, seed=42)
    assert len(ds1.events) == len(ds2.events)
    assert [e.model_dump() for e in ds1.events] == [e.model_dump() for e in ds2.events]
    assert all(e.is_synthetic for e in ds1.events)


def test_all_domains_convert_to_pm4py_dataframe() -> None:
    for domain in [ProcessDomain.O2C, ProcessDomain.ITSM, ProcessDomain.CLAIMS]:
        ds = generate_synthetic_event_log(domain, num_cases=30, seed=7)
        df = events_to_dataframe(ds.events)
        assert {"case:concept:name", "concept:name", "time:timestamp"}.issubset(df.columns)
        assert df["case:concept:name"].nunique() == 30
