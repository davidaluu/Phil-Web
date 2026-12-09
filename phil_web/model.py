# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import json
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

from .config import is_local_endpoint

try:
    import tiktoken
except ImportError:
    tiktoken = None

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None


INPUT_TOKEN_CATEGORIES = {
    "full_ui_tree": "full UI trees",
    "ui_diff": "UI diffs",
    "conversation_history": "conversation history",
    "agent_overhead": "agent overhead",
}


def _estimate_input_tokens(
    model: str, categories: Mapping[str, str]
) -> tuple[dict[str, int], str]:
    if tiktoken is None:
        counts = {
            key: (len(text.encode("utf-8")) + 3) // 4
            for key, text in categories.items()
        }
        return counts, "UTF-8 bytes/4 heuristic"

    try:
        encoding = tiktoken.encoding_for_model(model)
        method = f"tiktoken/{encoding.name}"
    except KeyError:
        encoding = tiktoken.get_encoding("cl100k_base")
        method = "tiktoken/cl100k_base fallback (unknown model)"
    counts = {
        key: len(encoding.encode(text, disallowed_special=()))
        for key, text in categories.items()
    }
    return counts, method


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
    total_tokens: int | None = None
    input_token_estimates: dict[str, int] = field(default_factory=dict)
    input_token_estimate_method: str | None = None
    model_name: str = ""
    raw_reply: str = ""
    usage: object | None = None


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
        self.logger = logging.getLogger("phil_web")
        self._reasoning_effort_unsupported_models: set[str] = set()
        api_key = settings.api_key or ("local" if is_local_endpoint(settings.api_base_url) else None)
        self._client = OpenAI(api_key=api_key, base_url=settings.api_base_url,
                              timeout=settings.request_timeout, max_retries=settings.max_retries)

    def _api_error(self, exc: Exception) -> tuple[str, bool]:
        status = getattr(exc, "status_code", None)
        text = str(exc).lower()
        if status in {401, 403} or "auth" in text or "permission" in text:
            return "The model server rejected authentication. Set API_KEY if this server requires one.", True
        if status == 404 or "not found" in text:
            return (
                "The configured model or API route was not found. Check API_BASE_URL and the configured model names.",
                True,
            )
        if status == 400 or "bad request" in text:
            return (
                "The model server rejected the request. Confirm JSON mode support or set JSON_MODE=false.",
                True,
            )
        if status == 429 or "rate" in text:
            return "The model server rate limit was reached. Wait and try again.", False
        if "timeout" in text or "timed out" in text:
            return "The model server request timed out. Check that the server is responsive.", False
        if any(term in text for term in ("connection", "network", "dns", "refused")):
            return (
                "Could not reach the model server. Ensure it is running and API_BASE_URL is correct.",
                False,
            )
        if status is not None:
            return f"The model server returned HTTP {status}. Check its logs and configuration.", True
        return (
            f"The model API request failed ({type(exc).__name__}). Check the server logs and endpoint configuration.",
            True,
        )

    @staticmethod
    def _reasoning_effort_rejected(exc: Exception, value: str) -> bool:
        text = str(exc).lower()
        status = getattr(exc, "status_code", None)
        mentions_parameter = "reasoning_effort" in text or "reasoning effort" in text
        rejects_value = (
            value.lower() in text
            and any(term in text for term in ("unsupported value", "invalid value", "not supported"))
        )
        return (
            status in {400, 422} and (mentions_parameter or rejects_value)
        ) or (isinstance(exc, TypeError) and mentions_parameter)

    def check_connection(self) -> tuple[str, ...]:
        requested_models = tuple(dict.fromkeys(
            (self.settings.planner_model, self.settings.agent_model)
        ))
        try:
            response = self._client.models.list()
        except Exception as exc:
            message, _ = self._api_error(exc)
            raise ModelError(f"Model server connection check failed: {message}", fatal=True) from exc

        available_models = {
            item.id for item in getattr(response, "data", ())
            if isinstance(getattr(item, "id", None), str)
        }
        missing_models = [name for name in requested_models if name not in available_models]
        if missing_models:
            available = ", ".join(sorted(available_models)) or "(none reported)"
            missing = ", ".join(missing_models)
            raise ModelError(
                f"Configured model(s) not reported by the server: {missing}. "
                f"Available models: {available}. Check MODEL_NAME, PLANNER_MODEL_NAME, and AGENT_MODEL_NAME.",
                fatal=True,
            )

        system = (
            "You are checking Phil Web model compatibility. Return a JSON object with "
            'the boolean field "phil_web_compatibility" set to true.'
        )
        for model in requested_models:
            try:
                result = self.complete_json(
                    system,
                    'Reply with {"phil_web_compatibility": true}.',
                    model,
                )
            except (ModelError, ModelResponseError) as exc:
                raise ModelError(
                    f"Model '{model}' is listed but failed Phil Web's structured JSON inference check: {exc}",
                    fatal=True,
                ) from exc
            if result.get("phil_web_compatibility") is not True:
                raise ModelError(
                    f"Model '{model}' returned JSON but did not follow Phil Web's compatibility instruction.",
                    fatal=True,
                )
        return requested_models

    def _complete(
        self,
        system: str,
        user: str,
        model: str | None = None,
        token_categories: Mapping[str, str] | None = None,
    ) -> str:
        model_name = model or self.settings.model_name
        kwargs = {
            "model": model_name,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        if self.settings.json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if self.settings.temperature is not None:
            kwargs["temperature"] = self.settings.temperature
        reasoning_effort = getattr(self.settings, "reasoning_effort", "")
        if reasoning_effort and model_name not in self._reasoning_effort_unsupported_models:
            kwargs["reasoning_effort"] = reasoning_effort
        started = time.monotonic()
        try:
            response = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            if "reasoning_effort" not in kwargs or not self._reasoning_effort_rejected(
                exc, reasoning_effort
            ):
                friendly, fatal = self._api_error(exc)
                raise ModelError(friendly, fatal=fatal) from exc
            kwargs.pop("reasoning_effort")
            self._reasoning_effort_unsupported_models.add(model_name)
            self.logger.warning(
                "The model provider rejected REASONING_EFFORT (%s); retrying without it for model %s.",
                exc,
                model_name,
            )
            try:
                response = self._client.chat.completions.create(**kwargs)
            except Exception as retry_exc:
                friendly, fatal = self._api_error(retry_exc)
                raise ModelError(friendly, fatal=fatal) from retry_exc
        elapsed = time.monotonic() - started
        usage = getattr(response, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", None) if usage else None
        completion_tokens = getattr(usage, "completion_tokens", None) if usage else None
        total_tokens = getattr(usage, "total_tokens", None) if usage else None
        categories = token_categories or {}
        estimates, estimate_method = _estimate_input_tokens(model_name, categories)
        try:
            text = response.choices[0].message.content or ""
        except (AttributeError, IndexError):
            text = ""
        self.last_call = CallInfo(
            seconds=elapsed,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            input_token_estimates=estimates,
            input_token_estimate_method=estimate_method if categories else None,
            model_name=model_name,
            raw_reply=text,
            usage=usage,
        )
        return text

    def complete(
        self,
        system: str,
        user: str,
        model: str | None = None,
        *,
        token_categories: Mapping[str, str] | None = None,
    ) -> str:
        return self._complete(system, user, model, token_categories)

    def complete_json(
        self,
        system: str,
        user: str,
        model: str | None = None,
        *,
        token_categories: Mapping[str, str] | None = None,
    ) -> dict:
        text = self._complete(system, user, model, token_categories)
        return _extract_json(text)
