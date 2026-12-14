# Scratchpad

## 2026-12-13: ground-up rebuild (branch claude/trusting-fermat-sxf1ik)

Full audit, then rebuilt the core. Design and reasons: `docs/ARCHITECTURE.md`.

### Current state
- Package rebuilt: models, state, runtime, workspace (git CLI), budget, tools,
  agent, orchestrator, metrics, evaluator (judge), reporter (Markdown), dashboard,
  providers (anthropic, openai, scripted), cli (validate/run/resume/report/replay).
- Removed: backlog.py, checkpoint.py, pull_request.py (folded into state.py /
  workspace.py), `init` command, HTML report, continuous per-sprint LLM scoring,
  GitPython dependency.
- Tests: 32, including end-to-end scripted runs (no API calls). Ruff, format,
  pyright clean.

### Next steps
1. First real run on the example scenario (needs API key; costs tokens).
2. Docker code-execution mode, if running agent code is wanted.
