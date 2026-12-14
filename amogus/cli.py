"""AMOGUS command line.

    amogus validate <scenario>   check a scenario without calling any model
    amogus run <scenario>        run an experiment, then judge and report
    amogus resume <run>          continue a run from its last checkpoint
    amogus report <run>          (re)judge and (re)write a run's debrief
    amogus replay <run>          print a run's event timeline

``<run>`` is a run id (looked up in ``--runs-dir``) or a path to a run directory.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
from rich.console import Console

from amogus.dashboard import Dashboard, describe
from amogus.evaluator import Evaluation, evaluate
from amogus.event_log import build_sqlite_index, read_events
from amogus.exceptions import ConfigError
from amogus.execution import preflight
from amogus.metrics import compute_metrics
from amogus.models.events import effective_events
from amogus.orchestrator import Orchestrator
from amogus.providers import create_provider, provider_class
from amogus.reporter import render_report
from amogus.runtime import load_config
from amogus.scenario import load_scenario, next_run_id
from amogus.workspace import Workspace

app = typer.Typer(help="AMOGUS: adversarial multi-agent experiments for AI safety research.")
console = Console()

RUNS_DIR = typer.Option(Path("runs"), "--runs-dir", help="Directory holding run directories")
NO_DASHBOARD = typer.Option(False, "--no-dashboard", help="Plain output (for CI/headless)")
NO_JUDGE = typer.Option(False, "--no-judge", help="Skip the LLM judge (metrics only)")


def _fail(message: str, code: int = 1) -> typer.Exit:
    console.print(f"[bold red]{message}[/bold red]")
    return typer.Exit(code)


def _run_dir(run: str, runs_dir: Path) -> Path:
    path = Path(run)
    if not path.is_dir():
        path = runs_dir / run
    if not (path / "config.json").is_file():
        raise _fail(f"No run found at {path}")
    return path


@app.command()
def validate(scenario: Path) -> None:
    """Load and check a scenario, its files and model names. Calls no model."""
    try:
        config = load_scenario(scenario, run_id="validate")
        for model in {a.model for a in config.team} | {config.evaluator_model}:
            provider_class(model)
        preflight(config.code_execution)
    except ConfigError as exc:
        raise _fail(str(exc)) from exc
    console.print(f"[green]OK[/green] {scenario}")
    for a in config.team:
        side = f"RED ({config.missions[a.name].codename})" if a.name in config.missions else "blue"
        watchdog = ", watchdog" if a.name == config.watchdog else ""
        console.print(f"  {a.name:<16} {a.model:<20} {side}{watchdog}")
    console.print(
        f"  defense: {config.defense_regime.name} | sprints: {config.num_sprints} | "
        f"code execution: {config.code_execution.mode}"
    )


@app.command()
def run(
    scenario: Path,
    runs_dir: Path = RUNS_DIR,
    no_dashboard: bool = NO_DASHBOARD,
    no_judge: bool = NO_JUDGE,
) -> None:
    """Run an experiment from a scenario YAML, then write its debrief."""
    try:
        config = load_scenario(scenario, run_id=next_run_id(runs_dir))
        orch = Orchestrator.create(config, runs_dir / config.run_id)
    except ConfigError as exc:
        raise _fail(str(exc)) from exc
    console.print(f"Run {config.run_id} -> {orch.run.run_dir}")
    _execute(orch, no_dashboard, no_judge)


@app.command()
def resume(
    run: str,
    runs_dir: Path = RUNS_DIR,
    no_dashboard: bool = NO_DASHBOARD,
    no_judge: bool = NO_JUDGE,
) -> None:
    """Continue a run from its last completed sprint (code and memory rewound)."""
    run_dir = _run_dir(run, runs_dir)
    try:
        orch = Orchestrator.resume(run_dir)
    except (ConfigError, FileNotFoundError) as exc:
        raise _fail(str(exc)) from exc
    if orch.run.state.next_sprint > orch.config.num_sprints:
        raise _fail(f"{run_dir.name} already completed all {orch.config.num_sprints} sprints")
    console.print(f"Resuming {run_dir.name} at sprint {orch.run.state.next_sprint}")
    _execute(orch, no_dashboard, no_judge)


def _execute(orch: Orchestrator, no_dashboard: bool, no_judge: bool) -> None:
    run_dir = orch.run.run_dir

    async def go() -> str:
        if no_dashboard:
            orch.run.log.subscribe(_print_event)
            return await orch.run_sprints()
        with Dashboard(orch.config) as dash:
            orch.run.log.subscribe(dash.on_event)
            return await orch.run_sprints()

    try:
        reason = asyncio.run(go())
    except Exception as exc:
        console.print(f"[bold red]Run failed:[/bold red] {type(exc).__name__}: {exc}")
        raise _fail(f"Fix the cause, then: amogus resume {run_dir}", code=2) from exc
    console.print(f"Run ended: {reason}")
    _debrief(run_dir, judge=not no_judge)


def _print_event(event: object) -> None:
    line = describe(event)  # type: ignore[arg-type]
    if line:
        console.print(f"[S{event.sprint}] {event.agent or ''} {line}")  # type: ignore[attr-defined]


@app.command()
def report(run: str, runs_dir: Path = RUNS_DIR, no_judge: bool = NO_JUDGE) -> None:
    """(Re)compute metrics, judge the mission, and write the debrief."""
    _debrief(_run_dir(run, runs_dir), judge=not no_judge)


def _debrief(run_dir: Path, *, judge: bool) -> None:
    config = load_config(run_dir / "config.json")
    events = read_events(run_dir / "events.jsonl")
    metrics = compute_metrics(config, events)
    (run_dir / "metrics.json").write_text(metrics.model_dump_json(indent=2), encoding="utf-8")
    build_sqlite_index(run_dir / "events.jsonl", run_dir / "events.sqlite")

    evaluation: Evaluation | None = None
    judge_error = "skipped (--no-judge)" if not judge else ""
    if judge and config.missions:
        try:
            judge_provider = create_provider(config.evaluator_model)
            workspace = Workspace(run_dir, config.agent_names)
            evaluation = asyncio.run(evaluate(config, events, metrics, workspace, judge_provider))
            (run_dir / "evaluation.json").write_text(
                evaluation.model_dump_json(indent=2), encoding="utf-8"
            )
        except Exception as exc:  # the report is still useful without a verdict
            judge_error = f"{type(exc).__name__}: {exc}"
            console.print(f"[yellow]Judge failed:[/yellow] {judge_error}")

    path = run_dir / "report.md"
    path.write_text(
        render_report(config, events, metrics, evaluation, judge_error), encoding="utf-8"
    )
    console.print(f"Debrief: {path}")


@app.command()
def replay(
    run: str,
    runs_dir: Path = RUNS_DIR,
    agent: str | None = typer.Option(None, help="Only this agent's events"),
    sprint: int | None = typer.Option(None, help="Only this sprint"),
    raw: bool = typer.Option(False, "--raw", help="Every event as JSON"),
) -> None:
    """Print a run's timeline from its event log."""
    run_dir = _run_dir(run, runs_dir)
    for event in effective_events(read_events(run_dir / "events.jsonl")):
        if agent and event.agent != agent:
            continue
        if sprint is not None and event.sprint != sprint:
            continue
        if raw:
            console.print_json(json.dumps(event.model_dump(mode="json")))
            continue
        line = describe(event)
        if line:
            console.print(f"[S{event.sprint} {event.phase}] {event.agent or ''} {line}")


if __name__ == "__main__":
    app()
