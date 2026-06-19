# AGENTS.md

## Quick reference

```
uv sync                                          # install deps
uv run python cli.py --help                      # CLI usage
uv run python cli.py list-forms                  # available forms
uv run python cli.py submit agregar-servicio example_payload.json --euv EUV... --hecho-id 1234 --dry-run
uv run python cli.py lookup --nombre "..." --apellido-paterno "..." --apellido-materno "..."
uv run python cli.py batch-search "data/BANAVIM ENERO-FEBRERO-MARZO 2026.xlsx"
```

No test suite, linter, type checker, or CI exists. `pyproject.toml` has no `[tool.*]` sections for any of those.

Tests: `uv run python -m pytest tests/ -v`

## Environment

- Python 3.13+ required (`requires-python` in `pyproject.toml`).
- `uv` is the package manager. Use `uv run` to execute commands inside the venv.
- `playwright install chromium` may be needed after `uv sync` if browser binaries are missing.
- `USER` and `PASSWORD` env vars are mandatory for `submit` (BANAVIM login credentials). PowerShell syntax: `$env:USER="..."; $env:PASSWORD="..."`.

## Architecture

Full architecture docs live in `.github/copilot-instructions.md` — read it before making structural changes.

Key facts an agent would miss:

- **No `__init__.py` files** in `domain/` or `automation/`. Imports work via `uv run` from the project root. If you add a new package directory, you can follow the same pattern or add `__init__.py` — but be consistent.
- **Root `__init.py__`** (note: not `__init__.py`) is a stale empty file. Ignore it.
- **Entry point is `cli.py`**, not a package script. Run as `uv run python cli.py ...`.
- **Forms are registered in `config.py`** by adding a `FormDefinition` to `FORM_REGISTRY`. The form name (registry key) becomes the CLI argument. Don't branch inside `cli.py` or `runner.py` for new forms.
- **`FieldLocator.wait_for`** goes on the *dependent* field (the one that loads asynchronously), not on the trigger field.
- **URL placeholders** in `FormDefinition.url` must match the `url_params` keys passed from `cli.py` (`euv`, `hecho_id`).
- **Navigation timeout** writes `debug_navigation_timeout.html` to the repo root. This is intentional debug behavior in `automation/runner.py`.
- **`automation/searcher.py`** handles BANAVIM search (name, EUV, CURP). It reuses the login selectors from `automation/runner.py` and waits for Livewire POST responses (`/livewire/update`). `BANAVIMSearcher` class provides a persistent session for batch operations; `search_by_name()` function is for single lookups.
- **`domain/db.py`** defines the `Victim` SQLAlchemy model and `init_db()`. The `lookup` CLI command uses it to persist EUV lookups in `banavim.db`.

## Dry run vs real

- `--dry-run` / `-n`: browser opens visibly, POST is intercepted and printed, nothing reaches BANAVIM.
- Real `submit`: runs headless, prompts for confirmation via `typer.confirm`.
- `FORCE_HEADLESS=1` forces headless even in dry run.
