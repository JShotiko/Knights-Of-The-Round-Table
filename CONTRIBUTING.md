# Contributing

Thanks for your interest in Knights of the Round Table! This is primarily a personal
project, but issues, ideas, and pull requests are welcome.

## Development setup

```bash
# Backend
python3 -m venv .venv   # Python 3.12+
.venv/bin/pip install -e ".[dev]"

# Frontend
cd frontend && npm install && cd ..
```

Full run instructions (including the Vite hot-reload dev workflow) are in
[`docs/RUNNING.md`](docs/RUNNING.md).

## Running the tests

```bash
# Backend — fully offline, all provider calls mocked
.venv/bin/python -m pytest

# Frontend
cd frontend && npm test
```

Please keep the suite green and add tests for new behavior. Backend tests must stay
deterministic and offline — never call a real LLM API from a unit test.

## Adding a new LLM provider

Providers are intentionally pluggable. To add one:

1. Create `knights/providers/<name>.py` implementing the `Provider` protocol
   from `knights/providers/base.py` (streaming completion + token/cost reporting).
2. Register a factory in `knights/providers/__init__.py` (follow the existing
   `_register_*` functions — most OpenAI-compatible APIs just set a `base_url`).
3. Add the model(s) to `data/settings.toml` and pricing to `data/pricing.toml`.
4. Add tests under `tests/` mirroring an existing provider's test file.

No other layer needs to change — the orchestrator, anonymizer, and UI are
provider-agnostic.

## Commit style

This repo uses [Conventional Commits](https://www.conventionalcommits.org/):
`feat:`, `fix:`, `refactor:`, `chore:`, `docs:`, `test:`. Keep commits small,
scoped, and in the imperative mood.

## Code standards

- **Python:** full type hints; Pydantic v2 at I/O boundaries; no bare `except`;
  structured logging (never log secrets or PII).
- **Frontend:** TypeScript, Vue 3 `<script setup>`, Pinia for shared state.
- Keep diffs focused — avoid drive-by refactors of unrelated code.

## Security

Never commit `data/secrets.env`, real API keys, the SQLite database, or uploads.
The `.gitignore` is configured to keep these out — please double-check `git status`
before committing.
