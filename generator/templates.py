from __future__ import annotations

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
