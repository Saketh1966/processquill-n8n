"""Typer CLI for ProcessQuill."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from processquill.models import ProcessDomain
from processquill.n8n.validator import validate_n8n_workflow

app = typer.Typer(help="ProcessQuill — Process Mining & Validated n8n Workflow CLI")
console = Console()


@app.command()
def generate(
    domain: ProcessDomain = ProcessDomain.O2C,
    num_cases: int = 150,
    seed: int = 42,
    output: Path = Path("data/sample_logs/o2c_sample.csv"),
) -> None:
    """Generate a reproducible synthetic event log CSV."""
    from processquill.data_gen import events_to_dataframe, generate_synthetic_event_log

    ds = generate_synthetic_event_log(domain=domain, num_cases=num_cases, seed=seed)
    df = events_to_dataframe(ds.events)
    output.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output, index=False)
    console.print(f"[green]Generated {len(ds.events)} events ({num_cases} cases) -> {output}[/green]")


@app.command()
def mine(
    domain: ProcessDomain = ProcessDomain.O2C,
    num_cases: int = 150,
    seed: int = 42,
) -> None:
    """Run PM4Py process discovery, bottleneck scoring, and conformance checking."""
    from processquill.data_gen import generate_synthetic_event_log
    from processquill.mining.conformance import run_conformance_check
    from processquill.mining.discovery import run_process_discovery
    from processquill.mining.opportunities import identify_automation_opportunities

    ds = generate_synthetic_event_log(domain=domain, num_cases=num_cases, seed=seed)
    mining = run_process_discovery(ds.dataset_id, domain, ds.events)
    conf = run_conformance_check(ds.dataset_id, domain, ds.events)
    opps = identify_automation_opportunities(mining, conf)

    table = Table(title=f"ProcessQuill Mining Report ({ds.dataset_id})")
    table.add_column("Activity")
    table.add_column("Events", justify="right")
    table.add_column("Mean Wait (m)", justify="right")
    table.add_column("Rework", justify="right")
    table.add_column("Bottleneck Score", justify="right")
    for m in mining.activity_metrics[:6]:
        table.add_row(
            m.activity,
            str(m.event_count),
            f"{m.mean_incoming_wait_minutes:.1f}",
            str(m.rework_count),
            f"{m.bottleneck_score:.1f}",
        )
    console.print(table)
    console.print(
        f"Conformance Rate: [bold]{conf.conformance_rate:.2%}[/bold] "
        f"(Mean Fitness: {conf.mean_fitness:.4f}) | Opportunities: {len(opps)}"
    )


@app.command()
def synthesize(
    domain: ProcessDomain = ProcessDomain.O2C,
    num_cases: int = 150,
    seed: int = 42,
    output: Path = Path("automation/workflows/synthesized_workflow.json"),
) -> None:
    """Synthesize and validate an importable n8n workflow JSON from mined bottlenecks."""
    from processquill.data_gen import generate_synthetic_event_log
    from processquill.mining.conformance import run_conformance_check
    from processquill.mining.discovery import run_process_discovery
    from processquill.mining.opportunities import identify_automation_opportunities
    from processquill.n8n.synthesizer import synthesize_n8n_workflow

    ds = generate_synthetic_event_log(domain=domain, num_cases=num_cases, seed=seed)
    mining = run_process_discovery(ds.dataset_id, domain, ds.events)
    conf = run_conformance_check(ds.dataset_id, domain, ds.events)
    opps = identify_automation_opportunities(mining, conf)
    wf = synthesize_n8n_workflow(domain, opps[0])
    val = validate_n8n_workflow(wf)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(wf.model_dump_json(indent=2), encoding="utf-8")
    console.print(f"Saved workflow -> {output} | valid={val.is_valid} score={val.score}")


@app.command()
def validate(workflow_file: Path) -> None:
    """Validate an n8n workflow JSON file."""
    data = json.loads(workflow_file.read_text(encoding="utf-8"))
    rep = validate_n8n_workflow(data)
    console.print_json(rep.model_dump_json(indent=2))
    if not rep.is_valid:
        raise typer.Exit(code=1)


@app.command()
def simulate(
    domain: ProcessDomain = ProcessDomain.O2C,
    transient_failures: int = 2,
) -> None:
    """Simulate a synthesized n8n workflow with fault injection and idempotency."""
    from processquill.data_gen import generate_synthetic_event_log
    from processquill.mining.conformance import run_conformance_check
    from processquill.mining.discovery import run_process_discovery
    from processquill.mining.opportunities import identify_automation_opportunities
    from processquill.n8n.simulator import LocalN8nSimulator
    from processquill.n8n.synthesizer import synthesize_n8n_workflow

    ds = generate_synthetic_event_log(domain=domain, num_cases=80, seed=42)
    mining = run_process_discovery(ds.dataset_id, domain, ds.events)
    conf = run_conformance_check(ds.dataset_id, domain, ds.events)
    opps = identify_automation_opportunities(mining, conf)
    wf = synthesize_n8n_workflow(domain, opps[0])

    sim = LocalN8nSimulator()
    res = sim.execute(
        wf,
        workflow_id="cli-sim",
        payload={"case_id": "O2C-00001", "case_value_usd": 1800, "is_conformant": True},
        event_id="evt-cli-001",
        inject_transient_failures=transient_failures,
    )
    console.print_json(res.model_dump_json(indent=2))
