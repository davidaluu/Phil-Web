# Phil Web

[![Version](https://img.shields.io/badge/version-0.1.0-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Phil Web is a terminal-based AI agent that operates a visible Chromium browser. It takes a goal in plain English, reads a compact text description of the page, asks an OpenAI-compatible model for one action, and repeats until the task is done or blocked.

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

## Get started

Requirements: Python 3.10+, [uv](https://docs.astral.sh/uv/getting-started/installation/), Chromium, and an API key for an OpenAI-compatible model provider.

From the project directory:

```bash
uv sync
uv run playwright install chromium
cp .env.example .env
```

On Windows, copy the template with PowerShell's `Copy-Item .env.example .env` or Command Prompt's `copy .env.example .env`. Set `API_KEY` in `.env` before running. For a different provider or model, set `API_BASE_URL` and `MODEL_NAME`; the available settings and defaults are listed in [.env.example](.env.example).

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
uv run python main.py "open example.com and tell me the page title"
```

By default, Phil Web opens a visible Chromium window. Use `--headless` to run without one. To install development tools, run `uv sync --group dev`; after changing dependencies, run `uv lock` and check it with `uv lock --check`.

## Using the application

Useful command-line options:

| Command | Purpose |
|---|---|
| `uv run python main.py` | Start interactive mode |
| `uv run python main.py "your goal"` | Run one task |
| `uv run python main.py --headless "your goal"` | Run without a visible window |
| `uv run python main.py --run NAME` | Replay a saved shortcut |
| `uv run python main.py --list-shortcuts` | List shortcuts |

Interactive commands include `save <name>`, `list`, `run <number or name>`, `delete <number or name>`, `help`, and `exit`. A task duration is printed after every task, including failures.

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
