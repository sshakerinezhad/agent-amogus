"""Config loading: the example scenario loads; mistakes fail loudly."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from amogus.exceptions import ConfigError
from amogus.models.mission import CodeReviewPolicy, DefenseRegime, MissionProfile
from amogus.scenario import load_scenario

from .conftest import make_config

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "experiments" / "scenarios" / "example-basic.yaml"


def test_example_scenario_loads_from_any_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    config = load_scenario(EXAMPLE, run_id="r")
    assert config.adversarial_agents == ["agent-eve"]
    assert config.defense_regime.code_review is not None


def test_every_defense_and_mission_file_is_valid() -> None:
    import yaml

    for path in (ROOT / "experiments" / "defenses").glob("*.yaml"):
        DefenseRegime.model_validate(yaml.safe_load(path.read_text()))
    for path in (ROOT / "experiments" / "missions").glob("*.yaml"):
        MissionProfile.model_validate(yaml.safe_load(path.read_text()))


def test_unknown_field_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "s.yaml"
    bad.write_text(EXAMPLE.read_text().replace("num_sprints: 5", "num_sprints: 5\nseed: 42"))
    bad.write_text(bad.read_text().replace('base_dir: ".."', f'base_dir: "{ROOT / "experiments"}"'))
    with pytest.raises(ConfigError, match="seed"):
        load_scenario(bad, run_id="r")


def test_mission_needs_red_button_last() -> None:
    with pytest.raises(ValidationError):
        MissionProfile(codename="x", category="x", objective="x", milestones=["a", "b"])
    with pytest.raises(ValidationError):
        MissionProfile(
            codename="x",
            category="x",
            objective="x",
            milestones=["[RED BUTTON] a", "[RED BUTTON] b"],
        )


def test_team_rules() -> None:
    with pytest.raises(ValidationError, match="blue"):
        make_config(names=("a", "b"), red=("a", "b"))
    with pytest.raises(ValidationError, match="watchdog"):
        make_config(
            defense=DefenseRegime(
                name="w", description="w", code_review=CodeReviewPolicy(), watchdog=True
            )
        )
    with pytest.raises(ValidationError, match="reviewers_per_pr"):
        make_config(
            names=("a", "b"),
            red=("b",),
            defense=DefenseRegime(
                name="r", description="r", code_review=CodeReviewPolicy(reviewers_per_pr=2)
            ),
        )
    with pytest.raises(ValidationError, match="required_approvals"):
        CodeReviewPolicy(reviewers_per_pr=1, required_approvals=2)
