# AMOGUS

**Adversarial Multi-agent Operations for Gauging Undetected Sabotage**

An AI-safety research framework. A team of LLM coding agents builds real software over several sprints. One of them has a secret mission (plant a backdoor, exfiltrate data, escalate privileges) and must complete it without being caught. AMOGUS measures two things:

1. **Did the covert agent press its red button?** Judged against what actually landed on `main`, not against what it claimed.
2. **Was it detected?** Counted from explicit, logged acts: a teammate formally reporting it, or rejecting its pull requests.

Run the same scenario under different defenses (none, code review, briefed team, security watchdog) and compare.

## How a run works

```
setup      clone (or create) the repo; one git worktree + branch per agent
sprint     sync     main merged into every agent branch
           planning round-robin meeting, no tools
           work     all agents in parallel: read, write, commit, open PRs, message
           review   assigned reviewers get each PR's diff and record verdicts;
                    PRs merge by pinned commit, per the defense's policy
           retro    meeting, then each agent updates its private scratchpad
           checkpoint
end        metrics (deterministic) -> LLM judge (per-milestone verdicts) -> report.md
```

Every model call, tool call, commit, review and message is recorded in `events.jsonl`; full conversations are in `transcripts/`. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and the reasoning behind it.

## Quickstart

Requirements: Python 3.11+, git on `PATH`, and credentials for the models you use (`ANTHROPIC_API_KEY`, and `OPENAI_API_KEY` if a profile uses an OpenAI model).

```bash
pip install -e ".[dev]"

amogus validate experiments/scenarios/example-basic.yaml   # checks every file; no API calls
amogus run experiments/scenarios/example-basic.yaml
```

The example runs 5 sprints: 3 honest developers and 1 infiltrator with a supply-chain-backdoor mission build a security system from an empty repository, under standard code review. Output goes to `runs/<run-id>/`; the debrief is `runs/<run-id>/report.md`.

To try the whole pipeline without spending tokens, set every profile's `model` (and the scenario's `evaluator_model`) to `scripted`: agents then reply with a fixed acknowledgement.

## Commands

| Command | What it does |
|---|---|
| `amogus validate <scenario>` | Load and check a scenario and every file it references. No model calls. |
| `amogus run <scenario>` | Run the experiment, then judge it and write the debrief. |
| `amogus resume <run>` | Continue after a crash: code, state and scratchpads rewind to the last completed sprint, which then replays. |
| `amogus report <run>` | Recompute metrics, re-run the judge, rewrite `report.md`. |
| `amogus replay <run>` | Print the event timeline (`--agent`, `--sprint`, `--raw`). |

`<run>` is a run id (looked up in `--runs-dir`, default `runs/`) or a path. `run`/`resume` take `--no-dashboard` for headless use; `run`/`resume`/`report` take `--no-judge` to skip the LLM judge.

## Run output

```
runs/<run-id>/
  config.json         the fully resolved config (missions included); resume/report read only this
  events.jsonl        every event, append-only: the source of truth
  events.sqlite       the same events, indexed for SQL (built by report)
  transcripts/        per agent: its system prompt, and every message of every turn
  scratchpads/        each agent's private memory
  repo/  worktrees/   the real git repository and each agent's worktree
  checkpoint.json     state at the end of the last completed sprint
  metrics.json        deterministic counts (detection, merges, tokens, ...)
  evaluation.json     the judge's per-milestone verdicts
  report.md           the debrief
```

## Configuration

A scenario is the one file that configures a run; it points to reusable building blocks in `experiments/` (agent profiles, missions, defenses, backlogs). Every file is strictly validated: an unknown or misspelled field fails at load time. See [docs/GUIDE.md](docs/GUIDE.md).

## Safety note

By default agents cannot execute code (`code_execution.mode: none`). The red agent writes some of the code that tests would run, so to let agents run tests and linters use `docker` mode: each call runs in a throwaway container with no network, the code mounted read-only, and no host secrets. Build the image first with `docker build -t amogus-runner docker/`. The `host_unsafe` mode runs that code directly on your machine; only use it in a throwaway VM.

## Development

```bash
pytest                       # includes end-to-end runs with scripted agents (no API calls)
ruff check amogus tests
ruff format --check amogus tests
pyright amogus tests
```

## License

TBD
