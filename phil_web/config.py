# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


class ConfigError(Exception):
    """Raised when configuration is missing or invalid."""


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    token = value.strip().lower()
    if token in {"true", "yes", "on", "1"}:
        return True
    if token in {"false", "no", "off", "0"}:
        return False
    raise ConfigError(f"{name} must be a boolean (true/false, yes/no, on/off, or 1/0).")


def _int(name: str, default: int, minimum: int, maximum: int) -> int:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number.") from exc
    if not minimum <= number <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return number


def _float(name: str, default: float, minimum: float, maximum: float) -> float:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    try:
        number = float(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number.") from exc
    if not minimum <= number <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return number


@dataclass(frozen=True)
class Settings:
    api_key: str
    api_base_url: str = "https://api.openai.com/v1"
    model_name: str = "gpt-4o-mini"
    planner_model_name: str = ""
    agent_model_name: str = ""
    json_mode: bool = True
    temperature: float | None = None
    request_timeout: int = 60
    max_retries: int = 2
    headless: bool = False
    browser_profile_dir: str = ""
    viewport_width: int = 1280
    viewport_height: int = 800
    start_url: str = ""
    page_timeout: int = 30
    action_timeout: int = 10
    allow_downloads: bool = False
    downloads_dir: str = "downloads"
    allowed_domains: str = ""
    blocked_domains: str = ""
    confirm_risky: bool = True
    confirm_new_domain: bool = False
    human_handoff: bool = True
    max_steps: int = 30
    stabilize_delay: float = 0.7
    always_send_full_tree: bool = False
    overlap_threshold: float = 0.4
    stuck_threshold: int = 4
    read_text_limit: int = 4000
    shortcuts_dir: str = "shortcuts"
    shortcut_overlap: float = 0.75
    log_level: str = "INFO"
    log_file: str = ""

    @property
    def planner_model(self) -> str:
        return self.planner_model_name or self.model_name

    @property
    def agent_model(self) -> str:
        return self.agent_model_name or self.model_name


def load_settings(require_api_key: bool = True) -> Settings:
    project_root = Path(__file__).resolve().parent.parent
    load_dotenv(project_root / ".env")
    load_dotenv(Path.cwd() / ".env")
    api_key = os.getenv("API_KEY", "").strip()
    if require_api_key and api_key.lower() in {"", "your-key-here", "changeme"}:
        raise ConfigError(
            "API_KEY is missing. Copy .env.example to .env and put your real key in it."
        )

    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError("LOG_LEVEL must be one of DEBUG, INFO, WARNING, or ERROR.")
    temperature_text = os.getenv("TEMPERATURE", "").strip()
    temperature = None
    if temperature_text:
        try:
            temperature = float(temperature_text)
        except ValueError as exc:
            raise ConfigError("TEMPERATURE must be a number.") from exc
        if not 0 <= temperature <= 2:
            raise ConfigError("TEMPERATURE must be between 0 and 2.")

    start_url = os.getenv("START_URL", "").strip()
    if start_url and not start_url.startswith(("http://", "https://")):
        raise ConfigError("START_URL must start with http:// or https://")

    return Settings(
        api_key=api_key,
        api_base_url=os.getenv("API_BASE_URL", "https://api.openai.com/v1").strip(),
        model_name=os.getenv("MODEL_NAME", "gpt-4o-mini").strip() or "gpt-4o-mini",
        planner_model_name=os.getenv("PLANNER_MODEL_NAME", "").strip(),
        agent_model_name=os.getenv("AGENT_MODEL_NAME", "").strip(),
        json_mode=_bool("JSON_MODE", True),
        temperature=temperature,
        request_timeout=_int("REQUEST_TIMEOUT", 60, 1, 3600),
        max_retries=_int("MAX_RETRIES", 2, 0, 10),
        headless=_bool("HEADLESS", False),
        browser_profile_dir=os.getenv("BROWSER_PROFILE_DIR", "").strip(),
        viewport_width=_int("VIEWPORT_WIDTH", 1280, 320, 7680),
        viewport_height=_int("VIEWPORT_HEIGHT", 800, 240, 4320),
        start_url=start_url,
        page_timeout=_int("PAGE_TIMEOUT", 30, 1, 3600),
        action_timeout=_int("ACTION_TIMEOUT", 10, 1, 3600),
        allow_downloads=_bool("ALLOW_DOWNLOADS", False),
        downloads_dir=os.getenv("DOWNLOADS_DIR", "downloads").strip() or "downloads",
        allowed_domains=os.getenv("ALLOWED_DOMAINS", "").strip(),
        blocked_domains=os.getenv("BLOCKED_DOMAINS", "").strip(),
        confirm_risky=_bool("CONFIRM_RISKY", True),
        confirm_new_domain=_bool("CONFIRM_NEW_DOMAIN", False),
        human_handoff=_bool("HUMAN_HANDOFF", True),
        max_steps=_int("MAX_STEPS", 30, 1, 1000),
        stabilize_delay=_float("STABILIZE_DELAY", 0.7, 0, 60),
        always_send_full_tree=_bool("ALWAYS_SEND_FULL_TREE", False),
        overlap_threshold=_float("OVERLAP_THRESHOLD", 0.4, 0, 1),
        stuck_threshold=_int("STUCK_THRESHOLD", 4, 1, 100),
        read_text_limit=_int("READ_TEXT_LIMIT", 4000, 1, 100000),
        shortcuts_dir=os.getenv("SHORTCUTS_DIR", "shortcuts").strip() or "shortcuts",
        shortcut_overlap=_float("SHORTCUT_OVERLAP", 0.75, 0, 1),
        log_level=log_level,
        log_file=os.getenv("LOG_FILE", "").strip(),
    )
