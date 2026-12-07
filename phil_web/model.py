# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import json
import time
from dataclasses import dataclass

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None


class ModelError(Exception):
    def __init__(self, message: str, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


class ModelResponseError(Exception):
    pass


@dataclass
class CallInfo:
    seconds: float
    prompt_tokens: int | None
    completion_tokens: int | None


def _extract_json(text: str) -> dict:
    if not text or not text.strip():
        raise ModelResponseError("The model returned an empty reply.")
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    depth = 0
    start = -1
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                candidate = text[start:index + 1]
                try:
                    value = json.loads(candidate)
                    if isinstance(value, dict):
                        return value
                except json.JSONDecodeError:
                    start = -1
    raise ModelResponseError("The model reply contained no valid JSON object.")


class ModelClient:
    def __init__(self, settings) -> None:
        if OpenAI is None:
            raise ModelError("The OpenAI package is not installed. Run: uv sync", fatal=True)
        self.settings = settings
        self.last_call: CallInfo | None = None
        self._client = OpenAI(api_key=settings.api_key, base_url=settings.api_base_url,
                              timeout=settings.request_timeout, max_retries=settings.max_retries)

    def _complete(self, system: str, user: str, model: str | None = None) -> str:
        kwargs = {
            "model": model or self.settings.model_name,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        if self.settings.json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if self.settings.temperature is not None:
            kwargs["temperature"] = self.settings.temperature
        started = time.monotonic()
        try:
            response = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            message = str(exc)
            low = message.lower()
            fatal = False
            if "401" in low or "403" in low or "auth" in low or "permission" in low:
                friendly = "The API rejected your key. Check API_KEY in .env (and that it matches the provider at API_BASE_URL)."
                fatal = True
            elif "404" in low or "not found" in low:
                friendly = f"MODEL_NAME or API_BASE_URL was not found. Check MODEL_NAME and API_BASE_URL."
                fatal = True
            elif "400" in low or "bad request" in low:
                friendly = "The API rejected the request. Set JSON_MODE=false if the provider does not support JSON mode."
                fatal = True
            elif "429" in low or "rate" in low:
                friendly = "The API rate limit was reached. Wait and try again."
            elif "timeout" in low or "timed out" in low:
                friendly = "The model request timed out. Increase REQUEST_TIMEOUT or try again."
            elif "connection" in low or "network" in low or "dns" in low:
                friendly = "Could not connect to the API provider. Check your internet connection and API_BASE_URL."
            else:
                fatal = True
                friendly = f"The API request failed: {message}"
            raise ModelError(friendly, fatal=fatal) from exc
        elapsed = time.monotonic() - started
        usage = getattr(response, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", None) if usage else None
        completion_tokens = getattr(usage, "completion_tokens", None) if usage else None
        self.last_call = CallInfo(elapsed, prompt_tokens, completion_tokens)
        try:
            text = response.choices[0].message.content or ""
        except (AttributeError, IndexError):
            text = ""
        return text

    def complete(self, system: str, user: str, model: str | None = None) -> str:
        return self._complete(system, user, model)

    def complete_json(self, system: str, user: str, model: str | None = None) -> dict:
        text = self._complete(system, user, model)
        return _extract_json(text)
