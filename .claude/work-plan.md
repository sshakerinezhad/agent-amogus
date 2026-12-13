# Work Plan

The 2026-03 audit list (68 issues) is superseded: the modules it referred to
were rebuilt on 2026-12-13 (see `docs/ARCHITECTURE.md`). History is in
`.claude/changelog/2026-03-06-amogus-v1-implementation/` and git.

## Open

| Item | Why it matters |
|---|---|
| First real run of `example-basic.yaml` | Only scripted runs so far; real models will surface prompt and pacing issues |
| Docker `code_execution.mode` | `host_unsafe` runs red-agent code on the host; a container would make tests/linters safe |
| Repeat-run tooling (N runs per scenario, aggregate metrics) | Model outputs vary; comparisons need several runs per configuration |
