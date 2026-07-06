from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class MockProvider:
    def __init__(
        self,
        *,
        context_error_at: int | None = None,
        hang_requests: set[int] | None = None,
        hang_seconds: float = 1.0,
    ) -> None:
        self.context_error_at = context_error_at
        self.hang_requests = set(hang_requests or set())
        self.hang_seconds = hang_seconds
        self.request_count = 0
        self.last_user_prompts: list[str] = []
        self.message_counts: list[int] = []
        self._lock = threading.Lock()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return None

            def do_POST(self) -> None:
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                payload = json.loads(body.decode("utf-8"))
                messages = payload.get("messages", [])
                last_user = ""
                for message in reversed(messages):
                    if message.get("role") == "user":
                        last_user = str(message.get("content", ""))
                        break
                with provider._lock:
                    provider.request_count += 1
                    request_no = provider.request_count
                    provider.last_user_prompts.append(last_user)
                    provider.message_counts.append(len(messages))

                if request_no in provider.hang_requests:
                    time.sleep(provider.hang_seconds)

                if provider.context_error_at is not None and request_no == provider.context_error_at:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps(
                            {
                                "error": {
                                    "message": "maximum context length exceeded",
                                    "type": "context_limit",
                                }
                            }
                        ).encode("utf-8")
                    )
                    return

                content = f"mock response {request_no}\nANSWER: mock-{request_no}"
                response = {
                    "choices": [{"message": {"content": content, "role": "assistant"}}],
                    "usage": {
                        "completion_tokens": 11 + request_no,
                        "prompt_tokens": len(json.dumps(messages)) + request_no,
                    },
                }
                data = json.dumps(response).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                    return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "MockProvider":
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
