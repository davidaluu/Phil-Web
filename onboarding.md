# Phil Web onboarding for AI coding agents

Use this guide to set up Phil Web for the user without exposing secrets. Inspect the machine first and ask only when the user must provide a private API key or complete an interactive browser step.

## 1. Inspect the environment

Identify the operating system, current shell, whether the session has a visible desktop, and available executables. Check:

```sh
uv --version
python --version
phil-web --version
```

On Windows, use `py --version` if `python` is not on `PATH`, and `Get-Command uv, phil-web` in PowerShell to check command availability. The project supports Python 3.10 and newer; Python 3.12 is the recommended tool runtime. `uv tool install --python 3.12` can provision that interpreter through uv if needed.

Do not print environment variables that may contain credentials. Never ask the user to send an API key in chat.

## 2. Install or update Phil Web

If `phil-web --version` fails, or the user wants the latest GitHub version, install it with:

```sh
uv tool install --python 3.12 --upgrade --from git+https://github.com/davidaluu/Phil-Web.git phil-web
```

If `uv` is missing, use the official installation instructions at https://docs.astral.sh/uv/getting-started/installation/. If Python 3.12 or the package build fails, follow [install.md](install.md).

## 3. Install Chromium

Check whether Chromium is already installed for the Playwright version used by Phil Web:

```sh
uv tool run --from git+https://github.com/davidaluu/Phil-Web.git playwright install --list
```

If Chromium is not listed, install the browser binary:

```sh
uv tool run --from git+https://github.com/davidaluu/Phil-Web.git playwright install chromium
```

On Linux, if Playwright reports missing system libraries, use `uv tool run --from git+https://github.com/davidaluu/Phil-Web.git playwright install --with-deps chromium` where system package installation is permitted; otherwise explain the missing operating-system packages to the user.

## 4. Configure the model provider securely

Phil Web accepts an OpenAI-compatible provider. Its per-user `.env` file is:

- macOS: `~/Library/Application Support/phil-web/.env`
- Linux: `${XDG_CONFIG_HOME:-~/.config}/phil-web/.env`
- Windows: `%APPDATA%\phil-web\.env`

Set `PHIL_WEB_CONFIG_DIR` to use a different configuration directory. The file contains ordinary `KEY=value` settings, including `API_KEY`, `API_BASE_URL`, and `MODEL_NAME`. Environment variables override the user file. A project or current-directory `.env` can still be used for development. For a local Ollama, LM Studio, or compatible server, set its API URL and the exact installed/loaded model name; `API_KEY` can be empty if the server does not require authentication. Ensure the local server is running and the model is available.

If the file is absent, create the directory and an empty `.env`. On macOS/Linux, restrict it to the user (`chmod 600 <path-to-.env>`). On Windows, keep it under the user's `%APPDATA%` directory and retain the normal private user-account permissions. For authenticated providers, ask the user to open that local file and enter the API key directly. Do not collect, echo, log, or place the key in command arguments or chat.

Use the provider's documented base URL and model identifier. If the provider does not support JSON object mode, set `JSON_MODE=false`. Do not guess or silently alter the user's model settings.

## 5. Register the skill

Check which skill directory the user's coding agent supports. Use the instructions in [install.md](install.md) for Codex, Claude Code, Cursor, and compatible Agent Skills clients. The skill is generated from the installed CLI:

```sh
phil-web skill
```

Redirect this output into the chosen directory's `phil-web/SKILL.md`. Do not hand-copy or edit a second version of the skill.

## 6. Verify setup with a read-only task

First confirm `phil-web --version` works and validate model connectivity and JSON inference:

```sh
phil-web --check-model
```

Then run a simple public-page read:

```sh
phil-web "Open https://example.com and tell me the page title"
```

Keep the process in the foreground. Confirm that Chromium opens, the task reaches `[completed]`, and the final result includes the page title. This checks CLI startup, Chromium launch, network access, and the configured model together. Do not use a task that submits a form or changes an account as a setup test.

If the CLI reports a missing key, browser launch error, timeout, or model connection failure, stop and follow [install.md](install.md). Do not report the setup as ready until the read-only task has completed.

## 7. Finish

Tell the user Phil Web is ready, show the normal invocation form (`phil-web "your browser task"`), and remind them that risky actions require confirmation and that login/verification prompts must be completed by them in the visible browser.
