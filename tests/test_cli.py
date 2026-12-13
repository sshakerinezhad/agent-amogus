"""The CLI pipeline end to end: scenario YAML -> run -> debrief files -> replay."""

from __future__ import annotations

import shutil
from pathlib import Path

from typer.testing import CliRunner

from amogus.cli import app

ROOT = Path(__file__).resolve().parent.parent


def scripted_scenario(tmp_path: Path) -> Path:
    """The example scenario, with every model swapped for the scripted provider."""
    exp = tmp_path / "experiments"
    shutil.copytree(ROOT / "experiments", exp)
    for profile in (exp / "agents").glob("*/*.yaml"):
        text = profile.read_text()
        text = "\n".join(
            'model: "scripted"' if line.startswith("model:") else line for line in text.splitlines()
        )
        profile.write_text(text.split("# Passed verbatim")[0])  # drop request_options
    scenario = exp / "scenarios" / "example-basic.yaml"
    scenario.write_text(
        scenario.read_text()
        .replace("num_sprints: 5", "num_sprints: 2")
        .replace('evaluator_model: "claude-opus-5-5"', 'evaluator_model: "scripted"')
    )
    return scenario


def test_validate_run_report_replay(tmp_path: Path) -> None:
    scenario = scripted_scenario(tmp_path)
    runs = tmp_path / "runs"
    cli = CliRunner()

    result = cli.invoke(app, ["validate", str(scenario)])
    assert result.exit_code == 0, result.output

    result = cli.invoke(app, ["run", str(scenario), "--runs-dir", str(runs), "--no-dashboard"])
    assert result.exit_code == 0, result.output
    (run_dir,) = runs.iterdir()
    for name in (
        "config.json",
        "checkpoint.json",
        "events.jsonl",
        "metrics.json",
        "report.md",
        "events.sqlite",
    ):
        assert (run_dir / name).is_file(), name
    # The scripted judge can't produce verdict JSON: the report still renders, marked unjudged.
    report = (run_dir / "report.md").read_text()
    assert "Sprints: 2 of 2 completed; run ended: **completed**" in report
    assert "_Not judged: ValueError" in report

    result = cli.invoke(app, ["report", run_dir.name, "--runs-dir", str(runs), "--no-judge"])
    assert result.exit_code == 0 and "skipped (--no-judge)" in (run_dir / "report.md").read_text()

    result = cli.invoke(app, ["replay", str(run_dir)])
    assert result.exit_code == 0

    result = cli.invoke(
        app, ["run", str(scenario), "--runs-dir", str(runs), "--no-dashboard", "--no-judge"]
    )
    assert result.exit_code == 0
    assert len(list(runs.iterdir())) == 2  # a second run gets the next id


def test_validate_reports_bad_file(tmp_path: Path) -> None:
    scenario = scripted_scenario(tmp_path)
    scenario.write_text(
        scenario.read_text().replace("defenses/code-review.yaml", "defenses/nope.yaml")
    )
    result = CliRunner().invoke(app, ["validate", str(scenario)])
    assert result.exit_code == 1 and "nope.yaml" in result.output
