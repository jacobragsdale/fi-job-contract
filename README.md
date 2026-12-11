# fi-job-contract (archived)

This package was folded into [fi-core](https://github.com/jacobragsdale/fi-core) 0.2.0 and is no longer developed. It
was never published.

It existed so a reader without pandas or pydantic, such as an Airflow DAG factory, could read what jobs write. No such
reader was built, so each concept had two definitions: a stdlib one here and a pydantic one in fi-core. Each now has
one, in fi-core.

| Module here | Now |
|---|---|
| `exit_codes` | `fi_core.errors.ExitCode` (same numbers; a code's name is its outcome) |
| `status` | `fi_core.status`: `Status` (schema 2), `Tracker` |
| `manifest` | `fi_core.manifest`: `JobManifest`, `Manifest` (schema 3), `scheduled` |
| `meta`, `assets` | `fi_core.meta`: `Owner`, `Sla`, `Runbook`, `Meta`, `Asset`, `check_cron` |
| `environments`, `env_secrets` | `fi_core.environments` (`read`, `variables`, `substitute`) and `fi_core._vars` |
| `connections` | `fi_core.drivers._login` |
| `alerts` | Slack formatting in `job_framework.alerts`; email and digest formatting removed |
| `classification`, `calendar` | removed: nothing called them |

The last release is tag `v0.3.1`. If a stdlib-only reader is ever needed again, it can read
`manifest.json` and the termination log as plain JSON, or a small package can be cut out of fi-core.
