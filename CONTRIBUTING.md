# Contributing

Thanks for your interest in Phil Web. Keep pull requests focused and explain the user-visible behavior they change.

## Before submitting

1. Install the project and development tools with `uv sync --group dev`.
2. Run the focused tests with `uv run python -m unittest discover -s tests`.
3. If dependencies changed, refresh and verify `uv.lock` with `uv lock` and `uv lock --check`.
4. Do not include API keys, cookies, browser profiles, or other personal data in changes or reports.

Please preserve the text-first browser interaction model, safety confirmations, and human handoff behavior.
