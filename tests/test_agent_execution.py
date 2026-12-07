# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from phil_web.agent import Agent
from phil_web.browser import ScrollOutcome


class AgentExecutionTests(unittest.TestCase):
    def test_run_executes_a_read_only_browser_action_and_finishes(self) -> None:
        browser = Mock()
        browser.page_info.return_value = SimpleNamespace(
            url="https://example.com",
            origin="https://example.com",
            header=lambda: "Example Domain",
            log_line=lambda: "https://example.com | Example Domain",
        )
        browser.snapshot.return_value = {"text": "Example Domain"}
        browser.read_text.return_value = "Example Domain"

        model = Mock()
        model.settings = SimpleNamespace(planner_model="test-model", agent_model="test-model")
        model.last_call = None
        model.complete_json.side_effect = [
            {"plan": ["Read the visible page text"]},
            {"action": "read_text", "target": "body", "planStepDone": True},
        ]

        tracker = Mock()
        tracker.update.return_value = SimpleNamespace(
            mode="full",
            describe=lambda: "full page",
            prompt_text="Example Domain",
            changed=True,
        )
        tracker.find.return_value = SimpleNamespace(ref="body")
        tracker.expectation_keys.return_value = []

        settings = SimpleNamespace(
            overlap_threshold=0.4,
            always_send_full_tree=False,
            confirm_risky=False,
            confirm_new_domain=False,
            start_url="",
            max_steps=2,
            read_text_limit=4000,
            stuck_threshold=4,
        )
        agent = Agent(browser, model, settings, tracker=tracker, sleep=Mock())

        result = agent.run("Read the page")

        self.assertEqual(result.status, "completed")
        self.assertTrue(agent.last_run.read_text_used)
        browser.read_text.assert_called_once_with("body", 4000)
        self.assertEqual(model.complete_json.call_count, 2)

    def test_repeated_scrolls_with_real_movement_do_not_trigger_stuck_detection(self) -> None:
        browser = Mock()
        browser.page_info.return_value = SimpleNamespace(
            url="https://example.com",
            origin="https://example.com",
            header=lambda: "Example Domain | Scroll: 0/2000px",
            log_line=lambda: "https://example.com | Example Domain",
        )
        browser.snapshot.return_value = {"text": "same visible content"}
        browser.scroll.return_value = ScrollOutcome(
            moved=True,
            target_found=False,
            boundary=False,
            message="Scrolled page from 0 to 600/2000 px.",
        )

        model = Mock()
        model.settings = SimpleNamespace(planner_model="test-model", agent_model="test-model")
        model.last_call = None
        model.complete_json.side_effect = [
            {"plan": ["Find the next section"]},
            {"action": "scroll_forward"},
            {"action": "scroll_forward"},
            {"action": "scroll_forward"},
            {"action": "done", "summary": "Found the next section."},
        ]

        tracker = Mock()
        tracker.update.return_value = SimpleNamespace(
            mode="diff",
            describe=lambda: "unchanged",
            prompt_text="Example Domain",
            changed=False,
        )
        settings = SimpleNamespace(
            overlap_threshold=0.4,
            always_send_full_tree=False,
            confirm_risky=False,
            confirm_new_domain=False,
            start_url="",
            max_steps=4,
            read_text_limit=4000,
            stuck_threshold=1,
        )
        agent = Agent(browser, model, settings, tracker=tracker, sleep=Mock())

        result = agent.run("Find the next section")

        self.assertEqual(result.status, "completed")
        self.assertEqual(browser.scroll.call_count, 3)


if __name__ == "__main__":
    unittest.main()
