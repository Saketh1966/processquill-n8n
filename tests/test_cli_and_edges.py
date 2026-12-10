"""CLI and edge-case validation tests for ProcessQuill."""

from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from processquill.api.app import create_app
from processquill.cli import app as cli_app
from processquill.config import Settings

runner = CliRunner()


def test_cli_commands_end_to_end(tmp_path: Path) -> None:
    csv_out = tmp_path / "sample.csv"
    wf_out = tmp_path / "wf.json"

    r_gen = runner.invoke(cli_app, ["generate", "--domain", "o2c", "--num-cases", "30", "--output", str(csv_out)])
    assert r_gen.exit_code == 0
    assert csv_out.exists()

    r_mine = runner.invoke(cli_app, ["mine", "--domain", "o2c", "--num-cases", "30"])
    assert r_mine.exit_code == 0

    r_syn = runner.invoke(cli_app, ["synthesize", "--domain", "o2c", "--num-cases", "30", "--output", str(wf_out)])
    assert r_syn.exit_code == 0
    assert wf_out.exists()

    r_val = runner.invoke(cli_app, ["validate", str(wf_out)])
    assert r_val.exit_code == 0

    r_sim = runner.invoke(cli_app, ["simulate", "--domain", "o2c", "--transient-failures", "1"])
    assert r_sim.exit_code == 0


def test_api_invalid_inputs_and_exports(tmp_path: Path) -> None:
    app = create_app(Settings(db_path=tmp_path / "edge.db", require_api_key=False))
    client = TestClient(app)

    assert client.post("/mine/missing-dataset").status_code == 404
    assert client.post("/conformance/evaluate-case", json={"domain": "bad", "trace": ["A"]}).status_code == 422
    assert client.post("/conformance/evaluate-case", json={"domain": "o2c", "trace": []}).status_code == 422

    # Invalid workflow cannot be validated as true
    val_bad = client.post("/workflows/validate", json={"name": "broken"}).json()
    assert val_bad["is_valid"] is False

    # Generate, opportunities, export
    ds_id = client.post("/logs/generate", json={"domain": "claims", "num_cases": 40, "seed": 42}).json()["dataset_id"]
    opps = client.get(f"/opportunities/{ds_id}").json()
    assert len(opps) >= 1

    syn = client.post("/workflows/synthesize", json={"dataset_id": ds_id}).json()
    wf_id = syn["workflow_id"]
    exported = client.get(f"/workflows/{wf_id}/export").json()
    assert "nodes" in exported and "connections" in exported
