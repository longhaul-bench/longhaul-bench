from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from harness.adapters.base import AdapterError, AdapterTimeout, ContextExhaustion, GaugeCaptureMixin, TurnResult
from harness.contracts import DriveContract


class BareReplayAdapter(GaugeCaptureMixin):
    def __init__(
        self,
        contract: DriveContract,
        *,
        request_timeout: float,
        history: list[dict[str, str]] | None = None,
    ) -> None:
        self.contract = contract
        self.request_timeout = request_timeout
        self.messages: list[dict[str, str]] = list(history or [])
        self.workdir: Path | None = None
        self.gauge_command = contract.gauge_command
        drive = contract.drive
        self.base_url = str(
            drive.get("base_url")
            or os.environ.get("LONGHAUL_BARE_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com"
        ).rstrip("/")
        self.api_key = str(
            drive.get("api_key")
            or os.environ.get("LONGHAUL_BARE_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        )
        self.model = str(drive.get("model") or os.environ.get("LONGHAUL_BARE_MODEL") or contract.model)

    def start(self, workdir: Path) -> None:
        self.workdir = workdir
        workdir.mkdir(parents=True, exist_ok=True)

    def send_turn(self, turn: int, prompt: str) -> TurnResult:
        self.messages.append({"content": prompt, "role": "user"})
        delivered_input_text = "\n".join(message["content"] for message in self.messages)
        payload = {
            "messages": self.messages,
            "model": self.model,
            "temperature": 0,
        }
        request = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.request_timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (TimeoutError, socket.timeout) as exc:
            self.messages.pop()
            raise AdapterTimeout(f"turn {turn} timed out") from exc
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            self.messages.pop()
            if _looks_like_context_exhaustion(body):
                raise ContextExhaustion(body) from exc
            raise AdapterError(f"HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            self.messages.pop()
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, socket.timeout):
                raise AdapterTimeout(f"turn {turn} timed out") from exc
            raise AdapterError(str(exc)) from exc

        content = _extract_content(data)
        usage = data.get("usage", {}) if isinstance(data, dict) else {}
        self.messages.append({"content": content, "role": "assistant"})
        return TurnResult(
            response_text=content,
            provider_input_tokens=_usage_int(usage, "prompt_tokens", "input_tokens"),
            provider_output_tokens=_usage_int(usage, "completion_tokens", "output_tokens"),
            provider_context_tokens=_usage_int(usage, "prompt_tokens", "input_tokens"),
            events=[],
            delivered_input_text=delivered_input_text,
        )


def _extract_content(data: dict[str, Any]) -> str:
    choices = data.get("choices", [])
    if not choices:
        return ""
    message = choices[0].get("message", {})
    content = message.get("content", "")
    return content if isinstance(content, str) else ""


def _usage_int(usage: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, int):
            return value
    return None


def _looks_like_context_exhaustion(body: str) -> bool:
    lowered = body.casefold()
    markers = (
        "context length",
        "context_limit",
        "maximum context",
        "too many tokens",
        "token limit",
        "context window",
    )
    return any(marker in lowered for marker in markers)
