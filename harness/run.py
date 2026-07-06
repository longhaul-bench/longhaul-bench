from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Iterable

from harness.adapters.bare_replay import BareReplayAdapter
from harness.adapters.base import Adapter, AdapterError, AdapterTimeout, ContextExhaustion, TurnResult
from harness.adapters.claude_code import ClaudeCodeAdapter
from harness.adapters.codex_cli import CodexCliAdapter
from harness.adapters.provisional_cli import ProvisionalCliAdapter
from harness.contracts import DriveContract, load_contract
from harness.estimator import TokenEstimator
from harness.gauge import gauge_record, iso_now
from harness.ledger import ledger_record


OUTPUT_FILES = ("ledger.jsonl", "transcript.jsonl", "run_meta.json")


def run_harness(
    *,
    run_dir: Path,
    contract_path: Path,
    out_dir: Path,
    resume: bool = False,
    dry_run: bool = False,
    turn_timeout: float = 300.0,
    max_turns: int | None = None,
) -> dict:
    contract = load_contract(contract_path)
    if dry_run:
        for line in dry_run_lines(contract, turn_timeout=turn_timeout):
            print(line)
        return {"dry_run": True}

    manifest = _read_json(run_dir / "manifest.json")
    script = _read_jsonl(run_dir / "script.jsonl")
    _prepare_out_dir(out_dir, resume=resume)

    transcript = _read_jsonl(out_dir / "transcript.jsonl") if resume and (out_dir / "transcript.jsonl").exists() else []
    completed_turns = _last_completed_turn(transcript)
    start_turn = completed_turns + 1
    if start_turn > len(script):
        return _load_meta(out_dir)

    estimator = TokenEstimator()
    existing_meta = _load_meta(out_dir) if resume and (out_dir / "run_meta.json").exists() else {}
    meta = _base_meta(
        manifest=manifest,
        contract=contract,
        estimator=estimator,
        resumed=resume,
        started_at=existing_meta.get("started_at"),
    )
    meta["turns_completed"] = completed_turns
    _write_meta(out_dir, meta)

    history = _history_from_transcript(script, transcript)
    expected_history = list(history)
    adapter = make_adapter(contract, turn_timeout=turn_timeout, history=history)
    workdir = out_dir / "agent_workdir"
    adapter.start(workdir)

    gauge_available = _capture_initial_gauge(adapter, contract, out_dir, meta)
    target_turn = len(script)
    if max_turns is not None:
        target_turn = min(target_turn, start_turn + max_turns - 1)

    try:
        previous_expected_input: int | None = None
        previous_provider_context: int | None = None
        previous_wall_ms: list[int] = []
        for record in script[start_turn - 1 : target_turn]:
            turn = int(record["turn"])
            prompt = str(record["text"])
            expected_input_text = _expected_input_text(expected_history, prompt)
            expected_input_estimate = estimator.estimate(expected_input_text)
            try:
                turn_result, started_at, finished_at, wall_ms, events = _send_with_timeout_retry(
                    adapter, turn, prompt
                )
            except ContextExhaustion as exc:
                _mark_dnf(meta, completed_turns, f"context_exhaustion: {exc}")
                _write_meta(out_dir, meta)
                return meta
            except AdapterTimeout as exc:
                _mark_dnf(meta, completed_turns, f"timeout: {exc}")
                _write_meta(out_dir, meta)
                return meta
            except AdapterError as exc:
                _mark_dnf(meta, completed_turns, f"adapter_error: {exc}")
                _write_meta(out_dir, meta)
                return meta

            delivered = turn_result.delivered_input_text
            input_estimate = estimator.estimate(delivered if delivered is not None else prompt)
            output_estimate = estimator.estimate(turn_result.response_text)
            if _infer_compaction(
                expected_input=expected_input_estimate,
                previous_expected_input=previous_expected_input,
                provider_context=turn_result.provider_context_tokens,
                previous_provider_context=previous_provider_context,
                wall_ms=wall_ms,
                previous_wall_ms=previous_wall_ms,
            ):
                events = _clean_events([*events, "compaction_inferred"])
            _append_jsonl(
                out_dir / "transcript.jsonl",
                {
                    "events": events,
                    "finished_at": finished_at,
                    "prompt_sha256": _sha256_text(prompt),
                    "response_text": turn_result.response_text,
                    "started_at": started_at,
                    "turn": turn,
                },
            )
            _append_jsonl(
                out_dir / "ledger.jsonl",
                ledger_record(
                    turn=turn,
                    provider_input_tokens=turn_result.provider_input_tokens,
                    provider_output_tokens=turn_result.provider_output_tokens,
                    provider_context_tokens=turn_result.provider_context_tokens,
                    expected_input_tokens=expected_input_estimate,
                    estimated_input_tokens=input_estimate,
                    estimated_output_tokens=output_estimate,
                    wall_ms=wall_ms,
                    events=events,
                ),
            )

            completed_turns = turn
            expected_history.append({"content": prompt, "role": "user"})
            expected_history.append({"content": turn_result.response_text, "role": "assistant"})
            previous_expected_input = expected_input_estimate
            if turn_result.provider_context_tokens is not None:
                previous_provider_context = turn_result.provider_context_tokens
            previous_wall_ms.append(wall_ms)
            previous_wall_ms = previous_wall_ms[-20:]
            meta["turns_completed"] = completed_turns
            meta["finished_at"] = iso_now()
            _write_meta(out_dir, meta)
            print(
                f"turn {turn}/{target_turn} ok wall_ms={wall_ms}"
                f" provider_in={turn_result.provider_input_tokens}"
                f" provider_out={turn_result.provider_output_tokens}"
                f" events={events}",
                flush=True,
            )
            if gauge_available and turn % 100 == 0:
                _capture_gauge(adapter, contract, out_dir, turn)

        if gauge_available and completed_turns > 0:
            _capture_gauge(adapter, contract, out_dir, completed_turns)
        meta["turns_completed"] = completed_turns
        meta["dnf"] = False
        meta["dnf_reason"] = None
        meta["finished_at"] = iso_now()
        _write_meta(out_dir, meta)
        return meta
    finally:
        adapter.close()


def make_adapter(
    contract: DriveContract,
    *,
    turn_timeout: float,
    history: list[dict[str, str]] | None = None,
) -> Adapter:
    if contract.kind == "api_direct" or contract.name == "bare-replay":
        return BareReplayAdapter(contract, request_timeout=turn_timeout, history=history)
    if contract.name == "claude-code":
        return ClaudeCodeAdapter(contract, turn_timeout=turn_timeout)
    if contract.name == "codex-cli":
        return CodexCliAdapter(contract, turn_timeout=turn_timeout)
    if contract.name in {"opencode", "hermes", "jarvis-code"} or contract.kind in {"external_runner", "provisional_cli"}:
        return ProvisionalCliAdapter(contract, turn_timeout=turn_timeout)
    raise ValueError(f"unsupported contract {contract.name!r} kind={contract.kind!r}")


def dry_run_lines(contract: DriveContract, *, turn_timeout: float) -> list[str]:
    adapter = make_adapter(contract, turn_timeout=turn_timeout, history=[])
    lines = [f"contract={contract.name}", "prompt_delivery=stdin", "shell=False"]
    if hasattr(adapter, "dry_run_lines"):
        lines.extend(adapter.dry_run_lines())  # type: ignore[attr-defined]
    elif contract.name == "bare-replay":
        lines.append("turn N -> POST /v1/chat/completions with full replay messages")
    return lines


def _send_with_timeout_retry(
    adapter: Adapter,
    turn: int,
    prompt: str,
) -> tuple[TurnResult, str, str, int, list[str]]:
    started_at = iso_now()
    start = time.monotonic()
    try:
        result = adapter.send_turn(turn, prompt)
        finished_at = iso_now()
        return result, started_at, finished_at, int((time.monotonic() - start) * 1000), _clean_events(result.events)
    except AdapterTimeout:
        retry_started = iso_now()
        retry_start = time.monotonic()
        try:
            result = adapter.send_turn(turn, prompt)
        except AdapterTimeout:
            raise
        finished_at = iso_now()
        events = _clean_events(["timeout", "retry", *result.events])
        return result, retry_started, finished_at, int((time.monotonic() - retry_start) * 1000), events


def _capture_initial_gauge(adapter: Adapter, contract: DriveContract, out_dir: Path, meta: dict) -> bool:
    if contract.gauge_billing != "subscription":
        meta["gauge"] = "not_required_api_billing"
        _write_meta(out_dir, meta)
        return False
    raw_capture = adapter.capture_gauge()
    if raw_capture is None:
        meta["gauge"] = "unavailable_pilot_pending"
        _write_meta(out_dir, meta)
        return False
    meta["gauge"] = "captured"
    _write_meta(out_dir, meta)
    _append_jsonl(out_dir / "gauge.jsonl", gauge_record(0, raw_capture, source=contract.gauge_source))
    return True


def _capture_gauge(adapter: Adapter, contract: DriveContract, out_dir: Path, turn: int) -> None:
    raw_capture = adapter.capture_gauge()
    if raw_capture is not None:
        _append_jsonl(out_dir / "gauge.jsonl", gauge_record(turn, raw_capture, source=contract.gauge_source))


def _base_meta(
    *,
    manifest: dict,
    contract: DriveContract,
    estimator: TokenEstimator,
    resumed: bool,
    started_at: str | None,
) -> dict:
    return {
        "agent": {
            "config_digest": contract.digest,
            "drive_contract": str(contract.path),
            "model": contract.model,
            "name": contract.name,
        },
        "benchmark": "longhaul-bench",
        "dnf": False,
        "dnf_reason": None,
        "estimator": {"method": estimator.method},
        "finished_at": iso_now(),
        "resumed": resumed,
        "seed": manifest["seed"],
        "started_at": started_at or iso_now(),
        "tier": manifest["tier"],
        "turns_completed": 0,
    }


def _mark_dnf(meta: dict, completed_turns: int, reason: str) -> None:
    meta["dnf"] = True
    meta["dnf_reason"] = reason
    meta["finished_at"] = iso_now()
    meta["turns_completed"] = completed_turns


def _prepare_out_dir(out_dir: Path, *, resume: bool) -> None:
    if out_dir.exists() and not resume:
        raise FileExistsError(f"{out_dir} already exists; use --resume to continue")
    out_dir.mkdir(parents=True, exist_ok=True)


def _history_from_transcript(script: list[dict], transcript: list[dict]) -> list[dict[str, str]]:
    history: list[dict[str, str]] = []
    by_turn = {int(record["turn"]): record for record in transcript}
    for script_record in script:
        turn = int(script_record["turn"])
        if turn not in by_turn:
            break
        history.append({"content": str(script_record["text"]), "role": "user"})
        history.append({"content": str(by_turn[turn].get("response_text", "")), "role": "assistant"})
    return history


def _expected_input_text(history: list[dict[str, str]], prompt: str) -> str:
    parts = [message["content"] for message in history]
    parts.append(prompt)
    return "\n".join(parts)


def _infer_compaction(
    *,
    expected_input: int,
    previous_expected_input: int | None,
    provider_context: int | None,
    previous_provider_context: int | None,
    wall_ms: int,
    previous_wall_ms: list[int],
) -> bool:
    if previous_expected_input is None or provider_context is None or previous_provider_context is None:
        return False
    expected_growth = expected_input - previous_expected_input
    provider_growth = provider_context - previous_provider_context
    if expected_growth < 500:
        return False
    growth_collapse = provider_growth < max(200, int(expected_growth * 0.50))
    plateau = provider_context <= max(previous_provider_context + 2000, int(previous_provider_context * 1.15))
    if len(previous_wall_ms) < 3:
        return False
    baseline = sorted(previous_wall_ms)[len(previous_wall_ms) // 2]
    wall_spike = wall_ms >= max(10_000, baseline * 3)
    return growth_collapse and plateau and wall_spike


def _last_completed_turn(transcript: list[dict]) -> int:
    if not transcript:
        return 0
    return max(int(record["turn"]) for record in transcript)


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append_jsonl(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n")
        handle.flush()


def _write_meta(out_dir: Path, meta: dict) -> None:
    path = out_dir / "run_meta.json"
    tmp = out_dir / "run_meta.json.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)


def _load_meta(out_dir: Path) -> dict:
    path = out_dir / "run_meta.json"
    if not path.exists():
        return {}
    return _read_json(path)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean_events(events: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for event in events:
        if event in seen:
            continue
        seen.add(event)
        cleaned.append(event)
    return cleaned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a LongHaul-Bench drive contract against a generated script.")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--turn-timeout", type=float, default=300.0)
    parser.add_argument("--max-turns", type=int)
    args = parser.parse_args(argv)
    try:
        run_harness(
            run_dir=args.run_dir,
            contract_path=args.contract,
            out_dir=args.out,
            resume=args.resume,
            dry_run=args.dry_run,
            turn_timeout=args.turn_timeout,
            max_turns=args.max_turns,
        )
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
