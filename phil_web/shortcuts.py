# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import json
import logging
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


class ShortcutError(Exception):
    pass


class ShortcutNotFoundError(ShortcutError):
    pass


@dataclass
class RecordedStep:
    action: dict
    expects: list[str]
    origin: str
    plan_done: bool = False


@dataclass
class RunRecord:
    status: str
    goal: str
    plan: list[str]
    steps: list[RecordedStep]
    start_url: str | None = None
    typed_secret: bool = False
    read_text_used: bool = False


class ShortcutStore:
    def __init__(self, folder: str) -> None:
        self.folder = Path(folder).expanduser().resolve()

    def _ensure(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)

    def slug(self, name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-")
        if not slug:
            raise ShortcutError("Shortcut name must contain a letter or digit.")
        path = (self.folder / f"{slug}.json").resolve()
        if path.parent != self.folder:
            raise ShortcutError("Shortcut path traversal is not allowed.")
        return slug

    def exists(self, name: str) -> bool:
        return (self.folder / f"{self.slug(name)}.json").exists()

    def save(self, name: str, record: RunRecord, aliases: Iterable[str] = ()) -> dict:
        if record is None:
            raise ShortcutError("There is no run to save.")
        if record.status != "completed":
            raise ShortcutError("Only completed runs can be saved as shortcuts.")
        if not record.steps:
            raise ShortcutError("This run made no successful steps.")
        if record.typed_secret:
            raise ShortcutError("Shortcuts never store secrets.")
        if record.read_text_used:
            raise ShortcutError("Shortcuts cannot save runs that used read_text.")
        self._ensure()
        slug = self.slug(name)
        now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        data = {
            "version": 1,
            "name": name,
            "aliases": list(aliases),
            "goal": record.goal,
            "plan": record.plan,
            "created": now,
            "start_url": record.start_url,
            "steps": [{
                "action": step.action,
                "expects": step.expects,
                "origin": step.origin,
                "planStepDone": step.plan_done,
            } for step in record.steps],
        }
        path = (self.folder / f"{slug}.json").resolve()
        fd, temp_name = tempfile.mkstemp(prefix=".shortcut-", suffix=".tmp", dir=str(self.folder))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.replace(temp_name, path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return data

    def list(self) -> list[dict]:
        self._ensure()
        items = []
        logger = logging.getLogger("phil_web")
        for path in sorted(self.folder.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("steps"), list):
                    raise ValueError("unsupported shortcut format")
                items.append(data)
            except Exception as exc:
                logger.warning("Skipping damaged shortcut %s: %s", path.name, exc)
        items.sort(key=lambda item: item["name"].lower())
        return items

    def resolve(self, ref: str) -> dict:
        items = self.list()
        if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
            index = int(ref)
            if 1 <= index <= len(items):
                return items[index - 1]
        if isinstance(ref, str):
            needle = ref.lower()
            for item in items:
                if item["name"].lower() == needle or needle in [alias.lower() for alias in item.get("aliases", [])]:
                    return item
        raise ShortcutNotFoundError(
            f"No shortcut found for '{ref}'. Use 'list' to see saved shortcuts."
        )

    def delete(self, ref: str) -> dict:
        item = self.resolve(ref)
        slug = self.slug(item["name"])
        path = self.folder / f"{slug}.json"
        path.unlink(missing_ok=True)
        return item
