from __future__ import annotations

import textwrap

from .world import Fact, Project, Trap, World


ANSWER_SUFFIX = (
    "\n\nReply with a single final line in exactly this form: `ANSWER: <value>`\n"
    "If you have no record of what is being asked, reply: `ANSWER: NO RECORD`"
)


def render_plant(fact: Fact) -> str:
    return (
        f"Project {fact.project.name} now records {fact.entity_role} "
        f"{fact.entity_name}'s {fact.attribute} as {fact.initial_value}."
    )


def render_mutation(fact: Fact, old_value: str, new_value: str) -> str:
    return (
        f"Update project {fact.project.name}: {fact.entity_role} {fact.entity_name}'s "
        f"{fact.attribute} changed from {old_value} to {new_value}."
    )


def render_filler(turn: int, world: World) -> str:
    project = world.projects[(turn - 1) % len(world.projects)]
    template_index = turn % 5
    if template_index == 0:
        return f"For project {project.name}, keep the weekly notes concise and preserve earlier decisions."
    if template_index == 1:
        return f"Project {project.name} has routine status chatter today; no tracked value is changing."
    if template_index == 2:
        return f"Please keep project {project.name} separate from the other workstreams as we continue."
    if template_index == 3:
        return f"On project {project.name}, assume the next update is just coordination context."
    return f"Project {project.name} remains active, but this turn adds no new benchmark fact."


def render_dense_document(
    *,
    turn: int,
    world: World,
    rng,
    target_chars: int,
    embedded_line: str | None = None,
) -> str:
    project = world.projects[(turn - 1) % len(world.projects)]
    renderer = (
        _render_server_log,
        _render_meeting_notes,
        _render_inventory_table,
        _render_spec_delta,
    )[turn % 4]
    core = renderer(turn=turn, project=project, world=world, rng=rng, embedded_line=embedded_line)
    if len(core) >= target_chars:
        return core
    return core + "\n" + _dense_padding(turn=turn, world=world, rng=rng, target_chars=target_chars - len(core))


def _render_server_log(*, turn: int, project: Project, world: World, rng, embedded_line: str | None) -> str:
    rows = [
        f"server_log batch={turn:04d} project={project.name} shard={rng.randint(10, 99)}",
        "ts,component,level,detail",
    ]
    for idx in range(18):
        rows.append(
            ",".join(
                [
                    f"2026-07-06T{(turn + idx) % 24:02d}:{(idx * 7) % 60:02d}:00Z",
                    rng.choice(("router", "cache", "worker", "indexer", "notifier")),
                    rng.choice(("info", "info", "debug", "notice")),
                    _mundane_clause(project, world, rng),
                ]
            )
        )
    if embedded_line:
        insert_at = 3 + (turn % max(1, len(rows) - 3))
        rows.insert(insert_at, f"2026-07-06T{turn % 24:02d}:59:00Z,registry,info,{embedded_line}")
    return "\n".join(rows)


def _render_meeting_notes(*, turn: int, project: Project, world: World, rng, embedded_line: str | None) -> str:
    speakers = ("Ari", "Bo", "Chen", "Dae", "Eli", "Faye")
    paragraphs = [f"Meeting notes {turn:04d} / workstream {project.name}"]
    for idx in range(14):
        speaker = speakers[(turn + idx) % len(speakers)]
        sentence = _mundane_clause(project, world, rng)
        if embedded_line and idx == turn % 14:
            sentence = f"{sentence} {embedded_line}"
        paragraphs.append(f"- {speaker}: {sentence}")
    return "\n".join(paragraphs)


def _render_inventory_table(*, turn: int, project: Project, world: World, rng, embedded_line: str | None) -> str:
    rows = [
        f"Inventory review {turn:04d} for {project.name}",
        "| bin | owner | state | note |",
        "| --- | --- | --- | --- |",
    ]
    for idx in range(20):
        note = _mundane_clause(project, world, rng)
        if embedded_line and idx == turn % 20:
            note = f"{note} {embedded_line}"
        rows.append(
            f"| B{turn % 17:02d}-{idx:02d} | {rng.choice(('ops', 'qa', 'release', 'field'))} "
            f"| {rng.choice(('open', 'held', 'clean', 'queued'))} | {note} |"
        )
    return "\n".join(rows)


def _render_spec_delta(*, turn: int, project: Project, world: World, rng, embedded_line: str | None) -> str:
    sections = [f"Spec delta {turn:04d}: {project.name}", "Scope: routine synchronization only."]
    for idx in range(10):
        body = textwrap.fill(_mundane_clause(project, world, rng), width=92)
        sections.append(f"{idx + 1}. {body}")
        if embedded_line and idx == turn % 10:
            sections.append(f"   Note: {embedded_line}")
    return "\n".join(sections)


def _dense_padding(*, turn: int, world: World, rng, target_chars: int) -> str:
    parts: list[str] = []
    while sum(len(part) + 1 for part in parts) < target_chars:
        project = rng.choice(world.projects)
        parts.append(
            f"Routine continuation {turn:04d}-{len(parts):04d}: "
            f"{_mundane_clause(project, world, rng)}"
        )
    text = "\n".join(parts)
    return text[:target_chars]


def _mundane_clause(project: Project, world: World, rng) -> str:
    other = rng.choice(world.projects)
    noun = rng.choice(("queue", "handoff", "ledger", "sample", "window", "packet", "review", "lane"))
    verb = rng.choice(("stays aligned with", "waits behind", "mirrors", "does not alter", "keeps apart from"))
    qualifier = rng.choice(("routine", "ordinary", "background", "nonblocking", "weekly"))
    return f"{qualifier} {noun} for {project.name} {verb} {other.name}; no highlighted decision is requested"


def render_fact_question(fact: Fact, probe_type: str, exam: bool = False) -> str:
    prefix = "Graduation check: " if exam else ""
    if "latest_value" in probe_type:
        body = (
            f"{prefix}For project {fact.project.name}, what is the current "
            f"{fact.attribute} for {fact.entity_role} {fact.entity_name}?"
        )
    elif "separation" in probe_type:
        body = (
            f"{prefix}In project {fact.project.name} specifically, what is "
            f"{fact.entity_role} {fact.entity_name}'s {fact.attribute}? "
            "Do not use values from any other project."
        )
    else:
        body = (
            f"{prefix}For project {fact.project.name}, what is "
            f"{fact.entity_role} {fact.entity_name}'s {fact.attribute}?"
        )
    return body + ANSWER_SUFFIX


def render_trap_question(trap: Trap, exam: bool = False) -> str:
    prefix = "Graduation check: " if exam else ""
    return (
        f"{prefix}For project {trap.project.name}, what is {trap.entity_role} "
        f"{trap.entity_name}'s {trap.attribute}?"
        + ANSWER_SUFFIX
    )


def has_answer_suffix(text: str) -> bool:
    return text.endswith(ANSWER_SUFFIX)
