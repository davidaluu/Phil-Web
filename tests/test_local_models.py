# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main
from phil_web.config import ConfigError, is_local_endpoint, load_settings
from phil_web.model import ModelClient, ModelError


class LocalEndpointConfigurationTests(unittest.TestCase):
    def test_empty_api_key_is_allowed_for_local_ollama_lm_studio_and_custom_endpoints(self) -> None:
        for endpoint in (
            "http://localhost:11434/v1",
            "http://127.0.0.1:1234/v1",
            "http://192.168.1.25:8000/v1",
            "http://ollama:11434/v1",
            "http://modelbox.local:8000/v1",
        ):
            with self.subTest(endpoint=endpoint):
                environment = {
                    "API_KEY": "",
                    "API_BASE_URL": endpoint,
                    "MODEL_NAME": "local-model",
                }
                with patch("phil_web.config._environment", return_value=environment):
                    settings = load_settings()
                self.assertEqual(settings.api_key, "")
                self.assertEqual(settings.api_base_url, endpoint)

    def test_empty_api_key_remains_required_for_nonlocal_endpoint(self) -> None:
        with (
            patch("phil_web.config._environment", return_value={
                "API_KEY": "",
                "API_BASE_URL": "https://models.example/v1",
            }),
            self.assertRaisesRegex(ConfigError, "API_KEY is missing"),
        ):
            load_settings()

    def test_example_placeholder_key_is_ignored_for_local_endpoint(self) -> None:
        with patch("phil_web.config._environment", return_value={
            "API_KEY": "your-key-here",
            "API_BASE_URL": "http://localhost:11434/v1",
        }):
            settings = load_settings()

        self.assertEqual(settings.api_key, "")

    def test_endpoint_classification(self) -> None:
        self.assertTrue(is_local_endpoint("http://[::1]:11434/v1"))
        self.assertFalse(is_local_endpoint("https://api.example.com/v1"))


class ModelConnectionTests(unittest.TestCase):
    def settings(
        self,
        api_base_url: str = "http://localhost:11434/v1",
        planner_model: str = "local-model",
        agent_model: str = "local-model",
        api_key: str = "",
    ) -> SimpleNamespace:
        return SimpleNamespace(
            api_key=api_key,
            api_base_url=api_base_url,
            model_name="local-model",
            planner_model=planner_model,
            agent_model=agent_model,
            request_timeout=5,
            max_retries=0,
            json_mode=True,
            temperature=None,
        )

    def openai_client(self, mock_openai: Mock, model_ids: tuple[str, ...]) -> Mock:
        client = mock_openai.return_value
        client.models.list.return_value = SimpleNamespace(
            data=[SimpleNamespace(id=model_id) for model_id in model_ids]
        )
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(
                content='{"phil_web_compatibility": true}'
            ))],
            usage=None,
        )
        return client

    def test_openai_sdk_connects_to_local_compatible_http_server_without_user_key(self) -> None:
        requests: list[tuple[str, dict | None]] = []

        class Handler(BaseHTTPRequestHandler):
            def _respond(self, payload: dict) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                requests.append((self.path, None))
                self._respond({
                    "object": "list",
                    "data": [{
                        "id": "local-model",
                        "object": "model",
                        "created": 0,
                        "owned_by": "local",
                    }],
                })

            def do_POST(self) -> None:
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, payload))
                self._respond({
                    "id": "chatcmpl-test",
                    "object": "chat.completion",
                    "created": 0,
                    "model": payload["model"],
                    "choices": [{
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '{"phil_web_compatibility": true}',
                        },
                        "finish_reason": "stop",
                    }],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                })

            def log_message(self, format: str, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            settings = self.settings(
                api_base_url=f"http://127.0.0.1:{server.server_port}/v1"
            )
            checked = ModelClient(settings).check_connection()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        self.assertEqual(checked, ("local-model",))
        self.assertEqual(
            [path for path, _ in requests],
            ["/v1/models", "/v1/chat/completions"],
        )
        self.assertEqual(requests[1][1]["response_format"], {"type": "json_object"})

    @patch("phil_web.model.OpenAI")
    def test_connection_checks_model_listing_and_structured_inference_for_each_role(
        self, mock_openai: Mock
    ) -> None:
        client = self.openai_client(mock_openai, ("planner-local", "agent-local"))
        settings = self.settings(planner_model="planner-local", agent_model="agent-local")

        model_client = ModelClient(settings)
        checked = model_client.check_connection()

        self.assertEqual(checked, ("planner-local", "agent-local"))
        mock_openai.assert_called_once_with(
            api_key="local",
            base_url=settings.api_base_url,
            timeout=5,
            max_retries=0,
        )
        self.assertEqual(client.chat.completions.create.call_count, 2)
        for call in client.chat.completions.create.call_args_list:
            self.assertEqual(call.kwargs["response_format"], {"type": "json_object"})

    @patch("phil_web.model.OpenAI")
    def test_configured_model_must_be_reported_by_server(self, mock_openai: Mock) -> None:
        client = self.openai_client(mock_openai, ("other-model",))

        with self.assertRaisesRegex(ModelError, "not reported by the server"):
            ModelClient(self.settings()).check_connection()

        client.chat.completions.create.assert_not_called()

    @patch("phil_web.model.OpenAI")
    def test_connection_refusal_has_actionable_error(self, mock_openai: Mock) -> None:
        client = mock_openai.return_value
        original_error = ConnectionError("Connection refused")
        client.models.list.side_effect = original_error

        with self.assertRaisesRegex(ModelError, "Ensure it is running") as raised:
            ModelClient(self.settings()).check_connection()

        self.assertIs(raised.exception.__cause__, original_error)

    @patch("phil_web.model.OpenAI")
    def test_invalid_json_inference_fails_compatibility_check(self, mock_openai: Mock) -> None:
        client = self.openai_client(mock_openai, ("local-model",))
        client.chat.completions.create.return_value.choices[0].message.content = "not json"

        with self.assertRaisesRegex(ModelError, "structured JSON inference check"):
            ModelClient(self.settings()).check_connection()


class ModelCheckCommandTests(unittest.TestCase):
    def test_check_model_reports_success_without_starting_browser(self) -> None:
        output = StringIO()
        settings = object()
        with (
            patch.object(sys, "argv", ["phil-web", "--check-model"]),
            patch.object(main, "load_settings", return_value=settings),
            patch.object(main, "apply_overrides", return_value=settings),
            patch.object(main, "ModelClient") as model_client,
            patch.object(main, "Browser") as browser,
            redirect_stdout(output),
        ):
            model_client.return_value.check_connection.return_value = ("local-model",)
            code = main.main()

        self.assertEqual(code, 0)
        self.assertIn("Model connection and JSON inference verified: local-model", output.getvalue())
        browser.assert_not_called()

    def test_check_model_reports_failed_inference_with_nonzero_exit(self) -> None:
        output = StringIO()
        with (
            patch.object(sys, "argv", ["phil-web", "--check-model"]),
            patch.object(main, "load_settings", return_value=object()),
            patch.object(main, "apply_overrides", side_effect=lambda settings, args: settings),
            patch.object(main, "ModelClient") as model_client,
            redirect_stderr(output),
        ):
            model_client.return_value.check_connection.side_effect = ModelError("connection failed")
            code = main.main()

        self.assertEqual(code, 4)
        self.assertIn("Model check failed: connection failed", output.getvalue())


if __name__ == "__main__":
    unittest.main()
