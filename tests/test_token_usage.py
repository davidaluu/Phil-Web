# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import logging
import unittest
from io import StringIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

import tiktoken

from phil_web.agent import Agent
from phil_web.model import ModelClient


class ModelTokenEstimateTests(unittest.TestCase):
    def test_model_call_uses_model_tokenizer_and_preserves_provider_usage(self) -> None:
        settings = SimpleNamespace(
            api_key="test",
            api_base_url="https://api.example/v1",
            model_name="gpt-4o",
            request_timeout=5,
            max_retries=0,
            json_mode=False,
            temperature=None,
        )
        with patch("phil_web.model.OpenAI") as openai:
            response = SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
                usage=SimpleNamespace(prompt_tokens=40, completion_tokens=5, total_tokens=45),
            )
            openai.return_value.chat.completions.create.return_value = response
            client = ModelClient(settings)
            categories = {
                "full_ui_tree": '[Button] "Continue"',
                "ui_diff": "",
                "conversation_history": "Goal: continue",
                "agent_overhead": "Follow the action schema.",
            }

            result = client.complete_json(
                "system",
                "user",
                token_categories=categories,
            )

        encoding = tiktoken.encoding_for_model("gpt-4o")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(client.last_call.prompt_tokens, 40)
        self.assertEqual(client.last_call.completion_tokens, 5)
        self.assertEqual(client.last_call.total_tokens, 45)
        self.assertEqual(
            client.last_call.input_token_estimates,
            {
                key: len(encoding.encode(text, disallowed_special=()))
                for key, text in categories.items()
            },
        )
        self.assertEqual(
            client.last_call.input_token_estimate_method,
            f"tiktoken/{encoding.name}",
        )

    def test_unknown_model_uses_labeled_cl100k_fallback(self) -> None:
        from phil_web.model import _estimate_input_tokens

        estimates, method = _estimate_input_tokens(
            "custom-local-model",
            {"full_ui_tree": "A button", "ui_diff": ""},
        )

        self.assertEqual(method, "tiktoken/cl100k_base fallback (unknown model)")
        encoding = tiktoken.get_encoding("cl100k_base")
        self.assertEqual(estimates["full_ui_tree"], len(encoding.encode("A button")))
        self.assertEqual(estimates["ui_diff"], 0)


class AgentTokenLogTests(unittest.TestCase):
    def test_logs_per_call_and_aggregated_category_estimates(self) -> None:
        browser = Mock()
        browser.page_info.return_value = SimpleNamespace(
            url="https://example.com",
            origin="https://example.com",
            header=lambda: "Example Domain",
            log_line=lambda: "https://example.com | Example Domain",
        )
        browser.snapshot.return_value = {"text": "Example Domain"}

        model = Mock()
        model.settings = SimpleNamespace(planner_model="gpt-4o", agent_model="gpt-4o")
        call_index = 0
        token_categories_by_call = []
        estimates_by_call = [
            {
                "full_ui_tree": 0,
                "ui_diff": 0,
                "conversation_history": 5,
                "agent_overhead": 7,
            },
            {
                "full_ui_tree": 11,
                "ui_diff": 0,
                "conversation_history": 13,
                "agent_overhead": 17,
            },
            {
                "full_ui_tree": 0,
                "ui_diff": 19,
                "conversation_history": 23,
                "agent_overhead": 29,
            },
        ]
        responses = [
            {"plan": ["Read the visible page"]},
            {"action": "wait"},
            {"action": "done", "summary": "Read the visible page."},
        ]

        def complete_json(system, user, model_name, *, token_categories):
            nonlocal call_index
            token_categories_by_call.append(token_categories)
            model.last_call = SimpleNamespace(
                seconds=0.1,
                prompt_tokens=12,
                completion_tokens=3,
                total_tokens=15,
                input_token_estimates=estimates_by_call[call_index],
                input_token_estimate_method="tiktoken/o200k_base",
                model_name="gpt-4o",
                raw_reply='{"action":"done"}',
                usage=None,
            )
            result = responses[call_index]
            call_index += 1
            return result

        model.complete_json.side_effect = complete_json
        tracker = Mock()
        tracker.update.side_effect = [
            SimpleNamespace(
                mode="full",
                describe=lambda: "full page",
                prompt_text="FULL UI TREE",
                changed=True,
            ),
            SimpleNamespace(
                mode="diff",
                describe=lambda: "page diff",
                prompt_text="UI DIFF",
                changed=True,
            ),
        ]
        tracker.find.return_value = None
        tracker.expectation_keys.return_value = []
        settings = SimpleNamespace(
            overlap_threshold=0.4,
            always_send_full_tree=False,
            confirm_risky=False,
            confirm_new_domain=False,
            start_url="",
            max_steps=3,
            read_text_limit=4000,
            stuck_threshold=4,
        )

        logger = logging.getLogger("phil_web")
        output = StringIO()
        handler = logging.StreamHandler(output)
        logger.addHandler(handler)
        previous_level = logger.level
        logger.setLevel(logging.INFO)
        try:
            result = Agent(
                browser, model, settings, tracker=tracker, sleep=Mock()
            ).run("Read the page")
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)

        self.assertEqual(result.status, "completed")
        self.assertTrue(
            token_categories_by_call[0]["agent_overhead"].startswith("You are Phil Web, the")
        )
        self.assertEqual(token_categories_by_call[0]["conversation_history"], "Goal: Read the page")
        self.assertEqual(token_categories_by_call[1]["full_ui_tree"], "FULL UI TREE")
        self.assertEqual(token_categories_by_call[1]["ui_diff"], "")
        self.assertTrue(token_categories_by_call[1]["conversation_history"].startswith("Goal:"))
        self.assertEqual(token_categories_by_call[2]["full_ui_tree"], "")
        self.assertEqual(token_categories_by_call[2]["ui_diff"], "UI DIFF")
        logs = output.getvalue()
        self.assertIn("provider tokens: prompt=12, completion=3, total=15", logs)
        self.assertIn("estimated input breakdown (tiktoken/o200k_base)", logs)
        self.assertIn("full UI trees=11", logs)
        self.assertIn("UI diffs=19", logs)
        self.assertIn("conversation history=41", logs)
        self.assertIn("agent overhead=53", logs)
        self.assertIn("prompt=36, completion=9, total=45", logs)


if __name__ == "__main__":
    unittest.main()
