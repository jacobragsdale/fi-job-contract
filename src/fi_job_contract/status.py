"""Structured phase-written termination status for Kubernetes `/dev/termination-log` (or `JOB_STATUS_PATH`).

Writing at each phase (`started` -> `loaded` -> `publishing` -> `done`) makes `side_effects` known even if the
container is terminated mid-run by OOMKill, SIGKILL, or SIGTERM. `/dev/termination-log` is a bind mount, so updates
truncate and emit the full JSON payload in a single `os.write()` instead of temp-file rename.

Versioning is readers-first: additive fields, new frameworks, and new phases are accepted by existing readers
(unknown keys are ignored; an unknown phase downgrades `side_effects="none"` to `"unknown"`). A breaking shape change
bumps `schema_version`, and readers must ship support for it before any writer emits it.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from fi_job_contract.exit_codes import EXIT_CODE_TO_OUTCOME, EXIT_ERROR, KNOWN_PHASES, OUTCOME_TO_EXIT_CODE, Framework, Outcome, Phase, SideEffects

STATUS_SCHEMA_VERSION = 1
SUPPORTED_STATUS_VERSIONS: frozenset[int] = frozenset({1})
TERMINATION_LOG_ENV = "JOB_STATUS_PATH"
DEFAULT_TERMINATION_LOG_PATH = Path("/dev/termination-log")
MAX_TERMINATION_BYTES = 2048
"""Half of Kubernetes's 4096-byte per-container cap, leaving safe headroom for pod-wide aggregation."""

_VALID_SIDE_EFFECTS: frozenset[str] = frozenset({"none", "partial", "committed", "unknown"})


@dataclass(frozen=True)
class TerminationStatus:
    """Machine-readable status payload written to `/dev/termination-log` across execution phases."""

    framework: Framework
    job: str
    phase: Phase
    side_effects: SideEffects
    outcome: Outcome | None = None
    exit_code: int | None = None
    run_id: str | None = None
    partition: str | None = None
    summary: str = ""
    recover_cmd: str | None = None
    schema_version: int = STATUS_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version not in SUPPORTED_STATUS_VERSIONS:
            msg = f"unsupported TerminationStatus schema_version {self.schema_version!r}"
            raise ValueError(msg)
        for field_name, value in (("framework", self.framework), ("job", self.job), ("phase", self.phase)):
            if not value.strip():
                msg = f"TerminationStatus.{field_name} must not be empty"
                raise ValueError(msg)
        if self.phase == "done":
            if self.outcome is None or self.exit_code is None:
                msg = "phase='done' requires both outcome and exit_code"
                raise ValueError(msg)
            expected = OUTCOME_TO_EXIT_CODE[self.outcome]
            if self.exit_code != expected:
                msg = f"outcome {self.outcome!r} expects exit_code={expected}, got {self.exit_code}"
                raise ValueError(msg)
        elif self.outcome is not None and self.exit_code is not None and OUTCOME_TO_EXIT_CODE[self.outcome] != self.exit_code:
            msg = f"outcome {self.outcome!r} disagrees with exit_code={self.exit_code}"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "framework": self.framework,
            "job": self.job,
            "run_id": self.run_id,
            "partition": self.partition,
            "phase": self.phase,
            "outcome": self.outcome,
            "exit_code": self.exit_code,
            "side_effects": self.side_effects,
            "summary": self.summary,
            "recover_cmd": self.recover_cmd,
        }

    def to_json(self, *, max_bytes: int = MAX_TERMINATION_BYTES) -> str:
        """Serialize to compact UTF-8 JSON, truncating `summary` so the encoded payload fits within `max_bytes`."""
        payload = self.to_dict()
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) <= max_bytes:
            return encoded.decode("utf-8")
        lo, hi = 0, len(self.summary)
        best = ""
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = f"{self.summary[:mid]}..." if mid > 0 else ""
            payload["summary"] = candidate
            trial = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if len(trial) <= max_bytes:
                best = candidate
                lo = mid + 1
            else:
                hi = mid - 1
        payload["summary"] = best
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def resolve_status_path(path: Path | None = None) -> Path | None:
    """Resolve the target status path from explicit `path`, `JOB_STATUS_PATH`, or `/dev/termination-log` if present."""
    if path is not None:
        return path
    configured = os.environ.get(TERMINATION_LOG_ENV)
    if configured is not None:
        stripped = configured.strip()
        return Path(stripped) if stripped else None
    if DEFAULT_TERMINATION_LOG_PATH.exists():
        return DEFAULT_TERMINATION_LOG_PATH
    return None


def write_status(status: TerminationStatus, *, path: Path | None = None) -> bool:
    """Write `status` atomically in one `os.write()` call after truncating. Returns False if no target is writable."""
    target = resolve_status_path(path)
    if target is None:
        return False
    encoded = (status.to_json() + "\n").encode("utf-8")
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    except OSError:
        return False
    try:
        written = os.write(fd, encoded)
    except OSError:
        return False
    finally:
        os.close(fd)
    return written == len(encoded)


@dataclass(eq=False)
class TerminationTracker:
    """Writes one `run`, `publish`, or `resume` invocation's status at each phase: `started` -> `loaded` -> `publishing` -> `done`.

    `side_effects` only moves forward: once `mark_publishing()` sets it to `"unknown"`, `fail()` can never report
    `"none"`, so a classifier never auto-retries a job that may have written. `run_id` and `recover_cmd` persist
    across phases, so the final payload keeps them even when `fail()` is called from a generic error handler.
    """

    framework: Framework
    job: str
    partition: str | None = None
    run_id: str | None = None
    recover_cmd: str | None = None
    path: Path | None = None
    """Where to write; None resolves `JOB_STATUS_PATH`, then `/dev/termination-log`, as `write_status` does."""
    side_effects: SideEffects = "none"
    status: TerminationStatus | None = field(default=None, init=False)
    """The last payload emitted."""

    def start(self) -> TerminationStatus:
        return self._emit("started")

    def mark_loaded(self, run_id: str | None = None) -> TerminationStatus:
        if run_id is not None:
            self.run_id = run_id
        return self._emit("loaded")

    def mark_publishing(self) -> TerminationStatus:
        if self.side_effects == "none":
            self.side_effects = "unknown"
        return self._emit("publishing")

    def finish(self, outcome: Outcome = "ok", *, side_effects: SideEffects | None = None, summary: str = "", recover_cmd: str | None = None) -> TerminationStatus:
        """Write `phase="done"`. `side_effects` defaults to what the tracker knows; pass `"committed"` after a publish."""
        if side_effects is not None:
            self.side_effects = side_effects
        return self._done(outcome, summary=summary, recover_cmd=recover_cmd)

    def fail(self, exit_code: int = EXIT_ERROR, *, side_effects: SideEffects | None = None, summary: str = "", recover_cmd: str | None = None) -> TerminationStatus:
        """Write `phase="done"` for a failure. A `side_effects="none"` claim never downgrades what publishing set."""
        if side_effects is not None and side_effects != "none":
            self.side_effects = side_effects
        return self._done(EXIT_CODE_TO_OUTCOME[exit_code], summary=summary, recover_cmd=recover_cmd)

    def _done(self, outcome: Outcome, *, summary: str, recover_cmd: str | None) -> TerminationStatus:
        if recover_cmd is not None:
            self.recover_cmd = recover_cmd
        return self._emit("done", outcome=outcome, summary=summary)

    def _emit(self, phase: Phase, *, outcome: Outcome | None = None, summary: str = "") -> TerminationStatus:
        self.status = TerminationStatus(
            framework=self.framework,
            job=self.job,
            phase=phase,
            side_effects=self.side_effects,
            outcome=outcome,
            exit_code=None if outcome is None else OUTCOME_TO_EXIT_CODE[outcome],
            run_id=self.run_id,
            partition=self.partition,
            summary=summary,
            recover_cmd=self.recover_cmd,
        )
        write_status(self.status, path=self.path)
        return self.status


def parse_termination_status(raw: str | None) -> TerminationStatus | None:
    """Parse and validate a termination log string. Returns None on empty, torn, or unsupported payloads.

    `schema_version` is checked strictly; unknown extra keys are ignored. A phase outside `KNOWN_PHASES` is accepted,
    but `side_effects="none"` is coerced to `"unknown"` so classifiers never auto-retry on an unrecognized phase.
    """
    if raw is None or not raw.strip():
        return None
    try:
        parsed: object = json.loads(raw)
        return _parse_status_object(parsed)
    except json.JSONDecodeError, TypeError, ValueError:
        return None


def _parse_status_object(parsed: object) -> TerminationStatus:
    if not isinstance(parsed, dict):
        msg = "termination status must be a JSON object"
        raise TypeError(msg)
    data = cast("dict[object, object]", parsed)
    schema_version = _require_int(data.get("schema_version"))
    framework = _require_non_empty_str(data.get("framework"))
    job = _require_non_empty_str(data.get("job"))
    phase = _require_non_empty_str(data.get("phase"))
    side_effects = cast("SideEffects", _require_in(data.get("side_effects"), _VALID_SIDE_EFFECTS))
    if phase not in KNOWN_PHASES and side_effects == "none":
        side_effects = "unknown"
    raw_outcome = data.get("outcome")
    outcome = cast("Outcome", _require_in(raw_outcome, frozenset(OUTCOME_TO_EXIT_CODE))) if raw_outcome is not None else None
    raw_exit_code = data.get("exit_code")
    exit_code: int | None = None
    if raw_exit_code is not None:
        exit_code = _require_int(raw_exit_code)
        if exit_code not in EXIT_CODE_TO_OUTCOME:
            msg = f"unknown exit_code {exit_code}"
            raise ValueError(msg)
    summary_val = data.get("summary", "")
    if not isinstance(summary_val, str):
        msg = "summary must be a string"
        raise TypeError(msg)
    return TerminationStatus(
        schema_version=schema_version,
        framework=framework,
        job=job,
        run_id=_require_optional_str(data.get("run_id")),
        partition=_require_optional_str(data.get("partition")),
        phase=phase,
        outcome=outcome,
        exit_code=exit_code,
        side_effects=side_effects,
        summary=summary_val,
        recover_cmd=_require_optional_str(data.get("recover_cmd")),
    )


def _require_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = "expected int"
        raise TypeError(msg)
    return value


def _require_in(value: object, allowed: frozenset[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        msg = f"unexpected value {value!r}"
        raise ValueError(msg)
    return value


def _require_non_empty_str(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        msg = "expected non-empty string"
        raise ValueError(msg)
    return value


def _require_optional_str(value: object) -> str | None:
    if value is None or isinstance(value, str):
        return value
    msg = "expected str or None"
    raise TypeError(msg)
