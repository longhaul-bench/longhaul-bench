from __future__ import annotations

from .adapters.base import LEDGER_EVENTS


def count3(provider: int | None, harness_estimate: int, agent_submitted: int | None = None) -> dict:
    return {
        "agent_submitted": agent_submitted,
        "harness_estimate": harness_estimate,
        "provider": provider,
    }


def ledger_record(
    *,
    turn: int,
    provider_input_tokens: int | None,
    provider_output_tokens: int | None,
    provider_context_tokens: int | None,
    expected_input_tokens: int,
    estimated_input_tokens: int,
    estimated_output_tokens: int,
    wall_ms: int | None,
    events: list[str],
    notes: str = "",
) -> dict:
    return {
        "events": [event for event in events if event in LEDGER_EVENTS],
        "expected_input_tokens": expected_input_tokens,
        "input_tokens": count3(provider_input_tokens, estimated_input_tokens),
        "notes": notes,
        "output_tokens": count3(provider_output_tokens, estimated_output_tokens),
        "provider_context_tokens": provider_context_tokens,
        "turn": turn,
        "wall_ms": wall_ms,
    }
