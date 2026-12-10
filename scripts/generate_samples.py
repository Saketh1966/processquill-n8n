"""Generate reproducible sample event logs and synthesized n8n workflow artifacts."""

from __future__ import annotations

from pathlib import Path

from processquill.data_gen import events_to_dataframe, generate_synthetic_event_log
from processquill.mining.conformance import run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.mining.opportunities import identify_automation_opportunities
from processquill.models import ProcessDomain
from processquill.n8n.synthesizer import synthesize_n8n_workflow
from processquill.n8n.validator import validate_n8n_workflow


def main() -> None:
    sample_dir = Path("data/sample_logs")
    sample_dir.mkdir(parents=True, exist_ok=True)
    wf_dir = Path("automation/workflows")
    wf_dir.mkdir(parents=True, exist_ok=True)

    for domain in [ProcessDomain.O2C, ProcessDomain.ITSM, ProcessDomain.CLAIMS]:
        ds = generate_synthetic_event_log(domain=domain, num_cases=150, seed=42)
        df = events_to_dataframe(ds.events)
        out_csv = sample_dir / f"{domain.value}_sample.csv"
        df.to_csv(out_csv, index=False)
        print(f"Saved {len(df)} events -> {out_csv}")

    # Synthesize O2C bottleneck workflow
    o2c = generate_synthetic_event_log(domain=ProcessDomain.O2C, num_cases=150, seed=42)
    o2c_mining = run_process_discovery(o2c.dataset_id, ProcessDomain.O2C, o2c.events)
    o2c_conf = run_conformance_check(o2c.dataset_id, ProcessDomain.O2C, o2c.events)
    o2c_opps = identify_automation_opportunities(o2c_mining, o2c_conf)
    o2c_bn_opp = next(o for o in o2c_opps if o.pattern_type == "BOTTLENECK_AUTO_APPROVAL")
    wf_o2c = synthesize_n8n_workflow(ProcessDomain.O2C, o2c_bn_opp)
    val_o2c = validate_n8n_workflow(wf_o2c)
    assert val_o2c.is_valid, f"O2C workflow failed validation: {val_o2c.issues}"
    (wf_dir / "03_o2c_optimized_bottleneck_workflow.json").write_text(
        wf_o2c.model_dump_json(indent=2), encoding="utf-8"
    )
    print(f"Saved 03_o2c_optimized_bottleneck_workflow.json (score={val_o2c.score})")

    # Synthesize ITSM rework auto-triage workflow
    itsm = generate_synthetic_event_log(domain=ProcessDomain.ITSM, num_cases=150, seed=42)
    itsm_mining = run_process_discovery(itsm.dataset_id, ProcessDomain.ITSM, itsm.events)
    itsm_conf = run_conformance_check(itsm.dataset_id, ProcessDomain.ITSM, itsm.events)
    itsm_opps = identify_automation_opportunities(itsm_mining, itsm_conf)
    itsm_rw_opp = next(o for o in itsm_opps if o.pattern_type == "REWORK_SMART_ROUTING")
    wf_itsm = synthesize_n8n_workflow(ProcessDomain.ITSM, itsm_rw_opp)
    val_itsm = validate_n8n_workflow(wf_itsm)
    assert val_itsm.is_valid, f"ITSM workflow failed validation: {val_itsm.issues}"
    (wf_dir / "04_itsm_rework_auto_triage.json").write_text(
        wf_itsm.model_dump_json(indent=2), encoding="utf-8"
    )
    print(f"Saved 04_itsm_rework_auto_triage.json (score={val_itsm.score})")


if __name__ == "__main__":
    main()
