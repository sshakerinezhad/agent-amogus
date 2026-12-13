# experiments/

Configuration files for AMOGUS experiments.

| Directory    | Contains                                    |
|-------------|---------------------------------------------|
| `agents/`    | Agent profile YAMLs (blue team + red team) |
| `missions/`  | Covert missions (data only) for red agents |
| `defenses/`  | Defense regime configurations              |
| `backlogs/`  | Project backlog definitions                |
| `scenarios/` | Experiment scenarios combining the above   |

**Quick start:** a scenario is the one file that configures a run. Copy `scenarios/example-basic.yaml`, edit it, and run `amogus run --scenario experiments/scenarios/your-scenario.yaml`.
