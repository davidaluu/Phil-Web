# Phil Web

**An AI agent that uses a real browser to get things done.**

Phil Web turns natural-language instructions into browser actions. Give it a goal, and it navigates websites, interacts with page elements, and works through multi-step tasks in Chromium.

[![Version](https://img.shields.io/badge/version-0.1.0-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Looking for the Android version? See [Phil](https://github.com/davidaluu/Phil).

## Why Phil Web?

- **Text-first:** the model sees readable page elements, not screenshots.
- **Efficient:** after the first page view, it can send only the changes.
- **One action at a time:** each model action is validated and executed before the next decision.
- **Safety-aware:** risky actions can require confirmation, and login or verification challenges can be handed back to you.
- **Reusable:** completed interactions can be saved as shortcuts and replayed with page checks.

The loop is:

```text
plan -> look -> decide -> act -> wait for the page to settle
  ^                                                |
  +---------------------- repeat ------------------+
```

## Installation from GitHub

Official repository: [https://github.com/davidaluu/Phil-Web](https://github.com/davidaluu/Phil-Web)

Prerequisites: Git, Python 3.10 or newer, [uv](https://docs.astral.sh/uv/getting-started/installation/), and either an API key for an authenticated provider or a running local model server. Chromium is installed in the setup below.

```bash
git clone https://github.com/davidaluu/Phil-Web.git
cd Phil-Web
uv sync
uv run playwright install chromium
cp .env.example .env
```

On Windows, use `Copy-Item .env.example .env` in PowerShell or `copy .env.example .env` in Command Prompt instead of the `cp` command. Open the new `.env` file and configure `API_KEY` for an authenticated provider; it can be blank for a local server that does not require authentication. For a different provider or model, set `API_BASE_URL` and `MODEL_NAME`; available settings and defaults are listed in [.env.example](.env.example).

## First run

Start the interactive prompt:

```bash
uv run python main.py
```

Enter a goal when prompted, for example:

```text
Search Wikipedia for the Eiffel Tower and tell me how tall it is
```

Or run a single task directly:

```bash
uv run python main.py "Search for something on the web"
```

By default, Phil Web opens a visible Chromium window. Use `--headless` to run without one. To install development tools, run `uv sync --group dev`; after changing dependencies, run `uv lock` and check it with `uv lock --check`.

## Local AI Model Support

Phil Web can connect to Ollama, LM Studio, and other servers that provide an OpenAI-compatible chat completions API. The server must be running and the selected model must be installed or loaded before you start a task.

### Ollama

Install Ollama, download a model, and check its exact name with `ollama list`:

```bash
ollama pull qwen2.5:7b
ollama list
```

In `.env`, use the model identifier shown by `ollama list`:

```dotenv
API_KEY=
API_BASE_URL=http://localhost:11434/v1
MODEL_NAME=qwen2.5:7b
PLANNER_MODEL_NAME=
AGENT_MODEL_NAME=
```

### LM Studio

Download a model in LM Studio, load it, and start its local server from the **Local Server** tab. LM Studio commonly serves its OpenAI-compatible API at port `1234`:

```dotenv
API_KEY=
API_BASE_URL=http://localhost:1234/v1
MODEL_NAME=your-loaded-model-name
PLANNER_MODEL_NAME=
AGENT_MODEL_NAME=
```

Use the model identifier displayed by LM Studio. If `PLANNER_MODEL_NAME` or `AGENT_MODEL_NAME` is set, that model must also be available from the same server; otherwise leave both blank to use `MODEL_NAME` for both roles.

For another local server, set `API_BASE_URL` to its OpenAI-compatible API root and `MODEL_NAME` to the exact model ID it reports. Local endpoints that do not require authentication can use an empty `API_KEY`; if your server requires authentication, put its key in `API_KEY`. Keep credentials out of task prompts and logs.

### Verify the connection

With the server running and model installed or loaded, run:

```bash
uv run python main.py --check-model
```

For a global CLI installation, use `phil-web --check-model`. Phil Web checks the server's model list and sends a small inference request for each configured planner and agent model. A successful HTTP connection alone is not considered a pass.

Phil Web is text-first: it expects a model that follows instructions and returns valid JSON action responses. It does not currently use API tool/function calling or screenshot-based vision, so those capabilities are not required. If the server rejects JSON response mode, set `JSON_MODE=false` in `.env` and rerun the check. If a model is missing from the server list, confirm its exact identifier and load or install it first. A connection-refused error means the server is stopped or `API_BASE_URL` is incorrect. Passing the check validates connectivity and structured JSON inference, but a short read-only browser task is still the best way to assess how well a model handles multi-step instructions.

## Use Phil Web through an AI coding agent

Install the standalone CLI and its Chromium browser:

```bash
uv tool install --upgrade --from git+https://github.com/davidaluu/Phil-Web.git phil-web
uv tool run --from git+https://github.com/davidaluu/Phil-Web.git playwright install chromium
```

`phil-web skill` prints the bundled Agent Skill. Register it by redirecting that output into the skill directory supported by your coding agent. For example, for Codex:

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills/phil-web"
phil-web skill > "${CODEX_HOME:-$HOME/.codex}/skills/phil-web/SKILL.md"
```

Other agents use different locations; see the registration instructions in [install.md](install.md).

Copy this prompt into your coding agent:

> Install or upgrade Phil Web from `https://github.com/davidaluu/Phil-Web` using uv. Register its skill by running `phil-web skill` and saving the output as `SKILL.md` in the skill directory supported by this agent. Read the Phil Web [onboarding guide](onboarding.md) and follow it to help me configure and verify the CLI. Never ask me to paste an API key or credential into chat; show me how to enter it in the local configuration file. If installation, setup, or the test task fails, consult the [installation and troubleshooting guide](install.md). Ask before any consequential browser action.

The onboarding and installation guides are also available from the [GitHub repository](https://github.com/davidaluu/Phil-Web). A global install reads the per-user configuration file described in [install.md](install.md), so cloning the repository is not required for ongoing use.

## Using the application

Useful command-line options:

| Command | Purpose |
|---|---|
| `phil-web "your goal"` | Run a task with the installed CLI |
| `uv run python main.py` | Start interactive mode |
| `uv run python main.py "your goal"` | Run one task |
| `uv run python main.py --headless "your goal"` | Run without a visible window |
| `uv run python main.py --run NAME` | Replay a saved shortcut |
| `uv run python main.py --list-shortcuts` | List shortcuts |

Interactive commands include `save <name>`, `list`, `run <number or name>`, `delete <number or name>`, `help`, and `exit`. A task duration is printed after every task, including failures.

### Understanding token usage in logs

Each model-call log and the final run summary report provider-reported prompt, completion, and total tokens separately from an **estimated input breakdown**:

- **Full UI trees** and **UI diffs** show the estimated input tokens for the current browser observation.
- **Conversation history** includes the goal, plan, and recent actions and results.
- **Agent overhead** includes system instructions and the action schema sent with the request.

The breakdown uses `tiktoken`'s model-specific encoding when available. For unrecognized model names it falls back to `cl100k_base`; if tokenization is unavailable, it uses a UTF-8-bytes estimate. These category counts are estimates, not provider usage: model-specific chat framing and tokenizer differences mean they may not add up to the provider-reported prompt total.

Shortcuts store actions and ordinary typed text in plain text. They cannot be saved if the run typed into a secret field or used `read_text`. See the [shortcut guide](examples/shortcuts/README.md).

## Safety and privacy

Page text and element descriptions are sent to the configured model provider. A persistent browser profile can store cookies and login state; set `BROWSER_PROFILE_DIR` in `.env` if you want to reuse one, and protect that directory.

Risky controls may prompt for confirmation. Phil Web can pause for you to handle login or verification challenges in the visible browser. It does not solve CAPTCHAs or bypass bot protections. Downloads are blocked by default. Domain allow/block rules apply to page navigation, not subresources such as images or scripts.

Use the tool responsibly: respect each site's terms of service and robots rules. You are responsible for actions it takes on your accounts.

## Help

- Check [.env.example](.env.example) for settings and their defaults.
- See the [shortcut guide](examples/shortcuts/README.md) for shortcut file details.
- For bugs or questions, use the issue tracker provided by the repository host. Include your operating system, Python and uv versions, the command you ran, and relevant sanitized output. Do not post API keys, cookies, or personal data.

## Maintainers and contributions

Phil Web is maintained by **David Aluu**.

Contributions are welcome. Please keep changes focused, preserve the text-first and safety behavior, and run the relevant checks before submitting a change. See [CONTRIBUTING.md](CONTRIBUTING.md) for the contribution workflow.

## Project layout

```text
main.py                 Terminal entry point
phil_web/               Browser agent, model, safety, and page pipeline
examples/shortcuts/     Shortcut format and example
tests/                  Focused automated tests
pyproject.toml          Project and dependency declarations
uv.lock                 Reproducible dependency lock
```

## License

MIT licensed; see [LICENSE](LICENSE).
