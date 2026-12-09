# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import os
import sys
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values


class ConfigError(Exception):
    """Raised when configuration is missing or invalid."""


def is_local_endpoint(base_url: str) -> bool:
    try:
        host = (urlsplit(base_url).hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost" or host.endswith((".localhost", ".local", ".lan", ".home", ".internal")):
        return True
    try:
        address = ip_address(host.split("%", 1)[0])
        return address.is_private or address.is_loopback or address.is_link_local
    except ValueError:
        return "." not in host


def user_config_path() -> Path:
    custom_directory = os.getenv("PHIL_WEB_CONFIG_DIR")
    if custom_directory:
        return Path(custom_directory).expanduser() / ".env"
    if os.name == "nt":
        config_root = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        config_root = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / "Library" / "Application Support"))
    else:
        config_root = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_root / "phil-web" / ".env"


def _environment() -> dict[str, str]:
    project_root = Path(__file__).resolve().parent.parent
    paths = (user_config_path(), project_root / ".env", Path.cwd() / ".env")
    values: dict[str, str] = {}
    for path in paths:
        if path.is_file():
            values.update({key: value for key, value in dotenv_values(path).items() if value is not None})
    values.update(os.environ)
    return values


def _bool(name: str, default: bool, environment: dict[str, str]) -> bool:
    value = environment.get(name)
    if value is None or value.strip() == "":
        return default
    token = value.strip().lower()
    if token in {"true", "yes", "on", "1"}:
        return True
    if token in {"false", "no", "off", "0"}:
        return False
    raise ConfigError(f"{name} must be a boolean (true/false, yes/no, on/off, or 1/0).")


def _int(name: str, default: int, minimum: int, maximum: int,
         environment: dict[str, str]) -> int:
    value = environment.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number.") from exc
    if not minimum <= number <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return number


def _float(name: str, default: float, minimum: float, maximum: float,
           environment: dict[str, str]) -> float:
    value = environment.get(name)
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
    reasoning_effort: str = ""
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
    environment = _environment()
    api_key = environment.get("API_KEY", "").strip()
    if api_key.lower() in {"your-key-here", "changeme"}:
        api_key = ""
    api_base_url = environment.get("API_BASE_URL", "https://api.openai.com/v1").strip()
    try:
        parsed_api_url = urlsplit(api_base_url)
        default_reasoning_effort = (
            "low"
            if parsed_api_url.scheme == "https"
            and parsed_api_url.hostname == "api.openai.com"
            else ""
        )
    except ValueError:
        default_reasoning_effort = ""
    if require_api_key and not api_key and not is_local_endpoint(api_base_url):
        raise ConfigError(
            "API_KEY is missing. Set it in .env, or use a local API_BASE_URL that does not require authentication."
        )

    log_level = environment.get("LOG_LEVEL", "INFO").strip().upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError("LOG_LEVEL must be one of DEBUG, INFO, WARNING, or ERROR.")
    temperature_text = environment.get("TEMPERATURE", "").strip()
    temperature = None
    if temperature_text:
        try:
            temperature = float(temperature_text)
        except ValueError as exc:
            raise ConfigError("TEMPERATURE must be a number.") from exc
        if not 0 <= temperature <= 2:
            raise ConfigError("TEMPERATURE must be between 0 and 2.")

    start_url = environment.get("START_URL", "").strip()
    if start_url and not start_url.startswith(("http://", "https://")):
        raise ConfigError("START_URL must start with http:// or https://")

    return Settings(
        api_key=api_key,
        api_base_url=api_base_url,
        model_name=environment.get("MODEL_NAME", "gpt-4o-mini").strip() or "gpt-4o-mini",
        planner_model_name=environment.get("PLANNER_MODEL_NAME", "").strip(),
        agent_model_name=environment.get("AGENT_MODEL_NAME", "").strip(),
        reasoning_effort=environment.get(
            "REASONING_EFFORT", default_reasoning_effort
        ).strip(),
        json_mode=_bool("JSON_MODE", True, environment),
        temperature=temperature,
        request_timeout=_int("REQUEST_TIMEOUT", 60, 1, 3600, environment),
        max_retries=_int("MAX_RETRIES", 2, 0, 10, environment),
        headless=_bool("HEADLESS", False, environment),
        browser_profile_dir=environment.get("BROWSER_PROFILE_DIR", "").strip(),
        viewport_width=_int("VIEWPORT_WIDTH", 1280, 320, 7680, environment),
        viewport_height=_int("VIEWPORT_HEIGHT", 800, 240, 4320, environment),
        start_url=start_url,
        page_timeout=_int("PAGE_TIMEOUT", 30, 1, 3600, environment),
        action_timeout=_int("ACTION_TIMEOUT", 10, 1, 3600, environment),
        allow_downloads=_bool("ALLOW_DOWNLOADS", False, environment),
        downloads_dir=environment.get("DOWNLOADS_DIR", "downloads").strip() or "downloads",
        allowed_domains=environment.get("ALLOWED_DOMAINS", "").strip(),
        blocked_domains=environment.get("BLOCKED_DOMAINS", "").strip(),
        confirm_risky=_bool("CONFIRM_RISKY", True, environment),
        confirm_new_domain=_bool("CONFIRM_NEW_DOMAIN", False, environment),
        human_handoff=_bool("HUMAN_HANDOFF", True, environment),
        max_steps=_int("MAX_STEPS", 30, 1, 1000, environment),
        stabilize_delay=_float("STABILIZE_DELAY", 0.7, 0, 60, environment),
        always_send_full_tree=_bool("ALWAYS_SEND_FULL_TREE", False, environment),
        overlap_threshold=_float("OVERLAP_THRESHOLD", 0.4, 0, 1, environment),
        stuck_threshold=_int("STUCK_THRESHOLD", 4, 1, 100, environment),
        read_text_limit=_int("READ_TEXT_LIMIT", 4000, 1, 100000, environment),
        shortcuts_dir=environment.get("SHORTCUTS_DIR", "shortcuts").strip() or "shortcuts",
        shortcut_overlap=_float("SHORTCUT_OVERLAP", 0.75, 0, 1, environment),
        log_level=log_level,
        log_file=environment.get("LOG_FILE", "").strip(),
    )
