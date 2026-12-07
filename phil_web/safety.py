# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import re
from urllib.parse import urlparse, urlunparse


def host_of(url: str) -> str:
    try:
        if "://" not in url:
            url = "https://" + url
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def origin_of(url: str) -> str:
    try:
        parsed = urlparse(url if "://" in url else "https://" + url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return ""
        port = parsed.port
        default = (parsed.scheme == "http" and port == 80) or (parsed.scheme == "https" and port == 443)
        host = parsed.hostname.lower()
        host = f"[{host}]" if ":" in host else host
        return f"{parsed.scheme}://{host}" if default or port is None else f"{parsed.scheme}://{host}:{port}"
    except ValueError:
        return ""


def strip_query(url: str) -> str:
    try:
        parsed = urlparse(url)
        netloc = parsed.hostname or ""
        if ":" in netloc:
            netloc = f"[{netloc}]"
        if parsed.port and not ((parsed.scheme == "http" and parsed.port == 80) or
                                (parsed.scheme == "https" and parsed.port == 443)):
            netloc = f"{netloc}:{parsed.port}"
        return urlunparse((parsed.scheme.lower(), netloc, parsed.path or "/", "", "", ""))
    except ValueError:
        return url.split("?", 1)[0].split("#", 1)[0]


def domain_matches(host: str, domain: str) -> bool:
    host = host.lower().rstrip(".")
    domain = domain.lower().strip().rstrip(".")
    return bool(host and domain and (host == domain or host.endswith("." + domain)))


def _domains(value: str) -> list[str]:
    return [item.strip().lower() for item in value.split(",") if item.strip()]


class NavigationPolicy:
    def __init__(self, allowed: str = "", blocked: str = "") -> None:
        self.allowed = _domains(allowed)
        self.blocked = _domains(blocked)

    def check(self, url: str) -> str:
        if not url or not url.strip():
            raise ValueError("URL is empty.")
        url = url.strip()
        if "://" not in url:
            url = "https://" + url
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(
                f"Only http:// and https:// URLs are allowed; '{parsed.scheme or 'this URL'}' is not allowed."
            )
        host = (parsed.hostname or "").lower()
        if not host:
            raise ValueError("The URL needs a host name.")
        if any(domain_matches(host, item) for item in self.blocked):
            raise ValueError(f"Blocked by domain rules: {host}")
        if self.allowed and not any(domain_matches(host, item) for item in self.allowed):
            raise ValueError(f"Blocked by domain rules: {host} is not in the allowed domains.")
        return url


RISKY_RE = re.compile(
    r"place[\s_-]+order|confirm[\s_-]+payment|sign[\s_-]+out|log[\s_-]+out|"
    r"buy|purchase|pay|checkout|order|delete|remove|erase|transfer|submit|"
    r"send|post|publish|subscribe|unsubscribe|reset",
    re.IGNORECASE,
)


def risky_word(label: str) -> str | None:
    normalized = re.sub(r"[_0-9]+", " ", label or "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    match = RISKY_RE.search(normalized)
    return match.group(0).replace("_", " ").lower() if match else None
