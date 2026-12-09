# Agent guide

`fi-job-contract` is the stdlib-only contract package shared by `job-framework` (formerly `etl-framework`), `trellis`, and orchestrator adapters.

## Rules to keep

- **Zero runtime dependencies.** Never add third-party packages to `[project.dependencies]`. Keep `requires-python = ">=3.14"`, the floor shared with the Airflow 3 images, `job-framework`, and `trellis`.
- **Zero orchestrator lock-in.** Never import or name Airflow, Control-M, Kubernetes SDKs, or HTTP clients in this package.
- **Public-repo hygiene:** Use `contoso` placeholders in tests and docs (no internal names, people, or credentials).
- **Schema compatibility:** Any reader (`parse_termination_status`, `load_manifest`, `load_manifest_partial`) must explicitly check `schema_version` and reject unknown versions cleanly without leaking `Any`. Within a version, ignore unknown keys and keep vocabulary (`framework`, `phase`, `compute_profile`, `partitioning`, `date_arg`) open; never add a closed `Literal` check that would break an older reader on a new value.
- **Two layers:** The wire layer (`exit_codes`, `status`, `assets`, `meta`, `env_secrets`, `environments`, `manifest`, `connections`) must not import the orchestrator-helper layer (`classification`, `calendar`, `alerts`). `uv run lint-imports` enforces it.
- **Fail closed on secrets:** `env_secrets.is_secret_var` defaults to secret. Only widen the safe allowlists; never weaken a sensitive indicator.
- **Secure MSSQL connections:** `connections.build_mssql_connection_string` defaults to `Encrypt=yes` and `TrustServerCertificate=no`. Never change those defaults, never let `options` override target, credential, or TLS keys, and keep whole connection strings out of Key Vault (structured keys plus a `${..._PWD}` secret).
- **Termination tracker:** `TerminationTracker` never moves `side_effects` back to `"none"` once `mark_publishing()` has run, and keeps `run_id` and `recover_cmd` through `fail()`. Keep that invariant tested.
- **Golden fixtures:** `tests/fixtures/*.json` are wire-format contracts. Change them only alongside a `schema_version` bump.

## Checks

```sh
uv run pre-commit run --all-files
uv run lint-imports
uv run pytest
```
