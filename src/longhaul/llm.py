"""One OpenAI-compatible chat client (Ollama, Groq, vLLM, llama.cpp server). Standard library only.

API keys are read from the environment variable named by `api_key_env` at call time and are never
stored in run metadata.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int


class LLMError(Exception):
    pass


@dataclass
class ChatClient:
    base_url: str
    model: str
    api_key_env: str | None = None
    temperature: float = 0.7
    top_p: float = 0.8
    max_tokens: int = 512
    timeout: float = 600
    retries: int = 4

    def complete(self, messages: list[dict], seed: int | None = None) -> Completion:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_tokens,
        }
        if seed is not None:
            body["seed"] = seed
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise LLMError(f"environment variable {self.api_key_env} is not set")
            headers["Authorization"] = f"Bearer {key}"
        url = self.base_url.rstrip("/") + "/chat/completions"
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    data = json.load(resp)
                break
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == self.retries:
                    raise LLMError(f"HTTP {exc.code}: {exc.read()[:300]!r}") from exc
                wait = float(exc.headers.get("Retry-After") or 2 ** (attempt + 1))
                time.sleep(min(wait, 60))
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as exc:
                if attempt == self.retries:
                    raise LLMError(str(exc)) from exc
                time.sleep(2 ** (attempt + 1))
        usage = data.get("usage") or {}
        text = data["choices"][0]["message"].get("content") or ""
        return Completion(text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)))
