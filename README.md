# fi-job-contract

Stdlib-only execution, termination-log, manifest, MSSQL connection, business-calendar, and alert-formatting contract shared across
`job-framework`, `trellis`, and orchestrator adapters (Airflow 3 on AKS, Control-M, Kubernetes Jobs, or Dagster).

## Zero dependencies by design

`fi-job-contract` has **zero runtime dependencies** and requires Python 3.14+ (`requires-python = ">=3.14"`), the
same floor as the Airflow 3 worker/triggerer images, `job-framework`, and `trellis`, so it installs into all of them
without version conflicts.

## Modules

The package has two layers. `import-linter` (`uv run lint-imports`) enforces that the wire layer never imports the
orchestrator-helper layer.

**Wire layer** — what jobs write and orchestrators read:

- `exit_codes.py` — Unified exit codes (`0..7`), `Outcome`, `SideEffects`, open `Framework`/`Phase` strings, `KNOWN_PHASES`
- `status.py` — `TerminationStatus` schema v1, atomic single-write `/dev/termination-log` writer/parser, and the
  per-invocation `TerminationTracker`
- `manifest.py` — Flat, orchestrator-agnostic `manifest.json` schema v2 (`RepoManifest`, `JobManifest`), strict
  `load_manifest` and per-job fault-tolerant `load_manifest_partial`
- `assets.py` — Asset names, `fi://` URIs, and `AssetRef` (`parse_declared_asset`, `table_asset_uri`, `model_asset_uri`)
- `meta.py` — Operational metadata: `OwnerSpec`, `SlaSpec`, `RunbookSpec`, `MetaSpec`, `Tier`, and the 5-field
  `validate_cron`
- `env_secrets.py` — Fail-closed `${VAR}` classifier (`is_secret_var`, `extract_env_vars`) for ConfigMap vs Secret
- `environments.py` — Strict reader for the shared `environments.toml` dialect (`read_environment_section`,
  `resolve_environments_location`, `substitute_env_vars`, `resolve_snapshot_root`)
- `connections.py` — Canonical, secure-by-default MSSQL connection strings from structured config
  (`build_mssql_connection_string`, `resolve_mssql_connection_string`, `describe_mssql_target`, `quote_odbc_value`)

**Orchestrator-helper layer** — pure logic built on the wire layer:

- `classification.py` — Pure Kubernetes/AKS pod failure classifier (`classify_pod`)
- `calendar.py` — Pure US fixed-income business-day calendar (`BusinessCalendar`, `us_bond_holidays`, `us_bond_early_closes`)
- `alerts.py` — Pure alert payload and Slack Block Kit / Email / morning-digest formatters

## Compatibility rules

Versioning is readers-first: a reader must support a shape before any writer emits it.

- `TerminationStatus` and manifest readers check `schema_version` (and the manifest's `contract_version`) strictly
  and reject unknown versions.
- Within a version, unknown keys are ignored, so additive fields never break older readers.
- `framework`, `phase`, `compute_profile`, `partitioning`, and `date_arg` are open non-empty strings. A status with a
  phase outside `KNOWN_PHASES` is accepted, but `side_effects="none"` is read as `"unknown"` so nothing is
  auto-retried on a phase the reader does not understand.
- Golden payloads in `tests/fixtures/` pin the v1 status and v2 manifest wire formats.

## Termination tracker

`TerminationTracker` writes a `TerminationStatus` at each phase of one `run`, `publish`, or `resume` invocation:

```python
from fi_job_contract import TerminationTracker

tracker = TerminationTracker(framework="job-framework", job="prices", partition="2026-12-05")
tracker.start()  # phase="started", side_effects="none"
tracker.mark_loaded(run_id="r1")  # phase="loaded"
tracker.mark_publishing()  # phase="publishing", side_effects="unknown"
tracker.finish(side_effects="committed")
# or, from an error handler: tracker.fail(exit_code, summary=..., recover_cmd=...)
```

`side_effects` only moves forward: after `mark_publishing()`, `fail()` keeps `"unknown"` (or `"partial"`) even when
told `"none"`, so a classifier never auto-retries a job that may have written. `run_id` and `recover_cmd` persist into
the final payload. `finish(outcome)` and `fail(exit_code)` derive the other half of the pair.

## Cron schedules

`validate_cron(expression)` raises `ValueError` unless the expression is a standard 5-field cron: `*`, in-range
numbers, `JAN`-`DEC` or `SUN`-`SAT` names, and `,` lists, `-` ranges, and `/` steps. Frameworks call it when a job
declares a schedule. Manifest readers do not, so a manifest written before 0.3.1 still loads.

## environments.toml

`read_environment_section` accepts only `snapshot_root`, `sources`, `destinations`, `alerting`, `data`, `provider`,
and `providers` in an `[environments.<name>]` section; any other key raises. The file location resolves from an
explicit argument, then `FI_ENVIRONMENTS`, then framework-specific variables passed as `env_var_names`, such as
`TRELLIS_ENVIRONMENTS`. It may be a path or `package:resource.toml`.

`${VAR}` references stay as written until a framework opens a source or destination and calls
`substitute_env_vars(value, where=..., skip_keys=("write",))`. `skip_keys` keeps a nested block unresolved, so a
read-only open never demands write credentials, and one `LookupError` names every variable that is not set.

`resolve_snapshot_root` applies one precedence order: an explicit CLI or API override, then the framework's variable
(such as `JOB_FRAMEWORK_SNAPSHOT_ROOT`), then the section's `snapshot_root` with `${VAR}` expanded, then an optional
fallback such as `./snapshots` for dry or fixture runs.

## MSSQL connections

Key Vault holds credentials only, never a whole connection string. A source names its target in structured keys, and
`resolve_mssql_connection_string` builds the ODBC string after `${VAR}` substitution:

```toml
[environments.prod.sources.warehouse]
kind = "mssql"
server = "sql.contoso.com"
database = "warehouse"
# port, auth ("entra" | "entra_msi" | "entra_interactive" | "entra_device_code" | "entra_integrated" | "sql" | "integrated"), encrypt ("yes" | "strict" | "no"), trust_server_certificate, options

[environments.prod.sources.warehouse.write]
user = "etl_writer"
password = "${WAREHOUSE_WRITE_PWD}"
```

- Defaults are secure: `Encrypt=yes` and `TrustServerCertificate=no`. With no `user` or `password`, `auth` is Entra
  (`Authentication=ActiveDirectoryDefault`); with them it is SQL auth, which needs both.
- The explicit Entra modes skip `ActiveDirectoryDefault`'s credential chain: `entra_msi` (`ActiveDirectoryMSI`, pods
  and VMs with a managed identity), `entra_interactive` (`ActiveDirectoryInteractive`, desktops and Citrix VDIs, where
  the chain would try IMDS before the Azure CLI), `entra_device_code` (`ActiveDirectoryDeviceCode`), and
  `entra_integrated` (`ActiveDirectoryIntegrated`). Like `entra` and `integrated`, each rejects `user` and `password`.
- A nested block such as `write` passes its source as `parent` and inherits `server`, `database`, `port`, `encrypt`,
  `trust_server_certificate`, and `options`, never credentials. A block with no connection keys resolves to its parent.
- Every value is ODBC-escaped, and NUL, CR, and LF are rejected. `options` adds driver keys such as `ApplicationName`
  or `Driver`, but a key that would override the target, credentials, or TLS settings (`Encrypt`, `PWD`, ...) raises.
- The legacy `connection_string` key still works, but a table that sets it alongside any structured key raises.
- `describe_mssql_target` gives `"<server>, database <database>"` for logs and errors, without credentials.

## Secret classification

`is_secret_var` treats every `${VAR}` as a secret unless it is allowlisted by the caller or matches a known-safe name,
suffix, or config key, and neither the variable nor its key path contains a sensitive indicator such as `PWD`, `DSN`,
`CONN`, `KEY`, or `WEBHOOK`. Sensitive indicators always win.

`SAFE_NON_SECRET_VARS` names `FI_ENVIRONMENT`, `FI_ENVIRONMENTS`, `TRELLIS_ENVIRONMENT`, and the `job-framework`
settings `JOB_FRAMEWORK_SNAPSHOT_ROOT`, `JOB_FRAMEWORK_LOG_LEVEL`, `JOB_FRAMEWORK_LOG_FORMAT`, `JOB_FRAMEWORK_GIT_SHA`,
and `JOB_FRAMEWORK_IMAGE`. `JOB_FRAMEWORK_PACKAGE_INDEX` stays fail-closed as a secret because package index URLs may
embed credentials.

## Calendar note

SIFMA recommends a 12:00 PM ET early close, not a full closure, when Good Friday is the first Friday of April (the
usual BLS Employment Situation release day, e.g. 2023-04-07 and 2026-04-03). Those days are business days and appear
in `us_bond_early_closes`. Use `BusinessCalendar(extra_holidays=..., excluded_holidays=...)` to correct the calendar
if SIFMA or BLS deviates.
