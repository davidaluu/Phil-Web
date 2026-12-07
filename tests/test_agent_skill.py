# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import os
import subprocess
import sys
import tempfile
import unittest
from importlib.metadata import distribution
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch

from phil_web import config


class AgentSkillTests(unittest.TestCase):
    def test_installed_distribution_exposes_skill_and_console_command(self) -> None:
        installed = distribution("phil-web")

        self.assertTrue(
            files("phil_web").joinpath("skills/phil-web/SKILL.md").is_file()
        )
        self.assertIn(
            ("phil-web", "main:main"),
            {(entry.name, entry.value) for entry in installed.entry_points
             if entry.group == "console_scripts"},
        )

    def test_skill_command_redirects_canonical_content_without_startup_output(self) -> None:
        script_directory = Path(sys.executable).parent
        cli_name = "phil-web.exe" if os.name == "nt" else "phil-web"
        cli = script_directory / cli_name
        self.assertTrue(cli.is_file(), f"Expected installed CLI at {cli}")
        expected = files("phil_web").joinpath("skills/phil-web/SKILL.md").read_text(
            encoding="utf-8"
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            skill_directory = root / "agent" / "skills" / "phil-web"
            skill_directory.mkdir(parents=True)
            environment = os.environ.copy()
            environment.pop("API_KEY", None)
            environment["PHIL_WEB_CONFIG_DIR"] = str(root / "empty-config")

            completed = subprocess.run(
                [str(cli), "skill"],
                cwd=root,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(completed.stderr, "")
            self.assertEqual(completed.stdout, expected)
            target = skill_directory / "SKILL.md"
            target.write_text(completed.stdout, encoding="utf-8")
            self.assertEqual(target.read_text(encoding="utf-8"), expected)


class UserConfigurationTests(unittest.TestCase):
    def test_user_configuration_loads_outside_checkout_and_environment_overrides_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            installed_package = root / "installed" / "phil_web"
            installed_package.mkdir(parents=True)
            working_directory = root / "working"
            working_directory.mkdir()
            config_directory = root / "user-config"
            config_directory.mkdir()
            (config_directory / ".env").write_text(
                "API_KEY=user-config-secret\n"
                "API_BASE_URL=https://model.example/v1\n"
                "MODEL_NAME=user-model\n",
                encoding="utf-8",
            )

            original_directory = Path.cwd()
            try:
                os.chdir(working_directory)
                environment = {"PHIL_WEB_CONFIG_DIR": str(config_directory)}
                with patch.dict(os.environ, environment, clear=True), patch.object(
                    config, "__file__", str(installed_package / "config.py")
                ):
                    settings = config.load_settings()
                    self.assertEqual(settings.api_key, "user-config-secret")
                    self.assertEqual(settings.api_base_url, "https://model.example/v1")
                    self.assertEqual(settings.model_name, "user-model")

                    with patch.dict(os.environ, {
                        "API_KEY": "environment-secret",
                        "MODEL_NAME": "environment-model",
                    }):
                        overridden = config.load_settings()

                self.assertEqual(overridden.api_key, "environment-secret")
                self.assertEqual(overridden.model_name, "environment-model")
                self.assertEqual(overridden.api_base_url, "https://model.example/v1")
            finally:
                os.chdir(original_directory)


if __name__ == "__main__":
    unittest.main()
