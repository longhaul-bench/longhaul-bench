from __future__ import annotations


class TokenEstimator:
    def __init__(self) -> None:
        try:
            import tiktoken

            self._encoding = tiktoken.get_encoding("o200k_base")
            self.method = "tiktoken:o200k_base"
        except Exception:
            self._encoding = None
            self.method = "chars_div_4_fallback"

    def estimate(self, text: str) -> int:
        if self._encoding is not None:
            return len(self._encoding.encode(text))
        return max(1, (len(text) + 3) // 4)
