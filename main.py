# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import argparse
import os
import platform
import sys
import time
import traceback
from importlib.resources import files

from phil_web import __version__
from phil_web.agent import Agent
from phil_web.browser import Browser, BrowserError
from phil_web.config import ConfigError, load_settings
from phil_web.log import setup_logging
from phil_web.model import ModelClient, ModelError
from phil_web.shortcuts import ShortcutError, ShortcutStore
from phil_web.timing import run_timed


def confirmation(message: str) -> bool:
    print(f"! {message}")
    print("  Allow this? [y/N] ", end="", flush=True)
    try:
        answer = input().strip().lower()
        return answer in {"y", "yes"}
    except (KeyboardInterrupt, EOFError):
        print()
        return False


def handoff(message: str) -> bool:
    print(message)
    try:
        answer = input().strip()
        return answer.lower() != "stop"
    except (KeyboardInterrupt, EOFError):
        print()
        return False


def should_animate() -> bool:
    if not sys.stdout.isatty():
        return False
    if os.getenv("TERM") == "dumb":
        return False
    if platform.system() == "Windows" and not (os.getenv("WT_SESSION") or os.getenv("TERM_PROGRAM")):
        return False
    return True


def banner(no_banner: bool = False) -> None:
    if no_banner:
        sys.stdout.write(f"Phil Web - the browser edition of Phil  v{__version__}\n")
        sys.stdout.write("Copyright (c) 2026 David Aluu  |  MIT License\n")
        return
    if not should_animate():
        sys.stdout.write(f"Phil Web - the browser edition of Phil  v{__version__}\n")
        sys.stdout.write("Copyright (c) 2026 David Aluu  |  MIT License\n")
        return
    try:
        sys.stdout.write("\n")
        sys.stdout.write("\033[?25l")
        tagline = "Phone Human Interaction Layer — Web edition"
        for char in tagline:
            sys.stdout.write(char)
            sys.stdout.flush()
            time.sleep(0.02)
        time.sleep(0.25)
        for _ in tagline:
            sys.stdout.write("\b \b")
            sys.stdout.flush()
            time.sleep(0.01)
        sys.stdout.write("\r\033[2K")
        sys.stdout.write(f"\033[1;94mPhil Web\033[0m  v{__version__}\n")
        sys.stdout.flush()
    finally:
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()
    sys.stdout.write("Copyright (c) 2026 David Aluu  |  MIT License\n")


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description="Phil Web browser agent")
    value.add_argument("task", nargs="*", help="Goal to accomplish")
    value.add_argument("--headless", action="store_true")
    value.add_argument("--start-url")
    value.add_argument("--max-steps", type=int)
    value.add_argument("-y", "--yes", action="store_true")
    value.add_argument("--log-level")
    value.add_argument("--run", metavar="NAME")
    value.add_argument("--list-shortcuts", action="store_true")
    value.add_argument("--delete", metavar="NAME")
    value.add_argument("--no-banner", action="store_true")
    value.add_argument("--version", action="store_true")
    value.add_argument("--check-model", action="store_true",
                       help="Check model-server connectivity, model availability, and JSON inference")
    return value


def print_skill() -> None:
    content = files("phil_web").joinpath("skills/phil-web/SKILL.md").read_text(encoding="utf-8")
    sys.stdout.write(content)


def apply_overrides(settings, args):
    from dataclasses import replace
    changes = {}
    if args.headless:
        changes["headless"] = True
    if args.start_url:
        changes["start_url"] = args.start_url
    if args.max_steps is not None:
        if not 1 <= args.max_steps <= 1000:
            raise ConfigError("MAX_STEPS must be between 1 and 1000.")
        changes["max_steps"] = args.max_steps
    if args.yes:
        changes["confirm_risky"] = False
        changes["confirm_new_domain"] = False
    if args.log_level:
        level = args.log_level.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ConfigError("LOG_LEVEL must be one of DEBUG, INFO, WARNING, or ERROR.")
        changes["log_level"] = level
    return replace(settings, **changes)


def print_result(result) -> None:
    print(f"[{result.status}] {result.message}  ({result.steps} steps)")


def exit_code(result) -> int:
    if result.status == "completed":
        return 0
    if result.status == "aborted":
        return 130
    return 1


def main() -> int:
    args = parser().parse_args()
    if args.version:
        print(__version__)
        return 0
    if args.task == ["skill"]:
        print_skill()
        return 0
    needs_api = args.check_model or not (args.list_shortcuts or args.delete)
    try:
        settings = load_settings(require_api_key=needs_api)
        settings = apply_overrides(settings, args)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.check_model:
        try:
            models = ModelClient(settings).check_connection()
        except ModelError as exc:
            print(f"Model check failed: {exc}", file=sys.stderr)
            return 4
        print(f"Model connection and JSON inference verified: {', '.join(models)}")
        return 0

    store = ShortcutStore(settings.shortcuts_dir)
    if args.list_shortcuts:
        items = store.list()
        if not items:
            print("No saved shortcuts.")
        else:
            for index, item in enumerate(items, 1):
                print(f"{index}. {item['name']}  ({len(item['steps'])} steps)  {item['goal']}")
        return 0
    if args.delete:
        try:
            item = store.resolve(args.delete)
        except ShortcutError as exc:
            print(str(exc))
            return 1
        allowed = args.yes
        if not allowed:
            print("Delete this shortcut? [y/N] ", end="", flush=True)
            try:
                allowed = input().strip().lower() in {"y", "yes"}
            except (KeyboardInterrupt, EOFError):
                allowed = False
        if allowed:
            store.delete(item["name"])
            name = item["name"]
            print(f"Deleted shortcut '{name}'.")
            return 0
        print("Delete cancelled.")
        return 1

    banner(args.no_banner)
    logger = setup_logging(settings.log_level, settings.log_file, settings.api_key)

    try:
        browser = Browser(settings, logger)
        model = ModelClient(settings)
        browser.start()
    except BrowserError as exc:
        print(f"Browser error: {exc}", file=sys.stderr)
        logger.error("%s", exc)
        return 3
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        logger.error("Startup failed: %s", exc)
        print(f"Failed: {exc}", file=sys.stderr)
        return 3

    confirm_callback = confirmation if (settings.confirm_risky or settings.confirm_new_domain) else None
    agent = Agent(browser, model, settings, confirm=confirm_callback,
                  handoff=handoff, sleep=time.sleep, clock=time.monotonic)

    def run_goal(goal: str, shortcut=None):
        try:
            task_shortcut = shortcut
            if task_shortcut is None and args.run:
                task_shortcut = store.resolve(args.run)

            def execute_task():
                if task_shortcut is not None:
                    return agent.replay(task_shortcut)
                return agent.run(goal)

            browser.start()
            agent.reset_wait_timer()
            result = run_timed(
                execute_task,
                waiting_seconds=lambda: agent.waiting_for_user_seconds,
            )
            print_result(result)
            return exit_code(result)
        except KeyboardInterrupt:
            print("[aborted] Interrupted by user.")
            return 130
        except BrowserError as exc:
            if exc.fatal:
                logger.error("Browser error: %s", exc)
            else:
                logger.warning("Browser error: %s", exc)
            print(f"[failed] {exc}")
            return 3
        except Exception as exc:
            logger.error("Task crashed: %s", exc)
            logger.debug("Traceback:\n%s", traceback.format_exc())
            print(f"[failed] {exc}")
            return 1

    code = 0
    try:
        task_words = " ".join(args.task).strip()
        if task_words or args.run:
            code = run_goal(task_words or "")
        else:
            while True:
                try:
                    line = input("Task> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if not line:
                    continue
                if line.lower() in {"exit", "quit", "q"}:
                    break
                if line.lower() == "help":
                    print("Commands: save <name>, list, run <number|name>, delete <number|name>, help, exit")
                    continue
                if line.lower() == "list":
                    items = store.list()
                    if not items:
                        print("No saved shortcuts.")
                    else:
                        for index, item in enumerate(items, 1):
                            print(f"{index}. {item['name']}  ({len(item['steps'])} steps)  {item['goal']}")
                    continue
                if line.startswith("run "):
                    ref = line[4:].strip()
                    try:
                        shortcut = store.resolve(ref)
                    except ShortcutError as exc:
                        print(str(exc))
                        continue
                    try:
                        run_goal("", shortcut)
                    except Exception:
                        pass
                    continue
                if line.startswith("delete "):
                    ref = line[7:].strip()
                    try:
                        item = store.resolve(ref)
                        if confirmation(f"Delete this shortcut '{item['name']}'?"):
                            store.delete(item["name"])
                            deleted_name = item["name"]
                            print(f"Deleted shortcut '{deleted_name}'.")
                    except ShortcutError as exc:
                        print(str(exc))
                    continue
                if line.startswith("save "):
                    name = line[5:].strip()
                    try:
                        if not agent.last_run:
                            raise ShortcutError("There is no run to save.")
                        if store.exists(name):
                            if not confirmation(f"Overwrite the existing shortcut '{name}'?"):
                                print("Save cancelled.")
                                continue
                        data = store.save(name, agent.last_run)
                        print(f"Saved shortcut '{data['name']}' ({len(data['steps'])} steps). "
                              "Typed text is stored in plain text in this shortcut file.")
                    except ShortcutError as exc:
                        print(str(exc))
                    continue
                run_goal(line)
    finally:
        browser.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
