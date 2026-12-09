# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import hashlib
import re
from dataclasses import dataclass, field
from typing import Iterable

from .safety import risky_word


class ScreenError(Exception):
    """Raised when a page snapshot is malformed."""


@dataclass
class Node:
    ref: str
    tag: str
    role: str
    text: str
    name: str
    dom_id: str
    name_attr: str
    input_type: str
    href: str
    options: list[str]
    checked: bool | None
    selected: bool | None
    expanded: bool | None
    disabled: bool
    required: bool
    clickable: bool
    focusable: bool
    scrollable: bool
    sensitive: bool
    submit: bool
    bounds: tuple[float, float, float, float]
    parent: int
    children: list["Node"] = field(default_factory=list)

    @property
    def role_label(self) -> str:
        labels = {
            "button": "Button", "link": "Link", "textbox": "Textbox",
            "combobox": "Select", "heading": "Heading", "img": "Image",
            "image": "Image", "checkbox": "Checkbox", "radio": "Radio",
            "navigation": "Navigation", "main": "Main", "text": "Text",
            "dialog": "Dialog", "status": "Status", "alert": "Alert",
            "region": "Region", "progressbar": "Progress", "searchbox": "Textbox",
            "slider": "Slider", "spinbutton": "Textbox",
        }
        return labels.get(self.role.lower(), self.role.capitalize() or "Element")

    @property
    def area(self) -> float:
        return max(0.0, self.bounds[2] - self.bounds[0]) * max(0.0, self.bounds[3] - self.bounds[1])

    @property
    def center(self) -> tuple[float, float]:
        return ((self.bounds[0] + self.bounds[2]) / 2, (self.bounds[1] + self.bounds[3]) / 2)

    @property
    def is_interactive(self) -> bool:
        return self.clickable or self.focusable or self.scrollable

    @property
    def has_label(self) -> bool:
        return bool(self.text or self.name)

    @property
    def display_text(self) -> str:
        return "•" * 8 if self.sensitive and self.text else self.text


@dataclass
class ScreenState:
    digest: str
    changed: bool
    mode: str
    reason: str
    overlap: float | None
    origin: str
    element_count: int
    prompt_text: str

    def describe(self) -> str:
        change = "changed" if self.changed else "unchanged"
        overlap = "" if self.overlap is None else f", overlap {round(self.overlap * 100)}%"
        return f"{change}; sending {self.mode} ({self.reason}{overlap}); {self.element_count} elements; hash {self.digest[:8]}"


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip().replace('"', "'")
    return text if len(text) <= 120 else text[:120] + "..."


def build_tree(raw: dict) -> tuple[list[Node], bool]:
    if not isinstance(raw, dict) or not isinstance(raw.get("nodes"), list):
        raise ScreenError("Malformed page snapshot.")
    nodes: list[Node] = []
    by_id: dict[int, Node] = {}
    for index, item in enumerate(raw["nodes"]):
        try:
            ref = str(item["ref"])
            bounds = (float(item["x"]), float(item["y"]),
                      float(item["x"]) + float(item["w"]),
                      float(item["y"]) + float(item["h"]))
            node = Node(
                ref=ref, tag=str(item.get("tag", "")), role=str(item.get("role", "") or item.get("tag", "")),
                text=_clean(item.get("text", "")), name=_clean(item.get("name", "")),
                dom_id=str(item.get("dom_id", "")), name_attr=str(item.get("name_attr", "")),
                input_type=str(item.get("type", "")), href=str(item.get("href", "")),
                options=[_clean(v) for v in item.get("options", [])],
                checked=item.get("checked"), selected=item.get("selected"),
                expanded=item.get("expanded"), disabled=bool(item.get("disabled")),
                required=bool(item.get("required")), clickable=bool(item.get("clickable")),
                focusable=bool(item.get("focusable")), scrollable=bool(item.get("scrollable")),
                sensitive=bool(item.get("sensitive")), submit=bool(item.get("submit")),
                bounds=bounds, parent=int(item.get("parent", -1)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ScreenError("Malformed page snapshot element.") from exc
        if node.area <= 0:
            continue
        nodes.append(node)
        by_id[index] = node

    root_nodes: list[Node] = []
    for node in nodes:
        parent = by_id.get(node.parent)
        if parent is None:
            root_nodes.append(node)
        else:
            parent.children.append(node)

    def prune(node: Node) -> bool:
        kept_children = [child for child in list(node.children) if prune(child)]
        node.children = kept_children
        if not kept_children:
            keep = node.is_interactive or node.has_label
            return keep
        keep_container = node.clickable or node.scrollable or node.has_label
        if not keep_container:
            return bool(kept_children)
        return True

    for node in root_nodes:
        if not prune(node):
            node.children = []
    pruned_roots = [node for node in root_nodes if prune_keep(node)]
    return pruned_roots, bool(raw.get("truncated"))


def prune_keep(node: Node) -> bool:
    return bool(node.is_interactive or node.has_label or node.children)


class ScreenTracker:
    def __init__(self, overlap_threshold: float = 0.4, always_full: bool = False) -> None:
        self.overlap_threshold = overlap_threshold
        self.always_full = always_full
        self.previous_hash: str | None = None
        self.previous_origin: str | None = None
        self.previous_keys: set[str] = set()
        self.previous_nodes: list[Node] = []
        self.current_nodes: list[Node] = []
        self.key_to_node: dict[str, Node] = {}
        self.key_counts: dict[str, int] = {}
        self._old_key_map: dict[str, Node] = {}

    def reset(self) -> None:
        self.previous_hash = None
        self.previous_origin = None
        self.previous_keys = set()
        self.previous_nodes = []
        self.current_nodes = []
        self.key_to_node = {}

    def _flatten(self, roots: Iterable[Node]) -> list[Node]:
        result: list[Node] = []

        def walk(node: Node) -> None:
            result.append(node)
            for child in node.children:
                walk(child)

        for root in roots:
            walk(root)
        return result

    def key_of(self, node: Node) -> str:
        if node.dom_id:
            return f"id:{node.dom_id}"
        if node.name_attr:
            return f"name:{node.name_attr}"
        if node.name:
            return f"desc:{node.name}"
        if node.text:
            return f"text:{node.role_label}|{node.text}"
        return f"pos:{node.role_label}@{round(node.bounds[0])},{round(node.bounds[1])}"

    def _assign_keys(self, nodes: list[Node]) -> tuple[dict[str, Node], list[Node]]:
        base_counts: dict[str, int] = {}
        key_counts: dict[str, int] = {}
        result: dict[str, Node] = {}
        for node in nodes:
            base = self.key_of(node)
            base_counts[base] = base_counts.get(base, 0) + 1
        seen: dict[str, int] = {}
        for node in nodes:
            base = self.key_of(node)
            seen[base] = seen.get(base, 0) + 1
            key = base if seen[base] == 1 else f"{base}#{seen[base]}"
            key_counts[key] = seen[base]
            result[key] = node
        self.key_counts = key_counts
        return result, nodes

    def current_keys(self) -> set[str]:
        return set(self.key_to_node)

    def expectation_keys(self, node: Node | None, limit: int = 8) -> list[str]:
        if node is None:
            return []
        base_key = self.key_of(node)
        keys = [base_key]
        for candidate in self.current_nodes:
            key = self.key_of(candidate)
            if key.startswith("id:") and key not in keys:
                keys.append(key)
            if len(keys) >= limit:
                break
        for candidate in self.current_nodes:
            key = self.key_of(candidate)
            if key.startswith("desc:") and key not in keys:
                keys.append(key)
            if len(keys) >= limit:
                break
        for candidate in self.current_nodes:
            key = self.key_of(candidate)
            if key.startswith("text:") and key not in keys:
                keys.append(key)
            if len(keys) >= limit:
                break
        return [key for key in keys if not key.startswith("pos:")][:limit]

    def risky_submit(self) -> tuple[str, str] | None:
        for node in self.current_nodes:
            if node.submit and not node.disabled:
                label = " ".join([node.text, node.name, node.dom_id, node.name_attr]).strip()
                word = risky_word(label)
                if word:
                    return label, word
        return None

    def find(self, target: str, climb: bool = False) -> Node | None:
        if not target:
            return None
        target = str(target).strip()
        nodes = self.current_nodes
        keyed_node = self.key_to_node.get(target)
        if keyed_node:
            candidates = [keyed_node]
        else:
            exact_id = [n for n in nodes if n.dom_id == target]
            exact_name_attr = [n for n in nodes if n.name_attr == target]
            exact_text = [n for n in nodes if target.lower() in {n.text.lower(), n.name.lower()}]
            partial = [n for n in nodes if target.lower() in n.text.lower() or target.lower() in n.name.lower()]
            candidates = exact_id or exact_name_attr or exact_text or partial
        candidates = sorted(candidates, key=lambda n: (not n.is_interactive, n.area))
        if not candidates:
            match = re.match(r"^(.+)#(\d+)$", target)
            if match:
                base, number = match.group(1), int(match.group(2))
                matches = [n for n in nodes if self.key_of(n).startswith("id:" + base) or
                           base.lower() in {n.text.lower(), n.name.lower()}]
                matches = sorted(matches, key=lambda n: n.bounds[1])
                if len(matches) >= number:
                    candidates = [matches[number - 1]]
        node = candidates[0] if candidates else None
        if node and climb and not node.clickable:
            parent_id = node.parent
            while parent_id >= 0:
                candidate = next((item for item in self.current_nodes if getattr(item, "_tree_id", -1) == parent_id), None)
                if candidate is not None and candidate.clickable:
                    node = candidate
                    break
                parent_id = candidate.parent if candidate is not None else -1
        return node

    def _traits(self, node: Node) -> list[str]:
        traits = []
        if node.clickable: traits.append("clickable")
        if node.focusable: traits.append("focusable")
        if node.scrollable: traits.append("scrollable")
        if node.checked is True: traits.append("checked")
        if node.selected is True: traits.append("selected")
        if node.expanded is True: traits.append("expanded")
        if node.expanded is False: traits.append("collapsed")
        if node.disabled: traits.append("disabled")
        if node.required: traits.append("required")
        if node.sensitive: traits.append("password")
        return traits

    def render_node(self, node: Node, depth: int = 0) -> str:
        parts = ["  " * depth + f"[{node.role_label}] \"{node.display_text}\""]
        if node.name and node.name != node.text:
            parts.append(f"content-desc: \"{node.name}\"")
        if node.dom_id:
            parts.append(f"id:{node.dom_id}")
        elif node.name_attr:
            parts.append(f"name:{node.name_attr}")
        if node.href:
            parts.append(f"href:{node.href[:60]}")
        if node.options:
            rendered = ", ".join(f'"{item[:40]}"' for item in node.options[:12])
            parts.append(f"options: [{rendered}]")
        traits = self._traits(node)
        if traits:
            parts[-1] = parts[-1] + f" ({', '.join(traits)})"
        return " ".join(parts)

    def render_tree(self, roots: list[Node]) -> str:
        lines: list[str] = []

        def walk(node: Node, depth: int) -> None:
            line = self.render_node(node, depth)
            key = self.key_of(node)
            counts = sum(1 for n in self.current_nodes if self.key_of(n) == key)
            if counts > 1:
                position = [n for n in self.current_nodes if self.key_of(n) == key].index(node) + 1
                if position > 1:
                    line += f" #{position}"
            lines.append(line)
            for child in node.children:
                walk(child, 0 if False else depth + 1)

        for root in roots:
            walk(root, 0)
        return "\n".join(lines) if lines else "(no visible elements detected)"

    def update(self, raw: dict, origin: str = "", header: str = "") -> ScreenState:
        roots, _ = build_tree(raw)
        nodes = self._flatten(roots)
        self.current_nodes = nodes
        mapping, _ = self._assign_keys(nodes)
        self.key_to_node = mapping
        tree_text = self.render_tree(roots)
        digest = hashlib.md5(
            (header + "\n" + tree_text).encode("utf-8"), usedforsecurity=False
        ).hexdigest()
        changed = digest != self.previous_hash
        keys = set(mapping)
        count = len(nodes)

        if self.previous_hash is None:
            mode, reason, overlap = "full", "first step", None
        elif origin and self.previous_origin and origin != self.previous_origin:
            mode, reason, overlap = "full", f"site changed to {origin}", None
        elif not self.previous_keys:
            mode, reason, overlap = "full", "no previous elements", None
        else:
            overlap = len(self.previous_keys & keys) / len(self.previous_keys)
            if overlap < self.overlap_threshold:
                mode, reason = "full", "major page change"
            elif not changed:
                mode, reason = "full", "no visible changes"
            else:
                mode, reason = ("full", "forced full tree") if self.always_full else ("diff", "same page")

        title = "Current UI Tree"
        if mode == "full":
            if reason == "first step":
                title += " (full — first step)"
            elif reason.startswith("site changed"):
                title += f" (full — page changed from \"{self.previous_origin or ''}\" to \"{origin}\")"
            elif reason == "major page change":
                overlap_text = round((overlap or 0) * 100)
                title += f" (full — page changed, only {overlap_text}% of the previous elements remain)"
            elif reason == "no visible changes":
                title += " (full — no visible changes detected, sending full tree for safety)"
            else:
                title += " (full)"
        else:
            title = "UI Changes since last action"

        if mode == "full":
            body = tree_text
            if len(body) > 14000:
                body = body[:14000] + f"\n... ({count} more elements not shown; scroll to see more)"
            prompt = f"{header}\n\n{title}:\n{body}"
        else:
            old_map = getattr(self, "_old_key_map", {})
            added = [key for key in mapping if key not in old_map]
            removed = [key for key in old_map if key not in mapping]
            changed_keys = [key for key in mapping if key in old_map and
                            (mapping[key].text, mapping[key].name, self._traits(mapping[key])) !=
                            (old_map[key].text, old_map[key].name, self._traits(old_map[key]))]
            unchanged = count - len(added) - len(changed_keys)
            sections = [f"{header}", "", f"{title} ({unchanged} elements unchanged):"]
            if added:
                sections.append("ADDED elements:")
                for key in added[:40]:
                    sections.append(f"  + [{key}] {self.render_node(mapping[key]).strip()}")
                if len(added) > 40:
                    sections.append(f"  ... ({len(added) - 40} more)")
            if removed:
                sections.append("REMOVED elements:")
                for key in removed[:40]:
                    sections.append(f"  - [{key}] {self.render_node(old_map[key]).strip()}")
                if len(removed) > 40:
                    sections.append(f"  ... ({len(removed) - 40} more)")
            if changed_keys:
                sections.append("CHANGED elements:")
                for key in changed_keys[:40]:
                    old = old_map[key]
                    new = mapping[key]
                    changes = []
                    if old.text != new.text:
                        changes.append(f'text: "{old.text}" -> "{new.text}"')
                    if old.name != new.name:
                        changes.append(f'content-desc: "{old.name}" -> "{new.name}"')
                    old_traits = set(self._traits(old))
                    new_traits = set(self._traits(new))
                    if new_traits - old_traits:
                        changes.append("+traits: " + ", ".join(sorted(new_traits - old_traits)))
                    if old_traits - new_traits:
                        changes.append("-traits: " + ", ".join(sorted(old_traits - new_traits)))
                    sections.append(f"  ~ [{key}] " + "; ".join(changes))
                if len(changed_keys) > 40:
                    sections.append(f"  ... ({len(changed_keys) - 40} more)")
            prompt = "\n".join(sections)
        self._old_key_map = mapping
        self.previous_hash = digest
        self.previous_origin = origin
        self.previous_keys = keys
        self.previous_nodes = list(nodes)
        return ScreenState(digest, changed, mode, reason, overlap, origin, count, prompt)
