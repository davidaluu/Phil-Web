# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import json
import re
from dataclasses import dataclass

from .browser import BrowserError


class ActionError(Exception):
    """Raised when a model action is invalid."""


@dataclass
class Action:
    action: str
    target: str | None = None
    text: str | None = None
    value: str | None = None
    key: str | None = None
    url: str | None = None
    index: int | None = None
    amount: float = 1.0
    summary: str | None = None
    reason: str | None = None
    plan_step_done: bool = False

    def as_dict(self) -> dict:
        result: dict = {"action": self.action}
        if self.target is not None: result["target"] = self.target
        if self.text is not None: result["text"] = self.text
        if self.value is not None: result["value"] = self.value
        if self.key is not None: result["key"] = self.key
        if self.url is not None: result["url"] = self.url
        if self.index is not None: result["index"] = self.index
        if self.action in {"scroll_forward", "scroll_backward"}: result["amount"] = self.amount
        if self.summary is not None: result["summary"] = self.summary
        if self.reason is not None: result["reason"] = self.reason
        if self.plan_step_done: result["planStepDone"] = True
        return result

    @property
    def signature(self) -> str:
        return json.dumps(self.as_dict(), sort_keys=True, ensure_ascii=False)

    def summary_line(self, mask_text: bool = False) -> str:
        action = self.action
        if action in {"click", "double_click", "hover"}:
            return f"{action} target='{self.target}'"
        if action == "type":
            text = "[hidden]" if mask_text else (self.text or "")
            text = text[:30]
            return f"type target='{self.target}' text=\"{text}\""
        if action == "select_option":
            return f"select_option target='{self.target}' value=\"{self.value or ''}\""
        if action == "press_key":
            return f"press_key key='{self.key}'"
        if action in {"scroll_forward", "scroll_backward"}:
            target = f" target='{self.target}'" if self.target else ""
            return f"{action}{target} amount={self.amount:.1f}"
        if action == "goto":
            return f"goto url={self.url}"
        if action == "new_tab":
            return "new_tab" + (f" url={self.url}" if self.url else "")
        if action == "switch_tab":
            return f"switch_tab index={self.index}"
        if action in {"confirm", "done", "stuck"}:
            value = self.summary or self.reason or ""
            return f"{action} {value}"
        return action


@dataclass
class ExecutionResult:
    ok: bool
    detail: str
    sensitive: bool = False
    progressed: bool | None = None
    scroll_boundary: bool | None = None


class ActionExecutor:
    def __init__(self, browser, tracker, read_text_limit: int = 4000, sleep=None) -> None:
        self.browser = browser
        self.tracker = tracker
        self.read_text_limit = read_text_limit
        self.sleep = sleep or (lambda seconds: __import__("time").sleep(seconds))

    def execute(self, action: Action, resolved_target=None) -> ExecutionResult:
        try:
            if action.action == "click":
                node = self.tracker.find(action.target or "", climb=True)
                if not node:
                    if resolved_target is not None:
                        return ExecutionResult(
                            True, self.browser.click_resolved_target(resolved_target)
                        )
                    return ExecutionResult(False, f"Element not found: '{action.target}'. Use an id or text that appears in the UI tree.")
                if node.disabled:
                    return ExecutionResult(False, f"'{node.text or node.name or action.target}' is disabled.")
                detail = self.browser.click(node.ref)
                return ExecutionResult(True, detail)
            if action.action == "double_click":
                node = self.tracker.find(action.target or "", climb=True)
                if not node:
                    return ExecutionResult(False, f"Element not found: '{action.target}'. Use an id or text that appears in the UI tree.")
                if node.disabled:
                    return ExecutionResult(False, f"'{node.text or node.name or action.target}' is disabled.")
                return ExecutionResult(True, self.browser.double_click(node.ref))
            if action.action == "hover":
                node = self.tracker.find(action.target or "", climb=True)
                if not node:
                    return ExecutionResult(False, f"Element not found: '{action.target}'. Use an id or text that appears in the UI tree.")
                return ExecutionResult(True, self.browser.hover(node.ref))
            if action.action == "type":
                node = self.tracker.find(action.target or "", climb=False)
                if not node:
                    return ExecutionResult(False, f"Element not found: '{action.target}'. Use an id or text that appears in the UI tree.")
                if node.disabled:
                    return ExecutionResult(False, f"'{node.text or node.name or action.target}' is disabled.")
                method = self.browser.type_text(node.ref, action.text or "")
                return ExecutionResult(True, f"Typed text ({method}).", sensitive=node.sensitive)
            if action.action == "select_option":
                node = self.tracker.find(action.target or "", climb=False)
                if not node:
                    return ExecutionResult(False, f"Element not found: '{action.target}'. Use an id or text that appears in the UI tree.")
                if node.disabled:
                    return ExecutionResult(False, f"'{node.text or node.name or action.target}' is disabled.")
                return ExecutionResult(True, self.browser.select_option(node.ref, action.value or ""))
            if action.action == "press_key":
                return ExecutionResult(True, self.browser.press_key(action.key or ""))
            if action.action in {"scroll_forward", "scroll_backward"}:
                node = self.tracker.find(action.target or "", climb=False) if action.target else None
                scrollable = node if node and node.scrollable else None
                outcome = self.browser.scroll(
                    scrollable.ref if scrollable else None,
                    action.amount,
                    action.action == "scroll_forward",
                    target=action.target if action.target and not scrollable else None,
                )
                return ExecutionResult(
                    True,
                    outcome.message,
                    progressed=outcome.moved or outcome.target_found,
                    scroll_boundary=outcome.boundary,
                )
            if action.action == "goto":
                return ExecutionResult(True, self.browser.goto(action.url or ""))
            if action.action == "back":
                return ExecutionResult(True, self.browser.back())
            if action.action == "forward":
                return ExecutionResult(True, self.browser.forward())
            if action.action == "reload":
                return ExecutionResult(True, self.browser.reload())
            if action.action == "new_tab":
                return ExecutionResult(True, self.browser.new_tab(action.url))
            if action.action == "switch_tab":
                return ExecutionResult(True, self.browser.switch_tab(action.index or 1))
            if action.action == "close_tab":
                return ExecutionResult(True, self.browser.close_tab())
            if action.action == "wait":
                self.sleep(2)
                return ExecutionResult(True, "Waited 2 seconds.")
            if action.action == "read_text":
                node = self.tracker.find(action.target or "", climb=False) if action.target else None
                text = self.browser.read_text(node.ref if node else None, self.read_text_limit)
                return ExecutionResult(True, text)
            return ExecutionResult(False, f"Action '{action.action}' is handled by the agent.")
        except BrowserError as exc:
            if exc.fatal:
                raise
            return ExecutionResult(False, str(exc))


KEYS = {
    "enter": "Enter", "return": "Enter",
    "tab": "Tab", "escape": "Escape", "esc": "Escape",
    "backspace": "Backspace", "delete": "Delete",
    "arrowup": "ArrowUp", "up": "ArrowUp",
    "arrowdown": "ArrowDown", "down": "ArrowDown",
    "arrowleft": "ArrowLeft", "left": "ArrowLeft",
    "arrowright": "ArrowRight", "right": "ArrowRight",
    "pageup": "PageUp", "pagedown": "PageDown",
    "home": "Home", "end": "End", "space": "Space",
}


def _target(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if value.get("id") is not None:
            return str(value["id"])
        if value.get("text") is not None:
            return str(value["text"])
    return ""


def parse_action(data: object) -> Action:
    if not isinstance(data, dict):
        raise ActionError("The reply must be a JSON object.")
    action = data.get("action")
    if not isinstance(action, str):
        raise ActionError("The action field must be a string.")
    action = action.strip()
    target_actions = {"click", "double_click", "hover", "type", "select_option"}
    target = _target(data.get("target")) if "target" in data else None
    if action in target_actions and not target:
        raise ActionError(f"The '{action}' action requires a target.")
    if action == "type" and "text" not in data:
        raise ActionError("The 'type' action requires text.")
    if action == "select_option":
        value = data.get("value", data.get("text"))
        if not isinstance(value, str):
            raise ActionError("The 'select_option' action requires a value.")
    if action == "press_key":
        key_value = data.get("key")
        if not isinstance(key_value, str):
            raise ActionError("The 'press_key' action requires a key.")
        normalized = KEYS.get(key_value.lower(), KEYS.get(key_value))
        if key_value == " ":
            normalized = "Space"
        if normalized is None:
            raise ActionError("Unsupported key. Only navigation and editing keys are allowed.")
    if action in {"scroll_forward", "scroll_backward"}:
        amount = data.get("amount", 1.0)
        if not isinstance(amount, (int, float)) or isinstance(amount, bool):
            raise ActionError("Scroll amount must be a number.")
        amount = max(0.1, min(1.0, float(amount)))
    if action == "goto" and not isinstance(data.get("url"), str):
        raise ActionError("The 'goto' action requires a url.")
    if action == "new_tab" and "url" in data and not isinstance(data["url"], str):
        raise ActionError("The 'new_tab' url must be a string.")
    if action == "switch_tab":
        index = data.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or index < 1:
            raise ActionError("The 'switch_tab' index must be a whole number at least 1.")
    if action == "confirm" and not isinstance(data.get("summary"), str):
        raise ActionError("The 'confirm' action requires a summary.")
    if action == "done" and not isinstance(data.get("summary"), str):
        raise ActionError("The 'done' action requires a summary.")
    if action == "stuck" and not isinstance(data.get("reason"), str):
        raise ActionError("The 'stuck' action requires a reason.")

    valid = {"click","double_click","hover","type","select_option","press_key","scroll_forward",
             "scroll_backward","goto","back","forward","reload","new_tab","switch_tab","close_tab",
             "wait","read_text","confirm","done","stuck"}
    if action not in valid:
        raise ActionError(f"Unknown action '{action}'.")

    plan_done = data.get("planStepDone", data.get("plan_step_done", False))
    if isinstance(plan_done, str):
        plan_done = plan_done.lower() == "true"
    elif not isinstance(plan_done, bool):
        plan_done = False
    return Action(
        action=action,
        target=target,
        text=str(data["text"]) if action == "type" else None,
        value=str(data.get("value", data.get("text"))) if action == "select_option" else None,
        key=normalized if action == "press_key" else None,
        url=str(data["url"]) if action in {"goto", "new_tab"} and "url" in data else None,
        index=data.get("index") if action == "switch_tab" else None,
        amount=amount if action in {"scroll_forward", "scroll_backward"} else 1.0,
        summary=str(data["summary"]) if action in {"confirm", "done"} else None,
        reason=str(data["reason"]) if action == "stuck" else None,
        plan_step_done=plan_done,
    )
