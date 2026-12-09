const FACTS = {
  "page": {
    "system": "fi-job-contract",
    "version": "0.3.0",
    "commit": "648bede",
    "root": "../.."
  },
  "intro": {
    "claims": [
      {
        "id": "zero_deps",
        "text": "The package declares zero runtime dependencies and supports Python 3.12 and newer.",
        "src": [
          ["pyproject.toml", "requires-python = \">=3.12\""],
          ["pyproject.toml", "dependencies = []"]
        ]
      },
      {
        "id": "no_lockin",
        "text": "The package never imports orchestrator SDKs or HTTP clients. External orchestrator adapters import this contract instead.",
        "src": [
          ["AGENTS.md", "Never import or name Airflow, Control-M, Kubernetes SDKs, or HTTP clients in this package."],
          ["src/fi_job_contract/classification.py", "keeping all failure-precedence rules deterministic, dependency-free, and unit-testable without a cluster."]
        ]
      },
      {
        "id": "two_layers",
        "text": "Eleven source modules split into a wire layer and an orchestrator-helper layer enforced by import-linter.",
        "src": [
          ["pyproject.toml", "name = \"Wire layer must not import orchestrator helpers\""],
          ["pyproject.toml", "type = \"forbidden\""]
        ]
      }
    ]
  },
  "execution": {
    "lanes": [
      {
        "id": "deploy",
        "title": "Build / deploy CLI",
        "note": "per-repository manifest emission",
        "where": "at build or deploy time",
        "role": "wire",
        "src": [
          ["src/fi_job_contract/manifest.py", "deployment manifest schema (v2) emitted by `etl manifest` and `trellis manifest`."],
          ["src/fi_job_contract/manifest.py", "Top-level manifest emitted per repository."]
        ]
      },
      {
        "id": "disk",
        "title": "On disk",
        "note": "wire payloads and config files",
        "where": "on disk",
        "role": "artifact",
        "src": [
          ["src/fi_job_contract/status.py", "DEFAULT_TERMINATION_LOG_PATH = Path(\"/dev/termination-log\")"],
          ["src/fi_job_contract/manifest.py", "def dump_manifest(manifest: RepoManifest) -> str:"]
        ]
      },
      {
        "id": "job",
        "title": "Job process",
        "note": "per-run `etl-framework`, `trellis`, or other runner",
        "where": "in the job process at runtime",
        "role": "wire",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "Open, non-empty framework name (e.g. `etl-framework`, `trellis`)."]
        ]
      },
      {
        "id": "orch",
        "title": "Orchestrator adapter",
        "note": "loads manifests, classifies pods, formats alerts",
        "where": "in the orchestrator adapter",
        "role": "helper",
        "src": [
          ["src/fi_job_contract/classification.py", "def classify_pod(pod: PodState, *, retry_safe: bool) -> Verdict:"],
          ["src/fi_job_contract/alerts.py", "def format_slack_payload(alert: AlertPayload) -> dict[str, object]:"]
        ]
      }
    ],
    "things": [
      {
        "id": "manifest_file",
        "label": ["`manifest.json`", "schema v2"],
        "lane": "disk",
        "col": 1,
        "role": "artifact",
        "src": [
          ["src/fi_job_contract/manifest.py", "MANIFEST_SCHEMA_VERSION = \"2\""],
          ["tests/fixtures/manifest_v2.json", "\"schema_version\": \"2\","]
        ]
      },
      {
        "id": "env_file",
        "label": ["`environments.toml`", "`${VAR}` config"],
        "lane": "disk",
        "col": 3,
        "role": "artifact",
        "src": [
          ["src/fi_job_contract/environments.py", "def read_environment_section(location: str, environment: str,"],
          ["src/fi_job_contract/environments.py", "ENVIRONMENT_SECTION_KEYS: frozenset[str] = frozenset({\"snapshot_root\", \"sources\", \"destinations\", \"alerting\", \"data\", \"provider\", \"providers\"})"]
        ]
      },
      {
        "id": "term_log",
        "label": ["`/dev/termination-log`", "2048 B + newline (2049 B)"],
        "lane": "disk",
        "col": 5,
        "role": "artifact",
        "src": [
          ["src/fi_job_contract/status.py", "DEFAULT_TERMINATION_LOG_PATH = Path(\"/dev/termination-log\")"],
          ["src/fi_job_contract/status.py", "MAX_TERMINATION_BYTES = 2048"],
          ["src/fi_job_contract/status.py", "encoded = (status.to_json() + \"\\n\").encode(\"utf-8\")"]
        ]
      }
    ],
    "chain": false,
    "edges": [
      ["emit", "load_manifest"],
      ["load_manifest", "read_env"],
      ["read_env", "phase_start"],
      ["phase_start", "phase_done"],
      ["phase_done", "classify", {"leave": "v"}],
      ["classify", "alert"],
      ["emit", "manifest_file", {"role": "artifact", "dash": true}],
      ["manifest_file", "load_manifest", {"role": "artifact", "dash": true, "leave": "v"}],
      ["env_file", "read_env", {"role": "artifact", "dash": true}],
      ["phase_start", "term_log", {"role": "artifact", "dash": true, "leave": "v"}],
      ["phase_done", "term_log", {"role": "artifact", "dash": true}],
      ["term_log", "classify", {"role": "artifact", "dash": true}]
    ],
    "steps": [
      {
        "id": "emit",
        "short": ["Emit", "manifest"],
        "title": "Emit v2 manifest",
        "lane": "deploy",
        "col": 1,
        "what": "At build or deploy time, a repository CLI serializes its jobs, `fi://` assets, env var names, secrets, and `MetaSpec` into a flat v2 manifest using `dump_manifest`.",
        "code": "`manifest.dump_manifest`, `assets.AssetRef`, `env_secrets.extract_env_vars`",
        "disk": "Writes `manifest.json` with `schema_version = \"2\"` and `contract_version = 1`.",
        "fail": "Raises `ValueError` if a job sets both `schedule` and `consumes`, has empty `args`, or carries an invalid asset name.",
        "src": [
          ["src/fi_job_contract/manifest.py", "def dump_manifest(manifest: RepoManifest) -> str:"],
          ["src/fi_job_contract/manifest.py", "if self.schedule is not None and self.consumes:"],
          ["src/fi_job_contract/manifest.py", "if not self.args:"]
        ]
      },
      {
        "id": "load_manifest",
        "short": ["Load manifest", "and schedule"],
        "title": "Load manifest and resolve partition date",
        "lane": "orch",
        "col": 2,
        "where": "in the orchestrator adapter (deploy and schedule time)",
        "what": "The contract offers `load_manifest` and `load_manifest_partial` to parse `manifest.json` (including `required_env_vars` and `required_secrets`), plus `BusinessCalendar.business_date_for` to compute `--as-of` dates.",
        "code": "`manifest.load_manifest_partial`, `calendar.BusinessCalendar.business_date_for`",
        "disk": "Reads `manifest.json` without modifying it.",
        "fail": "Raises on unsupported versions. `load_manifest_partial` keeps valid jobs and records broken entries in `ManifestJobError`.",
        "src": [
          ["src/fi_job_contract/manifest.py", "def load_manifest_partial(raw: str | bytes) -> tuple[RepoManifest, tuple[ManifestJobError, ...]]:"],
          ["src/fi_job_contract/manifest.py", "required_env_vars: tuple[str, ...] = ()"],
          ["src/fi_job_contract/manifest.py", "required_secrets: tuple[str, ...] = ()"],
          ["src/fi_job_contract/calendar.py", "def business_date_for(self, instant: datetime, *, offset_days: int = 0) -> date:"]
        ]
      },
      {
        "id": "read_env",
        "short": ["Resolve", "environment"],
        "title": "Read environments.toml and build connections",
        "lane": "job",
        "col": 3,
        "what": "At runtime the job finds its config file via `resolve_environments_location`, reads `[environments.<name>]`, lazily substitutes `${VAR}`, and builds secure MSSQL ODBC strings.",
        "code": "`environments.read_environment_section`, `environments.substitute_env_vars`, `connections.resolve_mssql_connection_string`",
        "disk": "Reads a filesystem path or `package:resource.toml` with `${VAR}` left unsubstituted until a source opens.",
        "fail": "Raises `ValueError` on unknown section keys or blocked MSSQL options, and `LookupError` when a needed `${VAR}` is missing from the environment.",
        "src": [
          ["src/fi_job_contract/environments.py", "def resolve_environments_location(explicit: str | None = None, *, env_var_names: Sequence[str] = (), environ: Mapping[str, str] | None = None) -> str | None:"],
          ["src/fi_job_contract/environments.py", "def substitute_env_vars(value: object, *, where: str, environ: Mapping[str, str] | None = None) -> object:"],
          ["src/fi_job_contract/connections.py", "def resolve_mssql_connection_string(config: Mapping[str, object], *, parent: Mapping[str, object] | None = None) -> str:"]
        ]
      },
      {
        "id": "phase_start",
        "short": ["Write started", "and loaded"],
        "title": "Record pre-publish phases",
        "lane": "job",
        "col": 4,
        "what": "The job writes `TerminationStatus` at `started` and again at `loaded` with `side_effects=\"none\"` before touching any destination.",
        "code": "`status.write_status`, `status.resolve_status_path`, `exit_codes.KNOWN_PHASES`",
        "disk": "Truncates and writes compact UTF-8 JSON in one `os.write()` call to `JOB_STATUS_PATH` or `/dev/termination-log`.",
        "fail": "Returns `False` without raising if no target path is writable. If a written log exists at disruption, it proves `side_effects=\"none\"`.",
        "src": [
          ["src/fi_job_contract/status.py", "def write_status(status: TerminationStatus, *, path: Path | None = None) -> bool:"],
          ["src/fi_job_contract/status.py", "Returns False if no target is writable."],
          ["src/fi_job_contract/status.py", "fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)"],
          ["src/fi_job_contract/classification.py", "pre_publish = status is not None and status.phase in {\"started\", \"loaded\"} and status.side_effects == \"none\""]
        ]
      },
      {
        "id": "phase_done",
        "short": ["Publish and", "exit 0..7"],
        "title": "Publish outputs, write done, and exit",
        "lane": "job",
        "col": 5,
        "what": "Before writing outputs, the job records `publishing`. On completion it writes `phase=\"done\"` with matching `outcome` and `exit_code` (0 through 7), truncating `summary` to fit within 2048 bytes.",
        "code": "`status.TerminationStatus.to_json`, `exit_codes.ExitCode`, `exit_codes.OUTCOME_TO_EXIT_CODE`",
        "disk": "Overwrites `/dev/termination-log` with the final v1 status JSON in one `os.write()` call.",
        "fail": "Raises `ValueError` at construction if `phase=\"done\"` lacks `outcome` or `exit_code`, or if `outcome` disagrees with `exit_code`.",
        "src": [
          ["src/fi_job_contract/status.py", "if self.phase == \"done\":"],
          ["src/fi_job_contract/status.py", "def to_json(self, *, max_bytes: int = MAX_TERMINATION_BYTES) -> str:"],
          ["src/fi_job_contract/exit_codes.py", "class ExitCode(IntEnum):"]
        ]
      },
      {
        "id": "classify",
        "short": ["Classify", "pod state"],
        "title": "Classify pod exit and infrastructure signals",
        "lane": "orch",
        "col": 6,
        "what": "The adapter fills `PodState` from the terminated container and calls `classify_pod(pod, retry_safe=...)`. The classifier evaluates 10 ordered precedence rules from cluster disruption down to application exit codes.",
        "code": "`classification.classify_pod`, `status.parse_termination_status`",
        "disk": "Reads the captured termination message string and returns `Verdict(action, category, reason, status)`.",
        "fail": "Soft exit codes 3, 4, and 7 are rejected as `unclassified_error` unless backed by a valid matching `phase=\"done\"` payload.",
        "src": [
          ["src/fi_job_contract/classification.py", "def classify_pod(pod: PodState, *, retry_safe: bool) -> Verdict:"],
          ["src/fi_job_contract/classification.py", "if status is None or status.phase != \"done\" or status.exit_code != exit_code:"]
        ]
      },
      {
        "id": "alert",
        "short": ["Format", "alerts"],
        "title": "Format incident alerts and morning digest",
        "lane": "orch",
        "col": 7,
        "what": "The adapter builds `AlertPayload.from_meta` from the verdict and manifest `MetaSpec`, then renders Slack Block Kit JSON, plain-text email, HTML email, or a morning digest.",
        "code": "`alerts.AlertPayload.from_meta`, `alerts.format_slack_payload`, `alerts.format_morning_digest`",
        "disk": "Performs pure in-memory formatting with zero network I/O, and the caller delivers the returned dicts or strings.",
        "fail": "Does no network I/O, so delivery errors happen in the caller. Slack formatting caps headers at 150 chars, fields at 10, and errors at 1500 chars.",
        "src": [
          ["src/fi_job_contract/alerts.py", "def from_meta("],
          ["src/fi_job_contract/alerts.py", "def format_morning_digest(digest: DigestSummary, *, note: str = \"\") -> dict[str, object]:"],
          ["src/fi_job_contract/alerts.py", "{\"type\": \"header\", \"text\": {\"type\": \"plain_text\", \"text\": header[:150]}},"],
          ["src/fi_job_contract/alerts.py", "{\"type\": \"section\", \"fields\": fields[:10]},"],
          ["src/fi_job_contract/alerts.py", "blocks.append({\"type\": \"section\", \"text\": {\"type\": \"mrkdwn\", \"text\": f\"*Error:*\\n```{alert.error[:1500]}```\"}})"]
        ]
      }
    ]
  },
  "classification": {
    "claims": [
      {
        "id": "precedence_order",
        "text": "classify_pod evaluates ten rules in strict order from cluster disruption to container resource errors to application exit codes.",
        "src": [
          ["src/fi_job_contract/classification.py", "Classify a pod's terminal state in strict precedence order: infra disruption -> resource/config -> payload."]
        ]
      },
      {
        "id": "unknown_phase_downgrade",
        "text": "parse_termination_status accepts a phase outside KNOWN_PHASES but coerces side_effects from none to unknown so a disruption on an unrecognized phase is never auto-retried.",
        "src": [
          ["src/fi_job_contract/status.py", "if phase not in KNOWN_PHASES and side_effects == \"none\":"],
          ["src/fi_job_contract/status.py", "side_effects = \"unknown\""]
        ]
      },
      {
        "id": "js_classify_mirror",
        "text": "The interactive classifier mirrors the ten precedence checks of classify_pod and parse_termination_status in classification.py and status.py.",
        "src": [
          ["src/fi_job_contract/classification.py", "def classify_pod(pod: PodState, *, retry_safe: bool) -> Verdict:"],
          ["src/fi_job_contract/classification.py", "def _classify_application_exit(exit_code: int | None, *, status: TerminationStatus | None) -> Verdict:"],
          ["src/fi_job_contract/status.py", "def parse_termination_status(raw: str | None) -> TerminationStatus | None:"]
        ]
      }
    ],
    "exit_codes": [
      {
        "id": "exit_0",
        "code": 0,
        "member": "ExitCode.OK",
        "outcome": "ok",
        "soft": false,
        "action": "succeed",
        "rule": "Clean success never depends on the termination log surviving pod GC.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "EXIT_OK: int = int(ExitCode.OK)"],
          ["src/fi_job_contract/classification.py", "if pod.exit_code == EXIT_OK:"]
        ]
      },
      {
        "id": "exit_1",
        "code": 1,
        "member": "ExitCode.ERROR",
        "outcome": "error",
        "soft": false,
        "action": "fail",
        "rule": "Hard failure mapped to outcome `error`. Always returns `fail` with category `error` when confirmed, or `unclassified_error` without a matching `done` log.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "ERROR = 1"],
          ["src/fi_job_contract/exit_codes.py", "\"error\": EXIT_ERROR,"],
          ["src/fi_job_contract/classification.py", "if status is None or status.phase != \"done\" or status.exit_code != exit_code:"],
          ["src/fi_job_contract/classification.py", "return Verdict(\"fail\", status.outcome or \"error\", status.summary or f\"job failed with exit_code={exit_code}\", status=status)"]
        ]
      },
      {
        "id": "exit_2",
        "code": 2,
        "member": "ExitCode.USAGE",
        "outcome": "usage",
        "soft": false,
        "action": "fail",
        "rule": "Hard failure mapped to outcome `usage`. Always returns `fail` with category `usage` when confirmed, or `unclassified_error` without a matching `done` log.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "USAGE = 2"],
          ["src/fi_job_contract/exit_codes.py", "\"usage\": EXIT_USAGE,"],
          ["src/fi_job_contract/classification.py", "return Verdict(\"fail\", status.outcome or \"error\", status.summary or f\"job failed with exit_code={exit_code}\", status=status)"]
        ]
      },
      {
        "id": "exit_3",
        "code": 3,
        "member": "ExitCode.NOT_READY",
        "outcome": "not_ready",
        "soft": true,
        "action": "reschedule",
        "rule": "Reschedules only when confirmed by a matching `phase=\"done\"`, `outcome=\"not_ready\"` payload.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "NOT_READY = 3"],
          ["src/fi_job_contract/classification.py", "if exit_code == EXIT_NOT_READY and status.outcome == \"not_ready\":"]
        ]
      },
      {
        "id": "exit_4",
        "code": 4,
        "member": "ExitCode.UNAVAILABLE",
        "outcome": "unavailable",
        "soft": true,
        "action": "retry / fail",
        "rule": "Retries only with a matching payload and `side_effects=\"none\"`. Any other `side_effects` fails as `partial_publish`.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "UNAVAILABLE = 4"],
          ["src/fi_job_contract/classification.py", "if exit_code == EXIT_UNAVAILABLE and status.outcome == \"unavailable\":"]
        ]
      },
      {
        "id": "exit_5",
        "code": 5,
        "member": "ExitCode.INVALID_DATA",
        "outcome": "invalid_data",
        "soft": false,
        "action": "fail",
        "rule": "Hard failure mapped to outcome `invalid_data`. Always returns `fail` with category `invalid_data` when confirmed, or `unclassified_error` without a matching `done` log.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "INVALID_DATA = 5"],
          ["src/fi_job_contract/exit_codes.py", "\"invalid_data\": EXIT_INVALID_DATA,"],
          ["src/fi_job_contract/classification.py", "return Verdict(\"fail\", status.outcome or \"error\", status.summary or f\"job failed with exit_code={exit_code}\", status=status)"]
        ]
      },
      {
        "id": "exit_6",
        "code": 6,
        "member": "ExitCode.PARTIAL_PUBLISH",
        "outcome": "partial_publish",
        "soft": false,
        "action": "fail",
        "rule": "Hard failure mapped to outcome `partial_publish`. Always returns `fail` with category `partial_publish` when confirmed, or `unclassified_error` without a matching `done` log.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "PARTIAL_PUBLISH = 6"],
          ["src/fi_job_contract/exit_codes.py", "\"partial_publish\": EXIT_PARTIAL_PUBLISH,"],
          ["src/fi_job_contract/classification.py", "return Verdict(\"fail\", status.outcome or \"error\", status.summary or f\"job failed with exit_code={exit_code}\", status=status)"]
        ]
      },
      {
        "id": "exit_7",
        "code": 7,
        "member": "ExitCode.PARTIAL_REJECTED",
        "outcome": "partial_rejected",
        "soft": true,
        "action": "succeed_warn",
        "rule": "Emits `succeed_warn` only when confirmed by a matching `phase=\"done\"`, `outcome=\"partial_rejected\"` payload.",
        "src": [
          ["src/fi_job_contract/exit_codes.py", "PARTIAL_REJECTED = 7"],
          ["src/fi_job_contract/classification.py", "if exit_code == EXIT_PARTIAL_REJECTED and status.outcome == \"partial_rejected\":"]
        ]
      }
    ],
    "presets": [
      {
        "id": "p_ok",
        "label": "Exit 0 clean",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Completed",
          "exit_code": "0",
          "has_status": true,
          "phase": "done",
          "outcome": "ok",
          "side_effects": "committed",
          "summary": "published 1420 prices",
          "retry_safe": false
        },
        "expected": {
          "action": "succeed",
          "category": "ok",
          "rule": "Rule 9 (clean exit 0)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if pod.exit_code == EXIT_OK:"]
        ],
        "made_up": "illustrative termination summary 'published 1420 prices'"
      },
      {
        "id": "p_not_ready",
        "label": "Exit 3 not ready",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "3",
          "has_status": true,
          "phase": "done",
          "outcome": "not_ready",
          "side_effects": "none",
          "summary": "vendor prices for 2026-12-04 not yet landed",
          "retry_safe": false
        },
        "expected": {
          "action": "reschedule",
          "category": "not_ready",
          "rule": "Rule 10 (soft outcome confirmed by payload)"
        },
        "src": [
          ["tests/fixtures/termination_status_v1.json", "\"summary\": \"vendor prices for 2026-12-04 not yet landed\","],
          ["src/fi_job_contract/classification.py", "return Verdict(\"reschedule\", \"not_ready\", status.summary or \"upstream data not ready\", status=status)"]
        ]
      },
      {
        "id": "p_unavail_clean",
        "label": "Exit 4 before writes",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "4",
          "has_status": true,
          "phase": "done",
          "outcome": "unavailable",
          "side_effects": "none",
          "summary": "warehouse connection timed out",
          "retry_safe": false
        },
        "expected": {
          "action": "retry",
          "category": "unavailable",
          "rule": "Rule 10 (unavailable with side_effects=none)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if status.side_effects == \"none\":"],
          ["src/fi_job_contract/classification.py", "return Verdict(\"retry\", \"unavailable\", status.summary or \"transient dependency outage before writes\", status=status)"]
        ],
        "made_up": "illustrative outage summary 'warehouse connection timed out'"
      },
      {
        "id": "p_unavail_partial",
        "label": "Exit 4 partial writes",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "4",
          "has_status": true,
          "phase": "done",
          "outcome": "unavailable",
          "side_effects": "partial",
          "summary": "warehouse dropped mid-write",
          "retry_safe": true
        },
        "expected": {
          "action": "fail",
          "category": "partial_publish",
          "rule": "Rule 10 (unavailable with non-none side_effects)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "return Verdict(\"fail\", \"partial_publish\", f\"unavailable reported with side_effects={status.side_effects!r}; refusing automatic retry\", status=status)"]
        ],
        "made_up": "illustrative outage summary 'warehouse dropped mid-write'"
      },
      {
        "id": "p_partial_rej",
        "label": "Exit 7 partial rejected",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "7",
          "has_status": true,
          "phase": "done",
          "outcome": "partial_rejected",
          "side_effects": "committed",
          "summary": "2 of 48 portfolios rejected by constraints",
          "retry_safe": false
        },
        "expected": {
          "action": "succeed_warn",
          "category": "partial_rejected",
          "rule": "Rule 10 (partial_rejected confirmed by payload)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "return Verdict(\"succeed_warn\", \"partial_rejected\", status.summary or \"completed with rejected portfolios\", status=status)"]
        ],
        "made_up": "illustrative rejection summary '2 of 48 portfolios rejected by constraints'"
      },
      {
        "id": "p_unmatched",
        "label": "Exit 3 without log",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "3",
          "has_status": false,
          "phase": "done",
          "outcome": "not_ready",
          "side_effects": "none",
          "summary": "",
          "retry_safe": false
        },
        "expected": {
          "action": "fail",
          "category": "unclassified_error",
          "rule": "Rule 10 (no matching termination status)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "return Verdict(\"fail\", \"unclassified_error\", f\"container exited with code={exit_code} without a matching termination status payload\", status=status)"]
        ]
      },
      {
        "id": "p_disrupt_pre",
        "label": "Node drain at loaded",
        "state": {
          "vanished": false,
          "disruption_target": true,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "143",
          "has_status": true,
          "phase": "loaded",
          "outcome": "",
          "side_effects": "none",
          "summary": "",
          "retry_safe": false
        },
        "expected": {
          "action": "retry",
          "category": "pod_disrupted",
          "rule": "Rule 2 (DisruptionTarget proven before publishing)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if pod.disruption_target:"],
          ["src/fi_job_contract/classification.py", "detail = f\"{reason}; proven before publishing\" if pre_publish else f\"{reason}; job is retry_safe\""]
        ]
      },
      {
        "id": "p_disrupt_unknown",
        "label": "Drain on unknown phase",
        "state": {
          "vanished": false,
          "disruption_target": true,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "143",
          "has_status": true,
          "phase": "validating",
          "outcome": "",
          "side_effects": "none",
          "summary": "",
          "retry_safe": false
        },
        "expected": {
          "action": "fail",
          "category": "pod_disrupted",
          "rule": "Rule 2 (unknown phase downgrades side_effects to unknown)"
        },
        "src": [
          ["tests/test_compat.py", "def test_unknown_phase_disruption_is_not_auto_retried() -> None:"],
          ["src/fi_job_contract/status.py", "if phase not in KNOWN_PHASES and side_effects == \"none\":"]
        ]
      },
      {
        "id": "p_oom",
        "label": "OOMKilled (137)",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "OOMKilled",
          "exit_code": "137",
          "has_status": true,
          "phase": "loaded",
          "outcome": "",
          "side_effects": "none",
          "summary": "",
          "retry_safe": true
        },
        "expected": {
          "action": "fail",
          "category": "oom_killed",
          "rule": "Rule 6 (OOMKilled always fails fast)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if pod.terminated_reason == \"OOMKilled\":"]
        ]
      },
      {
        "id": "p_evicted",
        "label": "Evicted disk limit",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "Evicted",
          "waiting_reason": "",
          "terminated_reason": "",
          "exit_code": "",
          "has_status": false,
          "phase": "loaded",
          "outcome": "",
          "side_effects": "none",
          "summary": "",
          "retry_safe": true
        },
        "expected": {
          "action": "fail",
          "category": "ephemeral_storage_evicted",
          "rule": "Rule 3 (Evicted without DisruptionTarget)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if pod.pod_reason == \"Evicted\":"]
        ]
      },
      {
        "id": "p_vanished",
        "label": "Pod vanished (404)",
        "state": {
          "vanished": true,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "",
          "exit_code": "",
          "has_status": false,
          "phase": "loaded",
          "outcome": "",
          "side_effects": "none",
          "summary": "",
          "retry_safe": true
        },
        "expected": {
          "action": "retry",
          "category": "pod_vanished",
          "rule": "Rule 1 (vanished 404 follows retry_safe)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if pod.vanished:"]
        ]
      },
      {
        "id": "p_sigterm",
        "label": "SIGTERM timeout (143)",
        "state": {
          "vanished": false,
          "disruption_target": false,
          "pod_reason": "",
          "waiting_reason": "",
          "terminated_reason": "Error",
          "exit_code": "143",
          "has_status": true,
          "phase": "loaded",
          "outcome": "",
          "side_effects": "none",
          "summary": "",
          "retry_safe": true
        },
        "expected": {
          "action": "fail",
          "category": "terminated_sigterm",
          "rule": "Rule 8 (SIGTERM without DisruptionTarget)"
        },
        "src": [
          ["src/fi_job_contract/classification.py", "if pod.exit_code == _SIGTERM_EXIT:"]
        ]
      }
    ]
  },
  "layers": {
    "claims": [
      {
        "id": "import_linter_output",
        "text": "import-linter analyzes 12 files and 19 internal dependencies and keeps the forbidden contract between the wire layer and the orchestrator-helper layer.",
        "summary": "12 files, 19 dependencies, 1 contract kept",
        "ran": "uv run lint-imports"
      }
    ],
    "modules": [
      {
        "id": "exit_codes",
        "layer": "wire",
        "file": "src/fi_job_contract/exit_codes.py",
        "imports": [],
        "role": "wire",
        "summary": "Unified exit codes `0..7`, `Outcome`, `SideEffects`, open `Framework` and `Phase` types, `KNOWN_PHASES`, and `SOFT_OUTCOMES`.",
        "exports": ["ExitCode", "EXIT_CODE_TO_OUTCOME", "OUTCOME_TO_EXIT_CODE", "KNOWN_PHASES", "SOFT_OUTCOMES"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.exit_codes\","],
          ["src/fi_job_contract/exit_codes.py", "KNOWN_PHASES: frozenset[str] = frozenset({\"started\", \"loaded\", \"publishing\", \"done\"})"]
        ]
      },
      {
        "id": "status",
        "layer": "wire",
        "file": "src/fi_job_contract/status.py",
        "imports": ["exit_codes"],
        "role": "wire",
        "summary": "`TerminationStatus` schema v1, single-write `/dev/termination-log` writer (`write_status`), and readers-first parser (`parse_termination_status`).",
        "exports": ["TerminationStatus", "write_status", "parse_termination_status", "resolve_status_path", "MAX_TERMINATION_BYTES"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.status\","],
          ["src/fi_job_contract/status.py", "from fi_job_contract.exit_codes import EXIT_CODE_TO_OUTCOME, KNOWN_PHASES, OUTCOME_TO_EXIT_CODE, Framework, Outcome, Phase, SideEffects"]
        ]
      },
      {
        "id": "assets",
        "layer": "wire",
        "file": "src/fi_job_contract/assets.py",
        "imports": [],
        "role": "wire",
        "summary": "Logical asset names, RFC 3986 URI validation, `fi://` URI builders, and `parse_declared_asset`.",
        "exports": ["AssetRef", "parse_declared_asset", "table_asset_uri", "model_asset_uri", "normalize_asset_name"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.assets\","],
          ["src/fi_job_contract/assets.py", "ASSET_NAME_RE = re.compile(r\"^[a-z][a-z0-9_.-]{0,127}$\")"]
        ]
      },
      {
        "id": "meta",
        "layer": "wire",
        "file": "src/fi_job_contract/meta.py",
        "imports": [],
        "role": "wire",
        "summary": "Operational metadata dataclasses (`OwnerSpec`, `SlaSpec`, `RunbookSpec`, `MetaSpec`) and `VALID_TIERS`.",
        "exports": ["OwnerSpec", "SlaSpec", "RunbookSpec", "MetaSpec", "VALID_TIERS"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.meta\","],
          ["src/fi_job_contract/meta.py", "VALID_TIERS: frozenset[str] = frozenset({\"critical\", \"standard\", \"best_effort\"})"]
        ]
      },
      {
        "id": "manifest",
        "layer": "wire",
        "file": "src/fi_job_contract/manifest.py",
        "imports": ["assets", "exit_codes", "meta"],
        "role": "wire",
        "summary": "Flat v2 `RepoManifest` and `JobManifest` schema, `dump_manifest`, strict `load_manifest`, and fault-tolerant `load_manifest_partial`.",
        "exports": ["RepoManifest", "JobManifest", "ManifestJobError", "load_manifest", "load_manifest_partial", "dump_manifest"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.manifest\","],
          ["src/fi_job_contract/manifest.py", "from fi_job_contract.assets import ASSET_NAME_RE, AssetRef, validate_asset_name, validate_asset_uri"],
          ["src/fi_job_contract/manifest.py", "from fi_job_contract.meta import VALID_TIERS, MetaSpec, Owner, OwnerSpec, Runbook, RunbookSpec, Sla, SlaSpec, Tier"]
        ]
      },
      {
        "id": "env_secrets",
        "layer": "wire",
        "file": "src/fi_job_contract/env_secrets.py",
        "imports": [],
        "role": "wire",
        "summary": "Fail-closed `${VAR}` classifier (`is_secret_var`) and recursive config walker (`extract_env_vars`) splitting ConfigMap vars from Secret vars.",
        "exports": ["is_secret_var", "extract_env_vars", "SENSITIVE_INDICATORS", "SAFE_NON_SECRET_VARS", "SAFE_NON_SECRET_SUFFIXES", "SAFE_NON_SECRET_KEYS"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.env_secrets\","],
          ["src/fi_job_contract/env_secrets.py", "VAR_PATTERN = re.compile(r\"\\$\\{([A-Za-z_][A-Za-z0-9_]*)\\}\")"]
        ]
      },
      {
        "id": "environments",
        "layer": "wire",
        "file": "src/fi_job_contract/environments.py",
        "imports": ["env_secrets"],
        "role": "wire",
        "summary": "Strict reader for `environments.toml` sections, path or `package:resource.toml` resolution, and lazy `${VAR}` substitution.",
        "exports": ["read_environment_section", "resolve_environments_location", "read_environment_text", "substitute_env_vars", "ENVIRONMENT_SECTION_KEYS"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.environments\","],
          ["src/fi_job_contract/environments.py", "from fi_job_contract.env_secrets import VAR_PATTERN"]
        ]
      },
      {
        "id": "connections",
        "layer": "wire",
        "file": "src/fi_job_contract/connections.py",
        "imports": [],
        "role": "wire",
        "summary": "Secure-by-default MSSQL ODBC connection string builder, parent-table inheritance, ODBC escaping, and credential-free target description.",
        "exports": ["build_mssql_connection_string", "resolve_mssql_connection_string", "describe_mssql_target", "quote_odbc_value", "MSSQL_STRUCTURED_KEYS"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.connections\","],
          ["src/fi_job_contract/connections.py", "MSSQL_STRUCTURED_KEYS: frozenset[str] = frozenset({\"server\", \"database\", \"port\", \"auth\", \"user\", \"password\", \"encrypt\", \"trust_server_certificate\", \"options\"})"]
        ]
      },
      {
        "id": "classification",
        "layer": "helper",
        "file": "src/fi_job_contract/classification.py",
        "imports": ["exit_codes", "status"],
        "role": "helper",
        "summary": "Pure pod failure classifier (`classify_pod`) mapping `PodState` and `retry_safe` to a `Verdict`.",
        "exports": ["PodState", "Verdict", "Action", "classify_pod"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.classification\","],
          ["src/fi_job_contract/classification.py", "from fi_job_contract.exit_codes import EXIT_NOT_READY, EXIT_OK, EXIT_PARTIAL_REJECTED, EXIT_UNAVAILABLE"],
          ["src/fi_job_contract/classification.py", "from fi_job_contract.status import TerminationStatus, parse_termination_status"]
        ]
      },
      {
        "id": "calendar",
        "layer": "helper",
        "file": "src/fi_job_contract/calendar.py",
        "imports": [],
        "role": "helper",
        "summary": "Pure US SIFMA bond-market calendar with Good Friday NFP early-close handling and firm holiday overrides.",
        "exports": ["BusinessCalendar", "us_bond_holidays", "us_bond_early_closes"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.calendar\","],
          ["src/fi_job_contract/calendar.py", "class BusinessCalendar:"]
        ]
      },
      {
        "id": "alerts",
        "layer": "helper",
        "file": "src/fi_job_contract/alerts.py",
        "imports": ["meta"],
        "role": "helper",
        "summary": "Pure `AlertPayload`, `DigestSummary`, Slack Block Kit, email text/HTML, morning digest, and `missing_sla_jobs` formatters.",
        "exports": ["AlertPayload", "DigestSummary", "format_slack_payload", "format_email_text", "format_email_html", "format_morning_digest", "missing_sla_jobs"],
        "src": [
          ["pyproject.toml", "\"fi_job_contract.alerts\","],
          ["src/fi_job_contract/alerts.py", "from fi_job_contract.meta import MetaSpec, OwnerSpec, RunbookSpec, SlaSpec, Tier"]
        ]
      }
    ]
  },
  "manifest": {
    "claims": [
      {
        "id": "readers_first",
        "text": "Manifest versioning is readers-first. Headers reject unknown schema_version and contract_version strictly, while unknown keys inside a supported version are ignored.",
        "src": [
          ["README.md", "Versioning is readers-first: a reader must support a shape before any writer emits it."],
          ["src/fi_job_contract/manifest.py", "SUPPORTED_MANIFEST_VERSIONS: frozenset[str] = frozenset({\"2\"})"],
          ["src/fi_job_contract/manifest.py", "SUPPORTED_CONTRACT_VERSIONS: frozenset[int] = frozenset({1})"]
        ]
      },
      {
        "id": "asset_helpers",
        "text": "parse_declared_asset converts bare names to fi://datasets/<name> and keeps full URIs while normalizing the final segment into AssetRef.name.",
        "src": [
          ["src/fi_job_contract/assets.py", "def parse_declared_asset(item: str) -> AssetRef:"],
          ["src/fi_job_contract/assets.py", "return AssetRef(name=name, uri=f\"{ASSET_URI_SCHEME}://datasets/{name}\")"]
        ]
      }
    ],
    "scenarios": [
      {
        "id": "golden_v2",
        "label": "Golden v2 fixture",
        "mode": "load_manifest",
        "status": "accepted",
        "highlight": ["schema_version", "contract_version", "prep_prices", "taxable_sma", "produces", "consumes"],
        "result": "Returns `RepoManifest` with 2 jobs (`prep_prices`, `taxable_sma` from the committed fixture). `dump_manifest` round-trips to the same JSON as `tests/fixtures/manifest_v2.json`.",
        "detail": "`prep_prices` runs on cron (`0 6 * * 1-5`) and produces `fi://datasets/prices_eod`. `taxable_sma` has `schedule: null` and consumes `prices_eod`, producing `fi://trellis/taxable_sma/targets`.",
        "snippet": "{\n  \"schema_version\": \"2\",\n  \"contract_version\": 1,\n  \"framework\": \"etl-framework\",\n  \"framework_version\": \"0.2.0\",\n  \"repo\": \"contoso-pricing-etl\",\n  \"environment\": \"prod\",\n  \"jobs\": [\n    { \"name\": \"prep_prices\", \"schedule\": \"0 6 * * 1-5\", \"consumes\": [],\n      \"produces\": [{ \"name\": \"prices_eod\", \"uri\": \"fi://datasets/prices_eod\" }] },\n    { \"name\": \"taxable_sma\", \"schedule\": null, \"consumes\": [\"prices_eod\"],\n      \"produces\": [{ \"name\": \"sma_targets\", \"uri\": \"fi://trellis/taxable_sma/targets\" }] }\n  ]\n}",
        "src": [
          ["tests/fixtures/manifest_v2.json", "\"repo\": \"contoso-pricing-etl\","],
          ["tests/fixtures/manifest_v2.json", "\"produces\": [{ \"name\": \"sma_targets\", \"uri\": \"fi://trellis/taxable_sma/targets\" }],"],
          ["tests/test_compat.py", "def test_golden_manifest_v2_round_trips() -> None:"]
        ]
      },
      {
        "id": "unknown_keys",
        "label": "Additive unknown keys",
        "mode": "load_manifest",
        "status": "accepted",
        "highlight": ["generated_by", "priority_class", "escalation"],
        "result": "Accepted without error. Unknown keys (`generated_by`, `priority_class`, `meta.escalation`) are ignored during parsing and omitted from `dump_manifest`.",
        "detail": "Older readers keep working when newer writers add metadata fields within `schema_version = \"2\"`.",
        "snippet": "{\n  \"schema_version\": \"2\",\n  \"contract_version\": 1,\n  \"generated_by\": \"contoso-ci\",\n  \"jobs\": [\n    { \"name\": \"prep_prices\", \"priority_class\": \"batch-high\",\n      \"meta\": { \"tier\": \"critical\", \"escalation\": \"pager\" } }\n  ]\n}",
        "src": [
          ["tests/test_compat.py", "payload[\"generated_by\"] = \"contoso-ci\""],
          ["tests/test_compat.py", "jobs[0][\"priority_class\"] = \"batch-high\""],
          ["tests/test_compat.py", "assert \"priority_class\" not in dump_manifest(manifest)"]
        ]
      },
      {
        "id": "open_vocab",
        "label": "Open vocabulary",
        "mode": "load_manifest",
        "status": "accepted",
        "highlight": ["framework", "compute_profile", "partitioning", "date_arg"],
        "result": "Accepted. `framework`, `compute_profile`, `partitioning`, and `date_arg` are open non-empty strings, never closed `Literal` unions.",
        "detail": "A new runner such as `contoso-dbt-runner` with `compute_profile = \"gpu-xl\"`, `partitioning = \"hourly\"`, and `date_arg = \"--window\"` parses cleanly. Blank strings are still rejected with `ValueError`.",
        "snippet": "{\n  \"framework\": \"contoso-dbt-runner\",\n  \"compute_profile\": \"gpu-xl\",\n  \"partitioning\": \"hourly\",\n  \"date_arg\": \"--window\",\n  \"args\": [\"etl\", \"run\", \"prep_prices\"]\n}",
        "src": [
          ["tests/test_compat.py", "jobs[0][\"compute_profile\"] = \"gpu-xl\""],
          ["tests/test_compat.py", "jobs[0][\"partitioning\"] = \"hourly\""],
          ["tests/test_compat.py", "jobs[0][\"date_arg\"] = \"--window\""],
          ["tests/test_compat.py", "def test_manifest_rejects_empty_open_strings(key: str, value: str) -> None:"]
        ]
      },
      {
        "id": "partial_load",
        "label": "Fault-tolerant partial load",
        "mode": "load_manifest_partial",
        "status": "partial",
        "highlight": ["broken_job", "retry_safe", "not"],
        "result": "Returns `(RepoManifest(jobs=(prep_prices, taxable_sma)), (ManifestJobError(1, 'broken_job', ...), ManifestJobError(3, None, ...)))`.",
        "detail": "One malformed job entry cannot take down sibling jobs during DAG loading, whereas `load_manifest` raises `TypeError` on the first bad entry. Bad headers (`schema_version = \"3\"` or `contract_version = 9`) still raise in both functions.",
        "snippet": "\"jobs\": [\n  { \"name\": \"prep_prices\", \"retry_safe\": true, ... },\n  { \"name\": \"broken_job\", \"retry_safe\": \"yes\", ... },\n  { \"name\": \"taxable_sma\", \"retry_safe\": false, ... },\n  [\"not\", \"a\", \"job\"]\n]",
        "src": [
          ["tests/test_compat.py", "def test_load_manifest_partial_keeps_valid_jobs_and_reports_broken_ones() -> None:"],
          ["tests/test_compat.py", "def test_load_manifest_partial_still_rejects_unsupported_header() -> None:"],
          ["src/fi_job_contract/manifest.py", "class ManifestJobError:"]
        ]
      },
      {
        "id": "rejected_rules",
        "label": "Rejected invariants",
        "mode": "load_manifest",
        "status": "rejected",
        "highlight": ["schedule", "consumes", "schema_version"],
        "result": "Raises `ValueError` for unsupported `schema_version`, unsupported `contract_version`, non-positive `timeout_minutes`, or setting both `schedule` and `consumes` on one job.",
        "detail": "Exact message when both triggers are set: `job 'prep_prices' sets both schedule and consumes; use schedule (cron) OR consumes (assets), and put deadlines in meta.sla`.",
        "snippet": "{\n  \"name\": \"prep_prices\",\n  \"schedule\": \"0 6 * * 1-5\",\n  \"consumes\": [\"prices_eod\"]\n}",
        "src": [
          ["src/fi_job_contract/manifest.py", "msg = f\"job {self.name!r} sets both schedule and consumes; use schedule (cron) OR consumes (assets), and put deadlines in meta.sla\""],
          ["src/fi_job_contract/manifest.py", "if self.timeout_minutes is not None and self.timeout_minutes <= 0:"]
        ]
      }
    ],
    "asset_rules": [
      {
        "id": "asset_bare",
        "call": "parse_declared_asset(\"prices_eod\")",
        "output": "AssetRef(name=\"prices_eod\", uri=\"fi://datasets/prices_eod\")",
        "rule": "Bare names must match `^[a-z][a-z0-9_.-]{0,127}$` and expand under `fi://datasets/`.",
        "src": [
          ["src/fi_job_contract/assets.py", "ASSET_NAME_RE = re.compile(r\"^[a-z][a-z0-9_.-]{0,127}$\")"],
          ["src/fi_job_contract/assets.py", "return AssetRef(name=name, uri=f\"{ASSET_URI_SCHEME}://datasets/{name}\")"]
        ]
      },
      {
        "id": "asset_table",
        "call": "table_asset_uri(\"warehouse\", \"prices_eod\")",
        "output": "\"fi://table/warehouse/prices_eod\"",
        "rule": "Builds a validated table URI under `fi://table/<database>/<table>`.",
        "src": [
          ["src/fi_job_contract/assets.py", "def table_asset_uri(database: str, table: str) -> str:"]
        ]
      },
      {
        "id": "asset_model",
        "call": "model_asset_uri(\"taxable_sma\", \"targets\")",
        "output": "\"fi://trellis/taxable_sma/targets\"",
        "rule": "Builds a validated model output URI under `fi://trellis/<model>/<output>`.",
        "src": [
          ["src/fi_job_contract/assets.py", "def model_asset_uri(model_name: str, output_name: str) -> str:"]
        ]
      },
      {
        "id": "asset_reject",
        "call": "validate_asset_uri(\"fi://datasets/{date}\")",
        "output": "ValueError: asset URI 'fi://datasets/{date}' must not contain whitespace or template placeholders",
        "rule": "Template braces `{` and `}`, whitespace, and missing schemes are rejected.",
        "src": [
          ["src/fi_job_contract/assets.py", "if \"{\" in uri or \"}\" in uri or any(ch.isspace() for ch in uri):"],
          ["src/fi_job_contract/assets.py", "msg = f\"asset URI {uri!r} must not contain whitespace or template placeholders\""]
        ]
      }
    ]
  },
  "secrets": {
    "claims": [
      {
        "id": "fail_closed_rule",
        "text": "is_secret_var defaults to secret so an unclassified variable is over-protected as a Secret rather than leaked into a ConfigMap.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "Sensitive indicators always win, so a mistake over-protects a value instead of leaking it into a ConfigMap."],
          ["src/fi_job_contract/env_secrets.py", "def is_secret_var(var_name: str, *, key_path: str = \"\", extra_non_secret_vars: Collection[str] = ()) -> bool:"]
        ]
      },
      {
        "id": "extract_dedupe",
        "text": "extract_env_vars walks strings, mappings, lists, and tuples without resolving values and subtracts secret_vars from env_vars so a variable used in any secret context is classified only as a Secret.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "env_vars -= secret_vars"],
          ["src/fi_job_contract/env_secrets.py", "Returns `(env_vars, secret_vars)`; a variable referenced anywhere in a secret context is only a secret."]
        ]
      },
      {
        "id": "env_toml_strict",
        "text": "read_environment_section restricts each [environments.<name>] section to seven keys and leaves ${VAR} references unsubstituted until a framework opens a source or destination.",
        "src": [
          ["src/fi_job_contract/environments.py", "if unknown := sorted(set(section) - ENVIRONMENT_SECTION_KEYS):"],
          ["src/fi_job_contract/environments.py", "frameworks call `substitute_env_vars` lazily when a source or destination is opened, so unused credentials need not exist in a pod."]
        ]
      },
      {
        "id": "js_secret_mirror",
        "text": "The interactive secret rule trace mirrors is_secret_var and its four exact constant lists from env_secrets.py.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "SENSITIVE_INDICATORS: tuple[str, ...] = ("],
          ["src/fi_job_contract/env_secrets.py", "SAFE_NON_SECRET_VARS: frozenset[str] = frozenset("],
          ["src/fi_job_contract/env_secrets.py", "SAFE_NON_SECRET_SUFFIXES: tuple[str, ...] = ("],
          ["src/fi_job_contract/env_secrets.py", "SAFE_NON_SECRET_KEYS: frozenset[str] = frozenset("]
        ]
      }
    ],
    "constants": {
      "sensitive_indicators": ["SECRET", "PASSWORD", "PWD", "PASS", "TOKEN", "KEY", "WEBHOOK", "CONN", "DSN", "AUTH", "CREDENTIAL", "CERT", "PRIVATE", "SIGNING", "COOKIE", "SESSION", "BEARER"],
      "safe_vars": ["ETL_ENVIRONMENT", "TRELLIS_ENVIRONMENT", "FI_ENVIRONMENT", "ENVIRONMENT", "ENV", "LOG_LEVEL", "TZ", "TIMEZONE"],
      "safe_suffixes": ["_ENV", "_ENVIRONMENT", "_HOST", "_HOSTNAME", "_PORT", "_SCHEMA", "_DATABASE", "_DB_NAME", "_ROOT", "_DIR", "_PATH", "_PREFIX", "_BUCKET", "_CONTAINER", "_REGION", "_TIMEOUT", "_TIMEOUT_S", "_MAX_ROWS", "_WORKERS", "_CHANNEL", "_SENDER", "_RECIPIENTS", "_LOG_LEVEL"],
      "safe_keys": ["host", "port", "schema", "root", "snapshot_root", "timeout_s", "max_rows", "default_channel", "sender", "use_tls", "environment", "log_level"]
    },
    "presets": [
      {
        "id": "sec_pwd",
        "label": "WAREHOUSE_WRITE_PWD",
        "var_name": "WAREHOUSE_WRITE_PWD",
        "key_path": "sources.warehouse.write.password",
        "allowlisted": false,
        "expected_secret": true,
        "why": "Matches sensitive indicators `PWD` in the variable name and `PASSWORD` in `key_path`.",
        "src": [
          ["src/fi_job_contract/connections.py", "password = \"${WAREHOUSE_WRITE_PWD}\""],
          ["src/fi_job_contract/env_secrets.py", "if _has_sensitive_indicator(var_name) or _has_sensitive_indicator(key_path):"]
        ]
      },
      {
        "id": "sec_env",
        "label": "ETL_ENVIRONMENT",
        "var_name": "ETL_ENVIRONMENT",
        "key_path": "sources.warehouse.env",
        "allowlisted": false,
        "expected_secret": false,
        "why": "Carries no sensitive indicator, and `ETL_ENVIRONMENT` is listed in `SAFE_NON_SECRET_VARS`.",
        "src": [
          ["tests/fixtures/manifest_v2.json", "\"required_env_vars\": [\"ETL_ENVIRONMENT\"],"],
          ["src/fi_job_contract/env_secrets.py", "SAFE_NON_SECRET_VARS: frozenset[str] = frozenset({\"ETL_ENVIRONMENT\", \"TRELLIS_ENVIRONMENT\", \"FI_ENVIRONMENT\", \"ENVIRONMENT\", \"ENV\", \"LOG_LEVEL\", \"TZ\", \"TIMEZONE\"})"]
        ]
      },
      {
        "id": "sec_suffix",
        "label": "WAREHOUSE_HOST",
        "var_name": "WAREHOUSE_HOST",
        "key_path": "sources.warehouse.server",
        "allowlisted": false,
        "expected_secret": false,
        "why": "Carries no sensitive indicator and ends with `_HOST` from `SAFE_NON_SECRET_SUFFIXES`.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "\"_HOST\","],
          ["src/fi_job_contract/env_secrets.py", "if upper in SAFE_NON_SECRET_VARS or upper.endswith(SAFE_NON_SECRET_SUFFIXES):"]
        ],
        "made_up": "example env var name WAREHOUSE_HOST"
      },
      {
        "id": "sec_leaf",
        "label": "CUSTOM_ADDR at .host",
        "var_name": "CUSTOM_ADDR",
        "key_path": "sources.warehouse.host",
        "allowlisted": false,
        "expected_secret": false,
        "why": "Carries no sensitive indicator, and its leaf key `host` is in `SAFE_NON_SECRET_KEYS`.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "leaf = key_path.rsplit(\".\", 1)[-1].lower()"],
          ["src/fi_job_contract/env_secrets.py", "return leaf not in SAFE_NON_SECRET_KEYS"]
        ],
        "made_up": "example env var name CUSTOM_ADDR"
      },
      {
        "id": "sec_indicator_wins",
        "label": "API_KEY_HOST at .host",
        "var_name": "API_KEY_HOST",
        "key_path": "sources.api.host",
        "allowlisted": false,
        "expected_secret": true,
        "why": "Sensitive indicator `KEY` is checked before safe suffixes (`_HOST`) and safe leaf keys (`host`), so it stays a Secret.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "if _has_sensitive_indicator(var_name) or _has_sensitive_indicator(key_path):"],
          ["src/fi_job_contract/env_secrets.py", "\"TOKEN\", \"KEY\", \"WEBHOOK\","]
        ],
        "made_up": "example env var name API_KEY_HOST"
      },
      {
        "id": "sec_default",
        "label": "MY_CUSTOM_FLAG (unknown)",
        "var_name": "MY_CUSTOM_FLAG",
        "key_path": "sources.warehouse.flag",
        "allowlisted": false,
        "expected_secret": true,
        "why": "Matches no safe name, safe suffix, or safe leaf key, so `is_secret_var` fails closed as a Secret.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "return leaf not in SAFE_NON_SECRET_KEYS"]
        ],
        "made_up": "example env var name MY_CUSTOM_FLAG"
      },
      {
        "id": "sec_allowlist",
        "label": "MY_CUSTOM_FLAG allowlisted",
        "var_name": "MY_CUSTOM_FLAG",
        "key_path": "sources.warehouse.flag",
        "allowlisted": true,
        "expected_secret": false,
        "why": "Explicit `extra_non_secret_vars` is checked first and classifies it as a ConfigMap variable.",
        "src": [
          ["src/fi_job_contract/env_secrets.py", "if var_name in extra_non_secret_vars:"]
        ],
        "made_up": "example env var name MY_CUSTOM_FLAG"
      }
    ],
    "env_resolution": [
      {
        "id": "loc_1",
        "order": "1",
        "source": "Explicit argument",
        "detail": "`resolve_environments_location(explicit=...)` wins when non-empty after stripping whitespace.",
        "src": [
          ["src/fi_job_contract/environments.py", "if explicit is not None and explicit.strip():"]
        ]
      },
      {
        "id": "loc_2",
        "order": "2",
        "source": "`FI_ENVIRONMENTS`",
        "detail": "Checked before any framework-specific variable, and accepts a file path or `package:resource.toml`.",
        "src": [
          ["src/fi_job_contract/environments.py", "FI_ENVIRONMENTS_ENV = \"FI_ENVIRONMENTS\""],
          ["src/fi_job_contract/environments.py", "for name in (FI_ENVIRONMENTS_ENV, *env_var_names):"]
        ]
      },
      {
        "id": "loc_3",
        "order": "3",
        "source": "`env_var_names` fallback",
        "detail": "Framework variables such as `ETL_ENVIRONMENTS` or `TRELLIS_ENVIRONMENTS` are checked in caller order.",
        "src": [
          ["README.md", "then framework-specific variables such as `ETL_ENVIRONMENTS` or `TRELLIS_ENVIRONMENTS`."]
        ]
      },
      {
        "id": "loc_4",
        "order": "4",
        "source": "Strict section keys",
        "detail": "Only `snapshot_root`, `sources`, `destinations`, `alerting`, `data`, `provider`, and `providers` are allowed. Source/destination `kind` must match built-in kinds or `package.module:ClassName`.",
        "src": [
          ["src/fi_job_contract/environments.py", "SOURCE_KINDS: frozenset[str] = frozenset({\"mssql\", \"oracle\", \"file\", \"http\"})"],
          ["src/fi_job_contract/environments.py", "DESTINATION_KINDS: frozenset[str] = frozenset({\"mssql\", \"oracle\", \"file\", \"http\", \"mssql-table\"})"]
        ]
      }
    ]
  },
  "connections": {
    "claims": [
      {
        "id": "key_vault_creds_only",
        "text": "Key Vault holds only credentials such as ${WAREHOUSE_WRITE_PWD} rather than whole connection strings, while server, database, and TLS settings live in environments.toml.",
        "src": [
          ["src/fi_job_contract/connections.py", "Key Vault holds only credentials (`${WAREHOUSE_PWD}`), never a whole connection string; the server, database, and"]
        ]
      },
      {
        "id": "secure_defaults",
        "text": "build_mssql_connection_string defaults to Encrypt=yes and TrustServerCertificate=no, and emits no Driver key unless the caller supplies it in options.",
        "src": [
          ["src/fi_job_contract/connections.py", "encrypt: MssqlEncrypt = \"yes\","],
          ["src/fi_job_contract/connections.py", "trust_server_certificate: bool = False,"],
          ["src/fi_job_contract/connections.py", "The emitted string carries no `Driver` key; a framework that needs one passes it through `options`."]
        ]
      },
      {
        "id": "no_cred_inherit",
        "text": "A nested block such as write inherits server, database, port, encrypt, trust_server_certificate, and options from its parent, never auth, user, or password.",
        "src": [
          ["src/fi_job_contract/connections.py", "_INHERITED_KEYS: frozenset[str] = frozenset({\"server\", \"database\", \"port\", \"encrypt\", \"trust_server_certificate\", \"options\"})"],
          ["src/fi_job_contract/connections.py", "Credentials (`auth`, `user`, `password`) never inherit."]
        ]
      },
      {
        "id": "reserved_keys",
        "text": "Fourteen reserved ODBC option keys are blocked so options cannot override target, credential, TLS, or DSN settings.",
        "src": [
          ["src/fi_job_contract/connections.py", "_RESERVED_OPTION_KEYS: frozenset[str] = frozenset("],
          ["src/fi_job_contract/connections.py", "if key.lower() in _RESERVED_OPTION_KEYS:"]
        ]
      }
    ],
    "reserved_options": ["server", "address", "addr", "database", "uid", "pwd", "user", "password", "authentication", "trusted_connection", "encrypt", "trustservercertificate", "dsn", "filedsn"],
    "inherited_keys": ["server", "database", "port", "encrypt", "trust_server_certificate", "options"],
    "presets": [
      {
        "id": "conn_entra",
        "label": "Default Entra",
        "ok": true,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nserver = \"sql.contoso.com\"\ndatabase = \"warehouse\"",
        "output": "Server=sql.contoso.com;Database=warehouse;Authentication=ActiveDirectoryDefault;Encrypt=yes;TrustServerCertificate=no",
        "target": "sql.contoso.com, database warehouse",
        "note": "With no `user` or `password`, `auth` defaults to `entra` (`ActiveDirectoryDefault`) with `Encrypt=yes` and `TrustServerCertificate=no`.",
        "src": [
          ["src/fi_job_contract/connections.py", "\"entra\": \"ActiveDirectoryDefault\","],
          ["src/fi_job_contract/connections.py", "resolved = auth if auth is not None else (\"sql\" if has_credentials else \"entra\")"]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(f.resolve_mssql_connection_string({'kind': 'mssql', 'server': 'sql.contoso.com', 'database': 'warehouse'}))\""
      },
      {
        "id": "conn_msi",
        "label": "Managed identity",
        "ok": true,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nserver = \"sql.contoso.com\"\ndatabase = \"warehouse\"\nauth = \"entra_msi\"",
        "output": "Server=sql.contoso.com;Database=warehouse;Authentication=ActiveDirectoryMSI;Encrypt=yes;TrustServerCertificate=no",
        "target": "sql.contoso.com, database warehouse",
        "note": "Explicit `entra_msi` skips `ActiveDirectoryDefault`'s credential chain for pods and VMs with a managed identity.",
        "src": [
          ["src/fi_job_contract/connections.py", "\"entra_msi\": \"ActiveDirectoryMSI\","],
          ["README.md", "`entra_msi` (`ActiveDirectoryMSI`, pods and VMs with a managed identity)"]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(f.resolve_mssql_connection_string({'kind': 'mssql', 'server': 'sql.contoso.com', 'database': 'warehouse', 'auth': 'entra_msi'}))\""
      },
      {
        "id": "conn_vdi",
        "label": "Interactive VDI",
        "ok": true,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nserver = \"sql.contoso.com\"\ndatabase = \"warehouse\"\nauth = \"entra_interactive\"",
        "output": "Server=sql.contoso.com;Database=warehouse;Authentication=ActiveDirectoryInteractive;Encrypt=yes;TrustServerCertificate=no",
        "target": "sql.contoso.com, database warehouse",
        "note": "Explicit `entra_interactive` skips IMDS probes on desktops and Citrix VDIs. Like every Entra mode and `integrated`, it rejects `user` and `password`.",
        "src": [
          ["src/fi_job_contract/connections.py", "\"entra_interactive\": \"ActiveDirectoryInteractive\","],
          ["src/fi_job_contract/connections.py", "which on an Azure VM or Citrix VDI tries IMDS before the Azure CLI; an explicit mode skips the chain."]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(f.resolve_mssql_connection_string({'kind': 'mssql', 'server': 'sql.contoso.com', 'database': 'warehouse', 'auth': 'entra_interactive'}))\""
      },
      {
        "id": "conn_write_inherit",
        "label": "Write block + escaping",
        "ok": true,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nserver = \"sql.contoso.com\"\ndatabase = \"warehouse\"\n\n[environments.prod.sources.warehouse.write]\nuser = \"etl_writer\"\npassword = \"${WAREHOUSE_WRITE_PWD}\"  # substituted: s3cr3t;val}1",
        "output": "Server=sql.contoso.com;Database=warehouse;UID=etl_writer;PWD={s3cr3t;val}}1};Encrypt=yes;TrustServerCertificate=no",
        "target": "sql.contoso.com, database warehouse",
        "note": "The `write` block inherits `server`, `database`, and TLS settings from its parent, switches to `sql` auth, and ODBC-quotes `;` and `}` (`}` is doubled inside `{...}`). `describe_mssql_target` returns only the server and database.",
        "src": [
          ["src/fi_job_contract/connections.py", "if any(char in value for char in \";{}\") or value != value.strip():"],
          ["src/fi_job_contract/connections.py", "return \"{\" + value.replace(\"}\", \"}}\") + \"}\""],
          ["src/fi_job_contract/connections.py", "def describe_mssql_target(config_or_conn_str: Mapping[str, object] | str) -> str:"]
        ],
        "made_up": "example substituted password 's3cr3t;val}1' to show ODBC brace escaping"
      },
      {
        "id": "conn_blocked_opt",
        "label": "Blocked option override",
        "ok": false,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nserver = \"sql.contoso.com\"\ndatabase = \"warehouse\"\n[environments.prod.sources.warehouse.options]\nEncrypt = \"no\"",
        "output": "ValueError: MSSQL option 'Encrypt' would override the target, credentials, or TLS settings; use the structured field instead",
        "target": "sql.contoso.com, database warehouse",
        "note": "Case-insensitive check against `_RESERVED_OPTION_KEYS` blocks attempts to downgrade TLS or inject `UID`, `PWD`, `Server`, `DSN`, or `Authentication` via `options`.",
        "src": [
          ["src/fi_job_contract/connections.py", "msg = f\"MSSQL option {key!r} would override the target, credentials, or TLS settings; use the structured field instead\""]
        ]
      },
      {
        "id": "conn_mixed",
        "label": "Mixed legacy + structured",
        "ok": false,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nconnection_string = \"${WAREHOUSE_CONNECTION_STRING}\"\nserver = \"sql.contoso.com\"",
        "output": "ValueError: MSSQL config sets both connection_string and ['server']; use one form or the other",
        "target": "<unknown>, database <unknown>",
        "note": "A table may use legacy `connection_string` or structured keys, never both together. `describe_mssql_target` inspects `connection_string` whenever present as a string, so an unexpanded placeholder returns `<unknown>, database <unknown>`.",
        "src": [
          ["src/fi_job_contract/connections.py", "msg = f\"MSSQL config sets both connection_string and {structured}; use one form or the other\""],
          ["src/fi_job_contract/connections.py", "elif isinstance(raw := config_or_conn_str.get(_CONNECTION_STRING_KEY), str):"]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(f.describe_mssql_target({'kind': 'mssql', 'connection_string': '${WAREHOUSE_CONNECTION_STRING}', 'server': 'sql.contoso.com'}))\""
      },
      {
        "id": "conn_entra_user",
        "label": "Entra with user (rejected)",
        "ok": false,
        "toml": "[environments.prod.sources.warehouse]\nkind = \"mssql\"\nserver = \"sql.contoso.com\"\ndatabase = \"warehouse\"\nauth = \"entra_msi\"\nuser = \"etl_writer\"",
        "output": "ValueError: MSSQL auth 'entra_msi' does not take a user or password; remove them, or set auth = 'sql'",
        "target": "sql.contoso.com, database warehouse",
        "note": "Every Entra mode and `integrated` reject `user` and `password`. Mode `sql` requires both to be non-empty.",
        "src": [
          ["src/fi_job_contract/connections.py", "msg = f\"MSSQL auth {resolved!r} does not take a user or password; remove them, or set auth = 'sql'\""]
        ]
      }
    ]
  },
  "calendar_alerts": {
    "claims": [
      {
        "id": "sifma_good_friday",
        "text": "When Good Friday falls on the first Friday of April, SIFMA recommends a 12:00 PM ET early close rather than a full closure, so us_bond_early_closes includes that date and BusinessCalendar treats it as a business day.",
        "src": [
          ["src/fi_job_contract/calendar.py", "return good_friday.month == _APRIL and good_friday.day <= _FIRST_WEEK_LAST_DAY"],
          ["src/fi_job_contract/calendar.py", "if not _good_friday_is_nfp_day(good_friday):"]
        ]
      },
      {
        "id": "bond_extra_closures",
        "text": "The US bond calendar closes on Columbus Day and Veterans Day, observes Saturday holidays on Friday and Sunday holidays on Monday, and includes Dec 31 when next year's Jan 1 is a Saturday.",
        "src": [
          ["src/fi_job_contract/calendar.py", "_nth_weekday(year, 10, _MONDAY, 2),  # Columbus Day (bond market closed)"],
          ["src/fi_job_contract/calendar.py", "_observed(date(year, 11, 11)),  # Veterans Day (bond market closed)"],
          ["src/fi_job_contract/calendar.py", "# Next year's New Year's Day falls on Dec 31 of `year` when Jan 1 is a Saturday."]
        ]
      },
      {
        "id": "alerts_pure",
        "text": "Alert formatters return Slack Block Kit dicts, plain text, and escaped HTML with zero network dependencies, and DigestSummary provides a positive morning check so silence is never treated as success.",
        "src": [
          ["src/fi_job_contract/alerts.py", "Positive morning digest so silence is never the success signal."],
          ["src/fi_job_contract/alerts.py", "def format_email_html(alert: AlertPayload) -> str:"]
        ]
      }
    ],
    "years": [
      {
        "id": "y2023",
        "year": 2023,
        "count": 11,
        "good_friday": "2023-04-07",
        "good_friday_status": "Early close (12:00 PM ET, business day)",
        "early_closes": ["2023-04-07"],
        "holidays": ["2023-01-02", "2023-01-16", "2023-02-20", "2023-05-29", "2023-06-19", "2023-07-04", "2023-09-04", "2023-10-09", "2023-11-10", "2023-11-23", "2023-12-25"],
        "note": "Good Friday (`2023-04-07`) is the first Friday of April (NFP release), so it appears in `us_bond_early_closes(2023)` and not `us_bond_holidays(2023)`. New Year's Day (Sun) is observed on Monday `2023-01-02`, and Veterans Day (Sat) is observed on Friday `2023-11-10`.",
        "src": [
          ["src/fi_job_contract/calendar.py", "which this calendar takes to be the first Friday of April (2023-04-07, 2026-04-03)."]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(sorted(d.isoformat() for d in f.us_bond_holidays(2023)), sorted(d.isoformat() for d in f.us_bond_early_closes(2023)))\""
      },
      {
        "id": "y2025",
        "year": 2025,
        "count": 12,
        "good_friday": "2025-04-18",
        "good_friday_status": "Full holiday closure",
        "early_closes": [],
        "holidays": ["2025-01-01", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26", "2025-06-19", "2025-07-04", "2025-09-01", "2025-10-13", "2025-11-11", "2025-11-27", "2025-12-25"],
        "note": "Good Friday (`2025-04-18`) is not in the first week of April, so it is a full closure. `previous_business_day(2025-04-21)` skips the holiday and returns `2025-04-17`.",
        "src": [
          ["src/fi_job_contract/calendar.py", "def us_bond_holidays(year: int) -> frozenset[date]:"]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(sorted(d.isoformat() for d in f.us_bond_holidays(2025)), sorted(d.isoformat() for d in f.us_bond_early_closes(2025)))\""
      },
      {
        "id": "y2026",
        "year": 2026,
        "count": 11,
        "good_friday": "2026-04-03",
        "good_friday_status": "Early close (12:00 PM ET, business day)",
        "early_closes": ["2026-04-03"],
        "holidays": ["2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26", "2026-12-25"],
        "note": "Good Friday (`2026-04-03`) is the first Friday of April, so `is_business_day(2026-04-03)` is `True` and `previous_business_day(2026-04-06)` returns `2026-04-03`. Independence Day (Sat) is observed Friday `2026-07-03`.",
        "src": [
          ["src/fi_job_contract/calendar.py", "which this calendar takes to be the first Friday of April (2023-04-07, 2026-04-03)."]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(sorted(d.isoformat() for d in f.us_bond_holidays(2026)), sorted(d.isoformat() for d in f.us_bond_early_closes(2026)))\""
      },
      {
        "id": "y2027",
        "year": 2027,
        "count": 13,
        "good_friday": "2027-03-26",
        "good_friday_status": "Full holiday closure",
        "early_closes": [],
        "holidays": ["2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-10-11", "2027-11-11", "2027-11-25", "2027-12-24", "2027-12-31"],
        "note": "Has 13 observed closures because Good Friday falls in March (`2027-03-26`), Christmas (Sat) shifts to `2027-12-24`, and `2028-01-01` (Sat) adds observed New Year's Day on Friday `2027-12-31`.",
        "src": [
          ["src/fi_job_contract/calendar.py", "next_nyd = _observed(date(year + 1, 1, 1))"]
        ],
        "ran": "uv run python -c \"import fi_job_contract as f; print(sorted(d.isoformat() for d in f.us_bond_holidays(2027)), sorted(d.isoformat() for d in f.us_bond_early_closes(2027)))\""
      }
    ],
    "alert_views": [
      {
        "id": "fmt_slack",
        "label": "Slack Block Kit",
        "fn": "format_slack_payload(alert)",
        "note": "Returns a `text` fallback, Block Kit `blocks` (header capped at 150 chars, up to 10 fields, blast radius, runbook, recovery command), and `metadata.event_type = \"fi_job_alert\"`.",
        "output": "{\n  \"text\": \"[WARNING] prep_prices [prod] \u2014 not_ready: vendor prices for 2026-12-04 not yet landed\",\n  \"blocks\": [\n    {\n      \"type\": \"header\",\n      \"text\": {\n        \"type\": \"plain_text\",\n        \"text\": \"[WARNING] prep_prices [prod] \u2014 not_ready\"\n      }\n    },\n    {\n      \"type\": \"section\",\n      \"text\": {\n        \"type\": \"mrkdwn\",\n        \"text\": \"vendor prices for 2026-12-04 not yet landed\"\n      }\n    },\n    {\n      \"type\": \"section\",\n      \"fields\": [\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*Run ID:*\\n`0193a5c2-0000-7000-8000-000000000001`\"\n        },\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*Partition:*\\n`2026-12-04`\"\n        },\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*Tier:*\\n`critical`\"\n        },\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*Exit / Category:*\\n`3` (`not_ready`)\"\n        },\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*Retry Safe:*\\n`True`\"\n        },\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*Owner:*\\nContoso Fixed Income (`alice`)\"\n        },\n        {\n          \"type\": \"mrkdwn\",\n          \"text\": \"*SLA:*\\n`06:45:00 America/New_York`\"\n        }\n      ]\n    },\n    {\n      \"type\": \"section\",\n      \"text\": {\n        \"type\": \"mrkdwn\",\n        \"text\": \"*Blast Radius:* `prices_eod`\"\n      }\n    },\n    {\n      \"type\": \"section\",\n      \"text\": {\n        \"type\": \"mrkdwn\",\n        \"text\": \"*Impact:* Morning pricing delayed.\\n*Runbook:*\\n1. Inspect snapshot.\"\n      }\n    },\n    {\n      \"type\": \"section\",\n      \"text\": {\n        \"type\": \"mrkdwn\",\n        \"text\": \"*Recovery:*\\n`etl run prep_prices --as-of 2026-12-04 --publish`\"\n      }\n    }\n  ],\n  \"metadata\": {\n    \"event_type\": \"fi_job_alert\",\n    \"event_payload\": {\n      \"job\": \"prep_prices\",\n      \"run_id\": \"0193a5c2-0000-7000-8000-000000000001\",\n      \"partition\": \"2026-12-04\",\n      \"severity\": \"warning\",\n      \"event\": \"not_ready\",\n      \"exit_code\": 3,\n      \"category\": \"not_ready\",\n      \"summary\": \"vendor prices for 2026-12-04 not yet landed\",\n      \"retry_safe\": true,\n      \"tier\": \"critical\",\n      \"environment\": \"prod\",\n      \"owner\": {\n        \"team\": \"Contoso Fixed Income\",\n        \"primary\": \"alice\",\n        \"backup\": null,\n        \"slack\": \"#contoso-alerts\",\n        \"email\": []\n      },\n      \"sla\": {\n        \"deadline\": \"06:45:00\",\n        \"timezone\": \"America/New_York\",\n        \"warn_before_minutes\": 15\n      },\n      \"runbook\": {\n        \"impact\": \"Morning pricing delayed.\",\n        \"upstream\": \"\",\n        \"steps\": [\n          \"Inspect snapshot.\"\n        ],\n        \"url\": null\n      },\n      \"blast_radius\": [\n        \"prices_eod\"\n      ],\n      \"recover_cmd\": \"etl run prep_prices --as-of 2026-12-04 --publish\",\n      \"reasons\": [],\n      \"error\": null,\n      \"at\": \"2026-12-04T06:15:00+00:00\"\n    }\n  }\n}",
        "src": [
          ["src/fi_job_contract/alerts.py", "def format_slack_payload(alert: AlertPayload) -> dict[str, object]:"],
          ["src/fi_job_contract/alerts.py", "return {\"text\": f\"{header}: {alert.summary}\", \"blocks\": blocks, \"metadata\": {\"event_type\": \"fi_job_alert\", \"event_payload\": alert.to_dict()}}"]
        ],
        "ran": "uv run python -c \"import json; from datetime import datetime, timezone; from pathlib import Path; import fi_job_contract as f; m = f.load_manifest(Path('tests/fixtures/manifest_v2.json').read_text()); s = f.parse_termination_status(Path('tests/fixtures/termination_status_v1.json').read_text()); j = m.jobs[0]; a = f.AlertPayload.from_meta(job=j.name, run_id=s.run_id, severity='warning', event='not_ready', exit_code=s.exit_code, summary=s.summary, retry_safe=j.retry_safe, at=datetime(2026, 12, 4, 6, 15, tzinfo=timezone.utc), meta=j.meta, partition=s.partition, recover_cmd='etl run prep_prices --as-of 2026-12-04 --publish', environment=m.environment, category=s.outcome); print(json.dumps(f.format_slack_payload(a), indent=2, ensure_ascii=False))\"",
        "made_up": "alert inputs severity='warning', recover_cmd='etl run prep_prices --as-of 2026-12-04 --publish', and timestamp '2026-12-04T06:15:00+00:00'"
      },
      {
        "id": "fmt_email_text",
        "label": "Email text",
        "fn": "format_email_text(alert)",
        "note": "Plain-text summary with severity tag, run metadata, owner label, SLA deadline, blast radius, runbook steps, and recovery command.",
        "output": "[WARNING] prep_prices (prod) \u2014 not_ready\nSummary: vendor prices for 2026-12-04 not yet landed\nRun ID: 0193a5c2-0000-7000-8000-000000000001 | Partition: 2026-12-04 | Exit: 3 | Category: not_ready\nTier: critical | Retry safe: True\nOwner: Contoso Fixed Income (alice)\nSLA: 06:45:00 America/New_York\nBlast radius: prices_eod\nImpact: Morning pricing delayed.\nSteps:\n  1. Inspect snapshot.\nRecovery: etl run prep_prices --as-of 2026-12-04 --publish",
        "src": [
          ["src/fi_job_contract/alerts.py", "def format_email_text(alert: AlertPayload) -> str:"]
        ],
        "ran": "uv run python -c \"from datetime import datetime, timezone; from pathlib import Path; import fi_job_contract as f; m = f.load_manifest(Path('tests/fixtures/manifest_v2.json').read_text()); s = f.parse_termination_status(Path('tests/fixtures/termination_status_v1.json').read_text()); j = m.jobs[0]; a = f.AlertPayload.from_meta(job=j.name, run_id=s.run_id, severity='warning', event='not_ready', exit_code=s.exit_code, summary=s.summary, retry_safe=j.retry_safe, at=datetime(2026, 12, 4, 6, 15, tzinfo=timezone.utc), meta=j.meta, partition=s.partition, recover_cmd='etl run prep_prices --as-of 2026-12-04 --publish', environment=m.environment, category=s.outcome); print(f.format_email_text(a), end='')\"",
        "made_up": "alert inputs severity='warning', recover_cmd='etl run prep_prices --as-of 2026-12-04 --publish', and timestamp '2026-12-04T06:15:00+00:00'"
      },
      {
        "id": "fmt_email_html",
        "label": "Email HTML",
        "fn": "format_email_html(alert)",
        "note": "Escapes every interpolated value through `html.escape` before building the heading, summary paragraph, and key-value table.",
        "output": "<html><body><h3>[WARNING] prep_prices</h3><p>vendor prices for 2026-12-04 not yet landed</p><table><tr><td><b>Job</b></td><td>prep_prices</td></tr><tr><td><b>Event</b></td><td>not_ready</td></tr><tr><td><b>Run ID</b></td><td>0193a5c2-0000-7000-8000-000000000001</td></tr><tr><td><b>Partition</b></td><td>2026-12-04</td></tr><tr><td><b>Exit / Category</b></td><td>3 (not_ready)</td></tr><tr><td><b>Tier / Retry safe</b></td><td>critical / True</td></tr><tr><td><b>Owner</b></td><td>Contoso Fixed Income (alice)</td></tr><tr><td><b>Recovery</b></td><td><code>etl run prep_prices --as-of 2026-12-04 --publish</code></td></tr></table></body></html>",
        "src": [
          ["src/fi_job_contract/alerts.py", "def format_email_html(alert: AlertPayload) -> str:"],
          ["src/fi_job_contract/alerts.py", "esc = html.escape"]
        ],
        "ran": "uv run python -c \"from datetime import datetime, timezone; from pathlib import Path; import fi_job_contract as f; m = f.load_manifest(Path('tests/fixtures/manifest_v2.json').read_text()); s = f.parse_termination_status(Path('tests/fixtures/termination_status_v1.json').read_text()); j = m.jobs[0]; a = f.AlertPayload.from_meta(job=j.name, run_id=s.run_id, severity='warning', event='not_ready', exit_code=s.exit_code, summary=s.summary, retry_safe=j.retry_safe, at=datetime(2026, 12, 4, 6, 15, tzinfo=timezone.utc), meta=j.meta, partition=s.partition, recover_cmd='etl run prep_prices --as-of 2026-12-04 --publish', environment=m.environment, category=s.outcome); print(f.format_email_html(a))\"",
        "made_up": "alert inputs severity='warning', recover_cmd='etl run prep_prices --as-of 2026-12-04 --publish', and timestamp '2026-12-04T06:15:00+00:00'"
      },
      {
        "id": "fmt_digest_green",
        "label": "Morning digest (GREEN)",
        "fn": "format_morning_digest(digest)",
        "note": "Positive signal emitted when `failed_jobs` and `late_jobs` are both empty. Pairs with `missing_sla_jobs(expected, succeeded)`.",
        "output": "{\n  \"text\": \"[GREEN] Morning Digest [prod] (2026-12-04): 12/12 jobs published\",\n  \"blocks\": [\n    {\n      \"type\": \"section\",\n      \"text\": {\n        \"type\": \"mrkdwn\",\n        \"text\": \"[GREEN] Morning Digest [prod] (2026-12-04): 12/12 jobs published\"\n      }\n    }\n  ]\n}",
        "src": [
          ["src/fi_job_contract/alerts.py", "status = \"GREEN\" if not digest.failed_jobs and not digest.late_jobs else \"ATTENTION\""],
          ["src/fi_job_contract/alerts.py", "def missing_sla_jobs(expected: Sequence[str], succeeded: set[str]) -> tuple[str, ...]:"]
        ],
        "made_up": "illustrative morning digest job counts (12/12 and 10/12)"
      },
      {
        "id": "fmt_digest_attn",
        "label": "Morning digest (ATTENTION)",
        "fn": "format_morning_digest(digest)",
        "note": "Switches to `ATTENTION` whenever any job is in `failed_jobs` or `late_jobs`, listing each group as inline code.",
        "output": "{\n  \"text\": \"[ATTENTION] Morning Digest [prod] (2026-12-04): 10/12 jobs published\",\n  \"blocks\": [\n    {\n      \"type\": \"section\",\n      \"text\": {\n        \"type\": \"mrkdwn\",\n        \"text\": \"[ATTENTION] Morning Digest [prod] (2026-12-04): 10/12 jobs published\\nFailed: `prep_prices`\\nLate / pending: `taxable_sma`\"\n      }\n    }\n  ]\n}",
        "src": [
          ["src/fi_job_contract/alerts.py", "if digest.failed_jobs:"],
          ["src/fi_job_contract/alerts.py", "if digest.late_jobs:"]
        ],
        "made_up": "illustrative morning digest job counts (12/12 and 10/12)"
      }
    ]
  },
  "checks": {
    "claims": [
      {
        "id": "golden_policy",
        "text": "Golden JSON fixtures in tests/fixtures/ pin the v1 termination status and v2 manifest wire formats and change only alongside a schema_version bump.",
        "src": [
          ["AGENTS.md", "`tests/fixtures/*.json` are wire-format contracts. Change them only alongside a `schema_version` bump."]
        ]
      }
    ],
    "rows": [
      {
        "id": "chk_fixtures",
        "check": "Golden fixtures (`test_compat.py`)",
        "runs_on": "`tests/fixtures/termination_status_v1.json` and `manifest_v2.json`",
        "proves": "v1 status and v2 manifest payloads round-trip cleanly, unknown additive keys are ignored, open vocabularies are accepted, unknown phases downgrade `side_effects`, and unknown versions are rejected.",
        "leaves": "Does not run real downstream framework writers (`etl-framework` or `trellis`).",
        "src": [
          ["tests/test_compat.py", "def test_golden_termination_status_v1_parses() -> None:"],
          ["tests/test_compat.py", "def test_golden_manifest_v2_round_trips() -> None:"]
        ]
      },
      {
        "id": "chk_import_linter",
        "check": "`uv run lint-imports`",
        "runs_on": "All 12 Python files in `src/fi_job_contract/`",
        "proves": "None of the 8 wire-layer modules import `classification`, `calendar`, or `alerts` (19 internal dependencies analyzed, 1 contract kept).",
        "leaves": "Does not check third-party imports inside external consumer repositories.",
        "src": [
          ["pyproject.toml", "name = \"Wire layer must not import orchestrator helpers\""],
          ["AGENTS.md", "uv run lint-imports"]
        ],
        "ran": "uv run lint-imports"
      },
      {
        "id": "chk_pytest",
        "check": "`uv run pytest`",
        "runs_on": "All 10 unit test modules (253 tests, randomized order via `pytest-randomly`, warnings as errors)",
        "proves": "Deterministic behavior across exit codes, termination-log truncation, manifest parsing, secret classification, `environments.toml`, MSSQL quoting, pod classification, bond calendar, and alert formatters.",
        "leaves": "Tests marked `integration` are excluded by default (`-m 'not integration'`), and no live SQL Server or cluster is queried.",
        "src": [
          ["pyproject.toml", "addopts = \"-ra --strict-markers --strict-config --import-mode=importlib -m 'not integration'\""],
          ["pyproject.toml", "filterwarnings = [ \"error\", # Treat warnings as errors. ]"]
        ],
        "ran": "uv run pytest -q"
      },
      {
        "id": "chk_ty",
        "check": "`uv run ty check`",
        "runs_on": "All typed Python modules with `all = \"error\"`, strict generic narrowing, and strict equality semantics",
        "proves": "No `Any` leaks through JSON/TOML parsers, every type annotation holds, and blanket `type: ignore` comments are rejected.",
        "leaves": "Runtime inputs from external JSON or TOML files still rely on the explicit validator functions.",
        "src": [
          ["pyproject.toml", "all = \"error\"  # Every rule is an error, including those ty leaves off by default."],
          ["pyproject.toml", "respect-type-ignore-comments = false"]
        ],
        "ran": "uv run ty check"
      },
      {
        "id": "chk_ruff",
        "check": "`uv run pre-commit run --all-files`",
        "runs_on": "Repository files (`ruff-check --fix`, `ruff-format`, `uv-lock`, `ty`, YAML/TOML/key hooks)",
        "proves": "Ruff `select = [\"ALL\"]` lint rules (with documented ignores), consistent formatting, synced `uv.lock`, valid TOML/YAML, and no private keys.",
        "leaves": "Does not run `lint-imports` or `pytest`, which run as separate commands.",
        "src": [
          [".pre-commit-config.yaml", "- id: ruff-check"],
          [".pre-commit-config.yaml", "- id: uv-lock"],
          [".pre-commit-config.yaml", "- id: ty"],
          ["pyproject.toml", "select = [\"ALL\"]"]
        ]
      }
    ]
  }
};
