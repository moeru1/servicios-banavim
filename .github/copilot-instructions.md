# Copilot Instructions

## Commands

```powershell
uv sync
uv run python cli.py --help
uv run python cli.py list-forms
$env:USER="<BANAVIM_EMAIL>"; $env:PASSWORD="<BANAVIM_PASSWORD>"
uv run python cli.py submit agregar-servicio example_payload.json --euv <EUV_CODE> --hecho-id <HECHO_ID> --dry-run
uv run python fetch_debug_playwright.py
```

`pyproject.toml` only defines runtime dependencies (`playwright`, `typer`) and requires Python 3.13+. There is currently no repo-defined build, lint, or test command, and no test suite in the repository.

The workspace also includes `.vscode/mcp.json` to expose a shared Playwright MCP server through `npx -y @playwright/mcp@latest` in editors that support workspace MCP configuration.

## High-level architecture

This repository is a Typer CLI for automating BANAVIM form submissions through Playwright.

- `cli.py` is the entrypoint. It validates the requested form name, reads a JSON payload file into `FormPayload`, loads `USER` and `PASSWORD` from the environment, maps `--dry-run` to `ExecutionMode`, prompts before real submissions, and calls `automation.runner.run_submission(...)`.
- `config.py` is the registry of supported forms. Each `FormDefinition` includes the target URL template, the submit button selector, the request pattern to intercept, and the logical-to-DOM field mapping.
- `domain\models.py` defines the shared data model used across the CLI and automation layers: `FormDefinition`, `FieldLocator`, `FormPayload`, `LoginCredentials`, `ExecutionMode`, and `SubmissionResult`.
- `automation\runner.py` owns browser lifecycle and orchestration. It formats the form URL from `url_params`, installs the route interceptor before navigation, attaches debug listeners, detects whether BANAVIM returned the login page, performs the username/password login flow when needed, waits for the first field to appear, delegates filling to `FormFiller`, clicks submit, and waits for the page to settle.
- `automation\filler.py` is the field execution engine. It walks the JSON payload keys, looks up each key in the selected `FormDefinition`, optionally waits on `FieldLocator.wait_for`, and then dispatches by `fill_method` (`fill`, `select`, `check`, `upload`).
- `automation\interceptor.py` captures the outbound matching request. In `DRY_RUN`, it returns a fake `200` response so the request never reaches BANAVIM; in `REAL`, it allows the intercepted request to continue.

## Key conventions

- The CLI form name is the key in `FORM_REGISTRY`. Adding support for another workflow means extending `config.py`, not branching inside `cli.py` or `runner.py`.
- `submit` now requires `USER` and `PASSWORD` in the environment because the automation starts from a fresh Playwright browser context and may need to authenticate before the form is reachable.
- JSON payload keys must match the logical field names in `FormDefinition.fields` exactly. Unknown keys raise immediately in `FormFiller`.
- `FieldLocator.wait_for` is used for dependent controls that populate asynchronously (for example, the Livewire-driven `servicios_id` select after `tipo_id` is chosen). Put the wait on the dependent field, not on the trigger field.
- URL placeholders in `FormDefinition.url` must stay aligned with the `url_params` keys passed from `cli.py` (`euv` and `hecho_id` in the current flow).
- Dry runs are intentionally visible in the browser unless `FORCE_HEADLESS=1` is set. Real submissions run headless by default and are protected by an interactive `typer.confirm(...)` prompt.
- BANAVIM serves the login page from the protected URL when the session is unauthenticated. `automation\runner.py` is responsible for detecting that state, switching to the `Usuario y contraseña` tab, filling `#email` / `#password`, and only then proceeding with form-specific automation.
- On navigation timeout, `automation\runner.py` writes `debug_navigation_timeout.html` in the repo root. Keep that behavior in mind when changing navigation or login-related code.
