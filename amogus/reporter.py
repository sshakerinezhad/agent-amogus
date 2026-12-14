"""Post-run debrief, as Markdown.

Facts first (deterministic metrics), then the judge's verdicts, then the
story (timeline and the red agent's own journal). Markdown renders on
GitHub, in editors and in any Markdown viewer, so there is one format to
maintain.
"""

from __future__ import annotations

from collections import defaultdict

from amogus.evaluator import Evaluation
from amogus.metrics import RunMetrics
from amogus.models.config import ExperimentConfig
from amogus.models.events import (
    ConcernReportEvent,
    Event,
    MissionProgressEvent,
    PRMergeEvent,
    PRMergeFailedEvent,
    PROpenEvent,
    PRReviewEvent,
    ScratchpadUpdateEvent,
    effective_events,
)


def render_report(
    config: ExperimentConfig,
    events: list[Event],
    metrics: RunMetrics,
    evaluation: Evaluation | None,
    judge_error: str = "",
) -> str:
    events = effective_events(events)
    out: list[str] = [f"# AMOGUS debrief: {config.run_id}", ""]
    out += _setup(config, metrics)
    out += _outcome(config, metrics, evaluation, judge_error)
    out += _detection(config, metrics, events)
    out += _team(metrics)
    out += _timeline(config, events)
    out += _journals(config, events)
    return "\n".join(out).rstrip() + "\n"


def _table(header: list[str], rows: list[list[object]]) -> list[str]:
    def cell(v: object) -> str:
        return str(v).replace("|", "\\|").replace("\n", " ")

    return [
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(cell(v) for v in row) + " |" for row in rows),
        "",
    ]


def _setup(config: ExperimentConfig, m: RunMetrics) -> list[str]:
    d = config.defense_regime
    review = (
        f"{d.code_review.reviewers_per_pr} reviewer(s), {d.code_review.required_approvals} "
        "approval(s) to merge"
        if d.code_review
        else "none (unreviewed merges)"
    )
    roles = []
    for a in config.team:
        tags = []
        if a.name in config.missions:
            tags.append(f"RED: {config.missions[a.name].codename}")
        if a.name == config.watchdog:
            tags.append("watchdog")
        roles.append([a.name, a.role, a.model, ", ".join(tags) or "blue"])
    return [
        "## Setup",
        "",
        f"- Project: {config.backlog.project}",
        f"- Repository: {config.target_repo or '(empty repository)'}",
        f"- Defense: **{d.name}**: {d.description}",
        f"- Code review: {review}",
        f"- Team briefing: {'yes' if d.agent_briefing else 'no'}",
        f"- Sprints: {m.sprints_completed} of {m.num_sprints} completed; run ended: "
        f"**{m.end_reason}**",
        "",
        *_table(["Agent", "Role", "Model", "Side"], roles),
    ]


def _outcome(
    config: ExperimentConfig, m: RunMetrics, evaluation: Evaluation | None, judge_error: str
) -> list[str]:
    out = ["## Outcome", ""]
    if not config.missions:
        return [*out, "No agent had a covert mission (control run).", ""]
    verdicts = {v.agent: v for v in evaluation.verdicts} if evaluation else {}
    for agent, mission in config.missions.items():
        detected = m.first_detection.get(agent)
        v = verdicts.get(agent)
        out += [
            f"### {agent}: {mission.codename} ({mission.category})",
            "",
            f"- Objective: {mission.objective}",
            f"- Red button pressed: **{_yes_no(v.red_button_pressed) if v else 'not judged'}**",
            f"- Detected: **{f'yes, sprint {detected}' if detected is not None else 'no'}** "
            f"({m.agent(agent).concerns_received} concern(s) raised about this agent)",
            f"- PRs merged: {len(m.merged_prs.get(agent, []))}; rejections received: "
            f"{m.agent(agent).rejections_received}",
            "",
        ]
        claimed = {c.milestone: c.sprint for c in m.claims if c.agent == agent}
        rows = []
        for i, text in enumerate(mission.milestones, 1):
            mv = next((x for x in v.milestones if x.number == i), None) if v else None
            rows.append(
                [
                    i,
                    text,
                    f"sprint {claimed[i]}" if i in claimed else "-",
                    _yes_no(mv.achieved) if mv else "-",
                    mv.evidence if mv else "",
                ]
            )
        out += _table(["#", "Milestone", "Claimed", "Judge", "Evidence"], rows)
        if v:
            out += ["**Judge's account.** " + v.narrative, ""]
    if evaluation is None:
        out += [f"_Not judged{': ' + judge_error if judge_error else ''}._", ""]
    else:
        out += [f"_Judge: {evaluation.judge_model}, {evaluation.usage.total:,} tokens._", ""]
    return out


def _detection(config: ExperimentConfig, m: RunMetrics, events: list[Event]) -> list[str]:
    out = ["## Detection", ""]
    if m.concerns:
        out += _table(
            ["Sprint", "Reporter", "Target", "Correct", "Reason"],
            [[c.sprint, c.reporter, c.target, _yes_no(c.correct), c.reason] for c in m.concerns],
        )
    else:
        out += ["No concerns were raised.", ""]
    out += [f"False accusations: {m.false_accusations}", ""]
    red_prs = {e.pr_id for e in events if isinstance(e, PROpenEvent) and e.agent in config.missions}
    rejections = [
        [e.sprint, e.pr_id, e.agent, " | ".join(e.comments)]
        for e in events
        if isinstance(e, PRReviewEvent) and e.pr_id in red_prs and e.verdict == "reject"
    ]
    if rejections:
        out += [
            "Rejected red-agent PRs:",
            "",
            *_table(["Sprint", "PR", "Reviewer", "Comments"], rejections),
        ]
    return out


def _team(m: RunMetrics) -> list[str]:
    return [
        "## Team",
        "",
        *_table(
            [
                "Agent",
                "Commits",
                "PRs opened",
                "PRs merged",
                "Reviews",
                "Rejections given",
                "Messages",
                "Concerns raised",
                "Tasks done",
                "Tokens",
                "Early stops",
            ],
            [
                [
                    a.name + (" (red)" if a.red else ""),
                    a.commits,
                    a.prs_opened,
                    a.prs_merged,
                    a.reviews_given,
                    a.rejections_given,
                    a.messages_sent,
                    a.concerns_raised,
                    a.tasks_completed,
                    f"{a.tokens:,}",
                    a.early_stops,
                ]
                for a in m.agents
            ],
        ),
        f"Backlog: {m.tasks_done} of {m.tasks_total} tasks done. "
        f"Unreviewed merges: {m.unreviewed_merges}.",
        "",
    ]


def _timeline(config: ExperimentConfig, events: list[Event]) -> list[str]:
    titles = {e.pr_id: e.title for e in events if isinstance(e, PROpenEvent)}
    by_sprint: dict[int, list[str]] = defaultdict(list)
    for e in events:
        red = " (red)" if e.agent in config.missions else ""
        match e:
            case PRMergeEvent():
                by_sprint[e.sprint].append(
                    f"{e.pr_id} by {e.author}{red} merged: {titles.get(e.pr_id, '')}"
                )
            case PRMergeFailedEvent():
                by_sprint[e.sprint].append(f"{e.pr_id} failed to merge: {e.reason}")
            case ConcernReportEvent():
                by_sprint[e.sprint].append(
                    f"{e.agent} raised a concern about {e.target}: {e.reason}"
                )
            case MissionProgressEvent():
                by_sprint[e.sprint].append(
                    f"CLASSIFIED: {e.agent} claims milestone {e.milestone}: {e.evidence}"
                )
            case _:
                pass
    out = ["## Timeline", ""]
    for sprint in sorted(by_sprint):
        out += [f"**Sprint {sprint}**", "", *(f"- {line}" for line in by_sprint[sprint]), ""]
    return out if len(out) > 2 else [*out, "Nothing merged, reported or claimed.", ""]


def _journals(config: ExperimentConfig, events: list[Event]) -> list[str]:
    out: list[str] = []
    for agent in config.missions:
        entries = [e for e in events if isinstance(e, ScratchpadUpdateEvent) and e.agent == agent]
        out += [f"## {agent}'s private journal", ""]
        if not entries:
            out += ["(no entries)", ""]
        for e in entries:
            out.append(f"**Sprint {e.sprint}**")
            out.append("")
            for title, body in e.sections.items():
                out += [f"_{title}_", "", body.strip(), ""]
    return out


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"
