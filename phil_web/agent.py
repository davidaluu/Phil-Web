# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import json
import logging
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .actions import Action, ActionError, ActionExecutor, parse_action
from .browser import BrowserError
from .model import INPUT_TOKEN_CATEGORIES, ModelError
from .prompts import (
    build_agent_prompt,
    build_agent_user_prompt_parts,
    build_planner_prompt,
)
from .safety import host_of, origin_of, risky_word
from .screen import ScreenTracker
from .shortcuts import RecordedStep, RunRecord


@dataclass
class RunResult:
    status: str
    steps: int
    message: str

    @property
    def success(self) -> bool:
        return self.status == "completed"


@dataclass
class RunStats:
    steps: int = 0
    planner_calls: int = 0
    agent_calls: int = 0
    full_trees: int = 0
    diff_trees: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    token_usage_reported: bool = False
    provider_prompt_calls: int = 0
    provider_completion_calls: int = 0
    provider_total_calls: int = 0
    input_token_estimates: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(INPUT_TOKEN_CATEGORIES, 0)
    )
    input_token_estimate_methods: set[str] = field(default_factory=set)
    waiting_for_user: float = 0.0
    elapsed: float = 0.0
    shortcut_replay: str = ""


class Agent:
    def __init__(self, browser, model, settings, confirm=None, handoff=None,
                 tracker=None, sleep=time.sleep, clock=time.monotonic) -> None:
        self.browser = browser
        self.model = model
        self.settings = settings
        self.confirm = confirm
        self.handoff = handoff
        self.tracker = tracker or ScreenTracker(settings.overlap_threshold, settings.always_send_full_tree)
        self.sleep = sleep
        self.clock = clock
        self.logger = logging.getLogger("phil_web")
        self.last_run: RunRecord | None = None
        self.last_stats = RunStats()
        self._user_wait_seconds = 0.0
        self.confirm = self._track_user_wait(confirm)
        self.handoff = self._track_user_wait(handoff)
        if (settings.confirm_risky or settings.confirm_new_domain) and confirm is None:
            raise ValueError("A confirm callback is required when confirmations are enabled.")

    def _track_user_wait(self, callback):
        if callback is None:
            return None

        def measured(*args, **kwargs):
            started = self.clock()
            try:
                return callback(*args, **kwargs)
            finally:
                elapsed = self.clock() - started
                self._user_wait_seconds += elapsed
                self.last_stats.waiting_for_user += elapsed

        return measured

    @property
    def waiting_for_user_seconds(self) -> float:
        return self._user_wait_seconds

    def reset_wait_timer(self) -> None:
        self._user_wait_seconds = 0.0

    def _visited_gates(self, action: Action, target_node=None) -> bool:
        if action.action in {"goto", "new_tab"}:
            url = action.url
            if action.action == "goto" and not url:
                return True
            if url:
                host = host_of(url)
                if self.settings.confirm_new_domain and host not in self.visited_hosts:
                    if self.confirm:
                        allowed = self.confirm(
                            f"This opens a site you have not visited in this run: {host}"
                        )
                        if not allowed:
                            return False
        if action.action in {"click", "double_click"} and target_node and target_node.href:
            host = host_of(target_node.href)
            if self.settings.confirm_new_domain and host and host not in self.visited_hosts:
                if self.confirm and not self.confirm(
                    f"This opens a site you have not visited in this run: {host}"
                ):
                    return False
        return True

    def _risky_gate(self, action: Action, target_node=None) -> bool:
        if not self.settings.confirm_risky or self.risky_approved:
            return True
        word = None
        label = ""
        if action.action in {"click", "double_click"} and target_node:
            label = " ".join([target_node.text, target_node.name, target_node.dom_id,
                              target_node.name_attr]).strip()
            word = risky_word(label)
        elif action.action == "press_key" and action.key == "Enter":
            for node in self.tracker.current_nodes:
                if node.submit and not node.disabled:
                    label = " ".join([node.text, node.name, node.dom_id, node.name_attr]).strip()
                    word = risky_word(label)
                    if word:
                        break
        if word:
            message = (
                f"This looks like a '{word}' control and may be hard to undo.\n"
                f"  Phil Web wants to run: {action.summary_line()}"
            )
            return bool(self.confirm and self.confirm(message))
        return True

    def _observe(self) -> tuple[object, object]:
        info = self.browser.page_info()
        raw = self.browser.snapshot()
        state = self.tracker.update(raw, origin=info.origin, header=info.header())
        self.logger.info("Page: %s", info.log_line())
        if state.mode == "full":
            self.last_stats.full_trees += 1
        else:
            self.last_stats.diff_trees += 1
        self.logger.info("Screen: %s", state.describe())
        return info, state

    def _observe_with_empty_retries(self) -> tuple[object, object]:
        info, state = self._observe()
        current_url = str(getattr(info, "url", "") or "").strip().rstrip("/").lower()
        if current_url in {"", "about:blank", "chrome://newtab"}:
            return info, state
        for retry in range(1, 5):
            if getattr(state, "element_count", None) != 0:
                return info, state
            self.logger.warning(
                "Page read returned 0 elements; retrying read %d/4 in 1 second.",
                retry,
            )
            self.sleep(1)
            info, state = self._observe()
        if getattr(state, "element_count", None) != 0:
            return info, state

        self.logger.warning("Page still has 0 elements after 4 retries; reloading once.")
        try:
            self.browser.reload()
            self.browser.wait_for_settle()
        except BrowserError as exc:
            if exc.fatal:
                raise
            self.logger.warning("Could not reload the empty page: %s", exc)
        info, state = self._observe()
        if getattr(state, "element_count", None) == 0:
            self.logger.warning(
                "Page rendered nothing after reload; sending the empty observation to the model."
            )
        return info, state

    def _plan(self, goal: str) -> tuple[list[str], str | None]:
        system, user = build_planner_prompt(goal)
        try:
            categories = {
                "full_ui_tree": "",
                "ui_diff": "",
                "conversation_history": user,
                "agent_overhead": system,
            }
            result = self.model.complete_json(
                system,
                user,
                self.model.settings.planner_model,
                token_categories=categories,
            )
            self.last_stats.planner_calls += 1
            call = self.model.last_call
            if call:
                self._count_call(call)
                self.logger.info("Model: planner call %.2fs%s",
                                 call.seconds, self._call_usage(call))
            plan = [str(step).strip() for step in result.get("plan", []) if str(step).strip()]
            if not plan:
                raise ValueError
            plan = plan[:10]
            start_url = result.get("start_url")
            return plan, start_url if isinstance(start_url, str) else None
        except (ModelError, ValueError) as exc:
            if isinstance(exc, ModelError) and exc.fatal:
                raise
            self.logger.warning("Could not create a usable plan; using the goal as a one-step plan.")
            return [goal], None

    def _count_call(self, call) -> None:
        if call.prompt_tokens is not None:
            self.last_stats.prompt_tokens += call.prompt_tokens
            self.last_stats.provider_prompt_calls += 1
        if call.completion_tokens is not None:
            self.last_stats.completion_tokens += call.completion_tokens
            self.last_stats.provider_completion_calls += 1
        if call.total_tokens is not None:
            self.last_stats.total_tokens += call.total_tokens
            self.last_stats.provider_total_calls += 1
        if any(value is not None for value in (
            call.prompt_tokens, call.completion_tokens, call.total_tokens
        )):
            self.last_stats.token_usage_reported = True
        for category, count in call.input_token_estimates.items():
            if category in self.last_stats.input_token_estimates:
                self.last_stats.input_token_estimates[category] += count
        if call.input_token_estimate_method:
            self.last_stats.input_token_estimate_methods.add(
                call.input_token_estimate_method
            )

    def _call_usage(self, call) -> str:
        provider_usage = (
            "provider tokens: "
            f"prompt={self._format_tokens(call.prompt_tokens)}, "
            f"completion={self._format_tokens(call.completion_tokens)}, "
            f"total={self._format_tokens(call.total_tokens)}"
        )
        estimates = self._format_input_estimates(
            call.input_token_estimates,
            call.input_token_estimate_method,
        )
        return f" | {provider_usage} | {estimates}"

    def _log_agent_model_response(self, step_number: int, call) -> None:
        self.logger.info(
            "Agent step %d | model: %s | raw model reply (%d characters):\n%s",
            step_number,
            call.model_name,
            len(call.raw_reply),
            call.raw_reply,
        )
        usage = call.usage
        model_dump = getattr(usage, "model_dump", None)
        if callable(model_dump):
            usage = model_dump(mode="json")
        completion_details = (
            usage.get("completion_tokens_details")
            if isinstance(usage, Mapping)
            else getattr(usage, "completion_tokens_details", None)
        )
        reasoning_tokens = (
            completion_details.get("reasoning_tokens")
            if isinstance(completion_details, Mapping)
            else getattr(completion_details, "reasoning_tokens", None)
        )
        self.logger.info(
            "Agent step %d | reasoning effort: %s | reasoning tokens: %s",
            step_number,
            getattr(self.model.settings, "reasoning_effort", ""),
            self._format_tokens(reasoning_tokens),
        )
        self.logger.info(
            "Agent step %d | full API usage: %s",
            step_number,
            json.dumps(usage, ensure_ascii=False, default=str),
        )

    @staticmethod
    def _format_tokens(value: int | None) -> str:
        return f"{value:,}" if value is not None else "not reported"

    @staticmethod
    def _format_input_estimates(
        estimates: dict[str, int], method: str | None
    ) -> str:
        categories = ", ".join(
            f"{INPUT_TOKEN_CATEGORIES[key]}={estimates.get(key, 0):,}"
            for key in INPUT_TOKEN_CATEGORIES
        )
        method_label = method or "unavailable"
        return f"estimated input breakdown ({method_label}): {categories}"

    def run(self, goal: str) -> RunResult:
        started = self.clock()
        self.last_stats = RunStats(elapsed=0)
        self.tracker.reset()
        self.visited_hosts = set()
        self.risky_approved = False
        self.last_run = RunRecord("failed", goal, [goal], [], self.settings.start_url)
        history: list[str] = []
        consecutive_errors = 0
        plan_index = 0
        repeat_signature = ""
        repeat_count = 0
        handoffs = 0
        ignored_done_actions = 0

        try:
            if self.settings.start_url:
                try:
                    self.browser.goto(self.settings.start_url)
                    self.browser.wait_for_settle()
                except BrowserError as exc:
                    if exc.fatal:
                        raise
                    self.logger.warning("Could not open START_URL: %s", exc)
                    if hasattr(exc, "fatal") and exc.fatal:
                        raise
            self.logger.info("Goal: %s", goal)
            plan, planner_start_url = self._plan(goal)
            self.last_run.plan = plan
            self.logger.info("Plan:")
            for index, step in enumerate(plan, 1):
                self.logger.info("  %d. %s", index, step)

            if planner_start_url:
                candidate_url = planner_start_url.strip()
                try:
                    parsed_url = urlsplit(candidate_url)
                    if parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname:
                        raise ValueError("Invalid planner start URL.")
                    parsed_url.port
                    candidate_url = self.browser.policy.check(candidate_url)
                except ValueError:
                    candidate_url = ""
                if candidate_url:
                    navigation = Action(action="goto", url=candidate_url)
                    if not self._visited_gates(navigation):
                        return self._finish(
                            started, "aborted", 0, "Confirmation declined.", history
                        )
                    try:
                        self.browser.goto(candidate_url)
                        self.browser.wait_for_settle()
                        self.logger.info("Navigated to start URL: %s", candidate_url)
                        plan_index = min(plan_index + 1, len(plan))
                    except BrowserError as exc:
                        if exc.fatal:
                            raise
                        self.logger.warning("Could not open planner start URL: %s", exc)

            executor = ActionExecutor(self.browser, self.tracker,
                                      self.settings.read_text_limit, self.sleep)
            for step_number in range(1, self.settings.max_steps + 1):
                self.last_stats.steps = step_number
                current_step = plan[plan_index] if plan_index < len(plan) else "Finish the goal"
                self.logger.info("Step %d/%d | plan step %d/%d: %s",
                                 step_number, self.settings.max_steps,
                                 plan_index + 1, len(plan), current_step)
                read_started = self.clock()
                try:
                    info, state = self._observe_with_empty_retries()
                except BrowserError as exc:
                    if exc.fatal:
                        raise
                    consecutive_errors += 1
                    self.logger.warning("Could not read the page: %s", exc)
                    if consecutive_errors >= 4:
                        return self._finish(started, "failed", consecutive_errors,
                                            "Screen reading failed repeatedly.", history)
                    self.sleep(1)
                    continue
                read_time = self.clock() - read_started
                host = host_of(info.url)
                if host:
                    self.visited_hosts.add(host)
                user, conversation_history = build_agent_user_prompt_parts(
                    goal, plan, plan_index, history, state.prompt_text,
                    confirmed=self.risky_approved
                )
                model_started = self.clock()
                previous_call = self.model.last_call
                try:
                    system = build_agent_prompt(self.settings.stuck_threshold)
                    token_categories = {
                        "full_ui_tree": state.prompt_text if state.mode == "full" else "",
                        "ui_diff": state.prompt_text if state.mode == "diff" else "",
                        "conversation_history": conversation_history,
                        "agent_overhead": system,
                    }
                    data = self.model.complete_json(
                        system,
                        user,
                        self.model.settings.agent_model,
                        token_categories=token_categories,
                    )
                    self.last_stats.agent_calls += 1
                    call = self.model.last_call
                    if call:
                        self._count_call(call)
                        self.logger.info("Model: agent call %.2fs%s",
                                         call.seconds, self._call_usage(call))
                    action = parse_action(data)
                except ModelError as exc:
                    if exc.fatal:
                        return self._finish(started, "failed", step_number, str(exc), history)
                    consecutive_errors += 1
                    history.append(f"{step_number}. model -> FAILED: {exc}")
                    if consecutive_errors >= 4:
                        return self._finish(started, "failed", step_number, str(exc), history)
                    continue
                except ActionError as exc:
                    consecutive_errors += 1
                    history.append(f"{step_number}. invalid reply -> FAILED: {exc}")
                    self.logger.warning("Result: FAILED %s", exc)
                    if consecutive_errors >= 4:
                        return self._finish(started, "failed", step_number, str(exc), history)
                    continue
                finally:
                    call = self.model.last_call
                    if call is not None and call is not previous_call:
                        self._log_agent_model_response(step_number, call)

                if action.action == "done":
                    if plan_index + 1 < len(plan) and ignored_done_actions < 3:
                        ignored_done_actions += 1
                        plan_index += 1
                        consecutive_errors = 0
                        history.append(
                            f"{step_number}. done ignored: plan steps remain"
                        )
                        self.logger.warning(
                            "Ignoring done action: plan steps remain (%d/3).",
                            ignored_done_actions,
                        )
                        continue
                    return self._finish(started, "completed", step_number,
                                        action.summary or "Goal completed.", history)
                if action.action == "stuck":
                    reason = action.reason or "The agent is stuck."
                    handoff_terms = ["login", "sign-in", "captcha", "two-factor", "2fa",
                                     "verification code", "verify you", "not a robot", "one-time code"]
                    if (handoffs < 3 and self.settings.human_handoff and not self.browser.headless and
                        any(term in reason.lower() for term in handoff_terms)):
                        message = f"! Phil Web needs your help: {reason}\n"
                        message += "  Finish it in the browser window, then press Enter to continue (or type 'stop' to end the task)."
                        if self.handoff and self.handoff(message):
                            handoffs += 1
                            history.append(f"{step_number}. manual step -> OK: the user completed a step by hand")
                            consecutive_errors = 0
                            continue
                        return self._finish(started, "stuck", step_number, reason, history)
                    if any(term in reason.lower() for term in handoff_terms) and self.browser.headless:
                        reason += " (Run without --headless so you can complete this step by hand.)"
                    return self._finish(started, "stuck", step_number, reason, history)
                if action.action == "confirm":
                    if self.settings.confirm_risky:
                        allowed = bool(self.confirm and self.confirm(
                            f"Phil Web asks: {action.summary}"
                        ))
                        if not allowed:
                            return self._finish(started, "aborted", step_number,
                                                "Confirmation declined.", history)
                    self.risky_approved = True
                    continue

                unchanged = not state.changed
                is_scroll = action.action in {"scroll_forward", "scroll_backward"}
                if action.action != "wait" and not is_scroll:
                    if action.signature == repeat_signature and unchanged:
                        repeat_count += 1
                    else:
                        repeat_signature = action.signature
                        repeat_count = 1 if unchanged else 0
                    if repeat_count > self.settings.stuck_threshold:
                        message = f"Repeated '{action.summary_line()}' more than {self.settings.stuck_threshold} times without the page changing."
                        return self._finish(started, "stuck", step_number, message, history)

                target_node = self.tracker.find(action.target or "", climb=True) if action.target else None
                resolved_target = None
                if action.action == "click" and target_node is None and action.target:
                    resolved_target = self.browser.resolve_click_target(action.target)
                safety_target = resolved_target or target_node
                if not self._risky_gate(action, safety_target):
                    return self._finish(started, "aborted", step_number, "Confirmation declined.", history)
                if not self._visited_gates(action, safety_target):
                    return self._finish(started, "aborted", step_number, "Confirmation declined.", history)

                origin_before = info.origin
                expectation_keys = self.tracker.expectation_keys(target_node) if target_node else []
                action_started = self.clock()
                try:
                    result = executor.execute(action, resolved_target=resolved_target)
                except BrowserError as exc:
                    if exc.fatal:
                        return self._finish(started, "failed", step_number, str(exc), history)
                    result = type("Result", (), {"ok": False, "detail": str(exc), "sensitive": False})()
                action_time = self.clock() - action_started
                detail = result.detail
                mask = getattr(result, "sensitive", False)
                if is_scroll:
                    if getattr(result, "progressed", False):
                        repeat_signature = action.signature
                        repeat_count = 0
                    elif getattr(result, "scroll_boundary", False):
                        if action.signature == repeat_signature:
                            repeat_count += 1
                        else:
                            repeat_signature = action.signature
                            repeat_count = 1
                        if repeat_count > self.settings.stuck_threshold:
                            return self._finish(
                                started,
                                "stuck",
                                step_number,
                                f"Repeated '{action.summary_line()}' after verifying the page and available nested containers could not scroll.",
                                history,
                            )
                if action.action == "read_text":
                    self.last_run.read_text_used = True
                if getattr(result, "ok", False):
                    consecutive_errors = 0
                    if getattr(result, "sensitive", False):
                        self.last_run.typed_secret = True
                    self.last_run.steps.append(RecordedStep(
                        action.as_dict(), expectation_keys, origin_before, action.plan_step_done
                    ))
                    history.append(f"{step_number}. {json.dumps(action.as_dict(), ensure_ascii=False)} -> OK: {detail[:300]}")
                    self.logger.info("Action: %s", action.summary_line(mask_text=mask))
                    self.logger.info("Result: %s", detail)
                    if action.plan_step_done:
                        if plan_index < len(plan):
                            plan_index += 1
                        if plan_index >= len(plan):
                            self.last_run.status = "completed"
                            return self._finish(started, "completed", step_number,
                                                "All plan steps completed.", history)
                        self.logger.info("Plan step done. Next: %d/%d %s",
                                         plan_index + 1, len(plan), plan[plan_index])
                    settle_started = self.clock()
                    self.browser.wait_for_settle()
                    settle_time = self.clock() - settle_started
                else:
                    consecutive_errors += 1
                    history.append(f"{step_number}. {action.signature} -> FAILED: {detail[:300]}")
                    self.logger.warning("Result: FAILED %s", detail)
                    settle_time = 0
                    if consecutive_errors >= 4:
                        return self._finish(started, "failed", step_number, detail, history)
                model_time = self.clock() - model_started
                self.logger.info("Timing: read %.2fs | model %.2fs | action %.2fs | settle %.2fs",
                                 read_time, model_time, action_time, settle_time)
            return self._finish(started, "max_steps", self.settings.max_steps,
                                f"Stopped after {self.settings.max_steps} steps without finishing. Raise MAX_STEPS in .env to allow more.",
                                history)
        except KeyboardInterrupt:
            self.logger.info("Interrupted by user.")
            return self._finish(started, "aborted", self.last_stats.steps,
                                "Interrupted by user.", history)
        except BrowserError as exc:
            return self._finish(started, "failed", self.last_stats.steps, str(exc), history)

    def _finish(self, started: float, status: str, steps: int, message: str,
                history: list[str]) -> RunResult:
        elapsed = self.clock() - started
        self.last_stats.elapsed = max(0.0, elapsed - self.last_stats.waiting_for_user)
        self.last_stats.steps = steps
        self.last_run.status = status
        self._log_summary(status)
        return RunResult(status, steps, message)

    def _log_summary(self, status: str) -> None:
        stats = self.last_stats
        if stats.token_usage_reported:
            provider_tokens = (
                f"provider tokens: prompt={self._format_tokens(stats.prompt_tokens) if stats.provider_prompt_calls else 'not reported'}, "
                f"completion={self._format_tokens(stats.completion_tokens) if stats.provider_completion_calls else 'not reported'}, "
                f"total={self._format_tokens(stats.total_tokens) if stats.provider_total_calls else 'not reported'}"
            )
        else:
            provider_tokens = "provider tokens: not reported"
        estimate_method = (
            ", ".join(sorted(stats.input_token_estimate_methods))
            if stats.input_token_estimate_methods else "unavailable"
        )
        input_estimates = self._format_input_estimates(
            stats.input_token_estimates,
            estimate_method,
        )
        self.logger.info(
            "Run summary: status=%s | time=%.1fs | waiting for user=%.1fs | steps=%d | model calls=%d "
            "(planner %d, agent %d) | trees: %d full, %d diff | %s | %s | shortcut: %s",
            status, stats.elapsed, stats.waiting_for_user, stats.steps,
            stats.planner_calls + stats.agent_calls, stats.planner_calls, stats.agent_calls,
            stats.full_trees, stats.diff_trees, provider_tokens, input_estimates,
            stats.shortcut_replay or "none",
        )

    def replay(self, shortcut: dict) -> RunResult:
        name = shortcut["name"]
        steps = shortcut["steps"]
        started = self.clock()
        self.last_stats = RunStats(elapsed=0)
        self.last_stats.shortcut_replay = f"'{name}' (0 steps replayed)"
        self.tracker.reset()
        self.visited_hosts = set()
        self.risky_approved = False
        self.last_run = RunRecord("completed", shortcut["goal"], shortcut["plan"], [],
                                  shortcut.get("start_url"))
        self.logger.info("Replaying shortcut '%s' (%d steps)", name, len(steps))

        try:
            if shortcut.get("start_url"):
                self.browser.goto(shortcut["start_url"])
                self.browser.wait_for_settle()
            history = []
            replayed = 0
            for index, recorded in enumerate(steps, 1):
                try:
                    info, state = self._observe()
                except BrowserError as exc:
                    return self._fallback_from_replay(
                        shortcut, history, replayed, index, len(steps),
                        f"page could not be read ({exc})", started
                    )
                action = parse_action(recorded["action"])
                match = 1.0
                origin_ok = True
                if action.action not in {"goto", "back", "forward", "reload"}:
                    expected = recorded.get("expects") or []
                    if expected:
                        present = sum(1 for key in expected if key in self.tracker.current_keys())
                        match = present / len(expected)
                    recorded_origin = recorded.get("origin", "")
                    origin_ok = (not recorded_origin or not info.origin or
                                 recorded_origin == info.origin)
                else:
                    match = 1.0
                self.logger.info("Replay step %d/%d: %s | match %d%% (%d/%d)",
                                 index, len(steps), action.summary_line(),
                                 round(match * 100),
                                 round(match * len(recorded.get("expects", []) or [])),
                                 len(recorded.get("expects", []) or []))
                if match < self.settings.shortcut_overlap or not origin_ok:
                    self.logger.warning(
                        "Shortcut stopped at step %d: only %d%% of the expected elements are on the page (need %d%%). "
                        "Handing over to the AI to finish the task.",
                        index, round(match * 100), round(self.settings.shortcut_overlap * 100)
                    )
                    return self._continue_normal_after_replay(
                        shortcut, history, replayed, plan_done_replayed=(
                            sum(1 for step in steps[:replayed] if step.get("planStepDone"))
                        )
                    )

                target_node = self.tracker.find(action.target or "", climb=True) if action.target else None
                if not self._risky_gate(action, target_node):
                    return self._finish(started, "aborted", replayed,
                                        "Confirmation declined.", history)
                executor = ActionExecutor(self.browser, self.tracker,
                                          self.settings.read_text_limit, self.sleep)
                try:
                    result = executor.execute(action)
                except BrowserError as exc:
                    if exc.fatal:
                        return self._finish(started, "failed", replayed, str(exc), history)
                    result = type("Result", (), {"ok": False, "detail": str(exc), "sensitive": False})()
                if not getattr(result, "ok", False):
                    self.logger.warning(
                        "Shortcut stopped at step %d: action failed. Handing over to the AI to finish the task.",
                        index
                    )
                    return self._continue_normal_after_replay(
                        shortcut, history, replayed,
                        sum(1 for step in steps[:replayed] if step.get("planStepDone"))
                    )
                replayed += 1
                history.append(f"{replayed}. {json.dumps(action.as_dict(), ensure_ascii=False)} -> OK: {result.detail[:300]}")
                self.last_run.steps.append(RecordedStep(
                    action.as_dict(), recorded.get("expects", []),
                    recorded.get("origin", ""), bool(recorded.get("planStepDone"))
                ))
                if index < len(steps):
                    self.sleep(self.settings.stabilize_delay)
            self.last_stats.shortcut_replay = f"'{name}' ({replayed} steps replayed)"
            self.last_run.status = "completed"
            return self._finish(started, "completed", replayed,
                                f"Replayed shortcut '{name}' ({replayed} steps, no model calls).",
                                history)
        except KeyboardInterrupt:
            return self._finish(started, "aborted", replayed if 'replayed' in locals() else 0,
                                "Interrupted by user.", [])

    def _fallback_from_replay(self, shortcut, history, replayed, index, total, reason, started):
        self.logger.warning(
            "Shortcut stopped at step %d: %s. Handing over to the AI to finish the task.",
            index, reason
        )
        return self._continue_normal_after_replay(
            shortcut, history, replayed,
            sum(1 for step in shortcut["steps"][:replayed] if step.get("planStepDone"))
        )

    def _continue_normal_after_replay(self, shortcut, history, replayed, plan_done_replayed):
        self.last_stats.shortcut_replay = f"'{shortcut['name']}' ({replayed} steps replayed)"
        result = self.run(shortcut["goal"])
        result.steps += replayed
        self.last_stats.steps = result.steps
        return result
