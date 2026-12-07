# Install and troubleshoot Phil Web

Phil Web is a Python CLI installed as a uv tool. It supports Python 3.10 and newer; Python 3.12 is recommended for the global installation.

## Install or upgrade from GitHub

Install uv first using its [official installation guide](https://docs.astral.sh/uv/getting-started/installation/). Then run:

```sh
uv tool install --python 3.12 --upgrade --from git+https://github.com/davidaluu/Phil-Web.git phil-web
```

This installs or upgrades the `phil-web` command in uv's tool environment. If you have not installed Python 3.12, uv can download it for the tool. Confirm the command is on `PATH`:

```sh
phil-web --version
```

The project remains usable from a clone for development:

```sh
uv sync --group dev
uv run playwright install chromium
uv run python main.py
```

## Install Chromium

The CLI uses Playwright's Chromium. Install its browser binary after installing the CLI:

```sh
uv tool run --from git+https://github.com/davidaluu/Phil-Web.git playwright install chromium
```

On Linux, Playwright may report missing system libraries. If you have permission to install them:

```sh
uv tool run --from git+https://github.com/davidaluu/Phil-Web.git playwright install --with-deps chromium
```

Otherwise, install the packages named in Playwright's error using your Linux distribution's package manager, then retry the Chromium installation.

## Configure API credentials

Phil Web uses an OpenAI-compatible chat completions API. Configure `API_KEY`, `API_BASE_URL`, and `MODEL_NAME` in a local `.env` file. For Ollama, LM Studio, or another local server, use its API URL and the exact installed/loaded model ID; `API_KEY` may be empty when authentication is disabled. See the [Local AI Model Support](README.md#local-ai-model-support) section for setup examples. For a global installation, the default per-user file is:

| Operating system | Configuration file |
|---|---|
| macOS | `~/Library/Application Support/phil-web/.env` |
| Linux | `${XDG_CONFIG_HOME:-~/.config}/phil-web/.env` |
| Windows | `%APPDATA%\phil-web\.env` |

Set `PHIL_WEB_CONFIG_DIR` to override the directory; Phil Web reads `.env` inside it. Environment variables take precedence over this file. For local development, a project-root or current-directory `.env` is still supported and takes precedence over the global file.

Enter secrets directly into the local file. Do not put keys in command arguments, screenshots, issue reports, or chat messages. On macOS/Linux, restrict permissions with `chmod 600 <path-to-.env>`. Never share the configuration file or browser profile. Logs redact the configured API key.

For another provider, use its OpenAI-compatible base URL and model name. If the provider rejects JSON response mode, set `JSON_MODE=false`. Authentication errors require checking the key and provider URL; do not print the key as part of diagnosis. Run `phil-web --check-model` to verify reachability, model availability, and a real JSON inference before starting a browser task.

## Register the Agent Skill

The skill is packaged with Phil Web. `phil-web skill` prints the complete canonical `SKILL.md` without launching the browser or requiring API configuration. Redirect its output into the target agent's skill directory.

### Codex

Recent Codex versions document `$HOME/.agents/skills` as the user-level skill directory:

```sh
mkdir -p "$HOME/.agents/skills/phil-web"
phil-web skill > "$HOME/.agents/skills/phil-web/SKILL.md"
```

If your Codex installation uses `CODEX_HOME` for skills, use its configured directory instead:

```sh
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills/phil-web"
phil-web skill > "${CODEX_HOME:-$HOME/.codex}/skills/phil-web/SKILL.md"
```

### Claude Code

Install it as a user-level skill:

```sh
mkdir -p "$HOME/.claude/skills/phil-web"
phil-web skill > "$HOME/.claude/skills/phil-web/SKILL.md"
```

### Cursor and compatible Agent Skills clients

For Cursor user-level skills, use:

```sh
mkdir -p "$HOME/.cursor/skills/phil-web"
phil-web skill > "$HOME/.cursor/skills/phil-web/SKILL.md"
```

Some clients use the shared Agent Skills location `~/.agents/skills/`; others use project-local directories such as `.agents/skills/` or `.cursor/skills/`. Check the current documentation for the specific client and choose its supported user- or project-level location. Restart or reload the client if it does not discover the new skill.

## Common issues

| Symptom | Action |
|---|---|
| `uv` is not recognized | Install uv from its official guide, then open a new terminal. |
| `phil-web` is not recognized after install | Ensure uv's tool executable directory is on `PATH`; run `uv tool update-shell`, then restart the terminal. |
| Python version is unsupported or unavailable | Use `uv tool install --python 3.12 ...`; run `uv python install 3.12` if needed. |
| Build fails during GitHub installation | Check network access to GitHub and PyPI, then retry the install command. |
| `phil-web skill` cannot find its file | Upgrade/reinstall Phil Web; the skill is bundled in the installed distribution. |
| Chromium executable is missing | Run the Playwright Chromium installation command above. |
| Browser has no display | Run with `--headless`, or use a graphical desktop session. |
| Browser profile is already in use | Close the other process using that profile, or configure a different `BROWSER_PROFILE_DIR`. |
| API key is missing | Add `API_KEY` to the per-user `.env`, or set it in the process environment. For an unauthenticated local server, leave it empty and set a local `API_BASE_URL`. Never paste a key into chat. |
| Authentication or permission error | Verify the provider, base URL, and locally configured key without printing the key. |
| Model not found or request rejected | Check `MODEL_NAME` and `API_BASE_URL`; set `JSON_MODE=false` if the provider lacks JSON mode. |
| API timeout or connection error | Verify internet access and provider availability; increase `REQUEST_TIMEOUT` for slow providers. |
| `uv sync` reports lockfile drift in a clone | Run `uv lock`, review the dependency change, and commit the updated `uv.lock`. |

## Verify the installation

Run a read-only task in the foreground:

```sh
phil-web "Open https://example.com and tell me the page title"
```

Confirm Chromium opens and the final status is `[completed]` with the title in the result. A failed, stuck, aborted, or max-steps status is not a successful verification.
