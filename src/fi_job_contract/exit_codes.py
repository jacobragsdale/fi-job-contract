"""Unified exit codes, execution phases, and side-effect vocabulary shared across job frameworks and orchestrators."""

from enum import IntEnum
from typing import Literal

type Framework = str
"""Open, non-empty framework name (e.g. `job-framework`, `trellis`, or the legacy `etl-framework`). New frameworks never break older readers."""
type Phase = str
"""Open, non-empty phase name. Readers treat phases outside `KNOWN_PHASES` conservatively (side effects unknown)."""
type SideEffects = Literal["none", "partial", "committed", "unknown"]
type Outcome = Literal["ok", "error", "usage", "not_ready", "unavailable", "invalid_data", "partial_publish", "partial_rejected"]


class ExitCode(IntEnum):
    """Unified POSIX exit codes shared by job-framework, trellis, and orchestrators."""

    OK = 0
    ERROR = 1
    USAGE = 2
    NOT_READY = 3
    UNAVAILABLE = 4
    INVALID_DATA = 5
    PARTIAL_PUBLISH = 6
    PARTIAL_REJECTED = 7


EXIT_OK: int = int(ExitCode.OK)
EXIT_ERROR: int = int(ExitCode.ERROR)
EXIT_USAGE: int = int(ExitCode.USAGE)
EXIT_NOT_READY: int = int(ExitCode.NOT_READY)
EXIT_UNAVAILABLE: int = int(ExitCode.UNAVAILABLE)
EXIT_INVALID_DATA: int = int(ExitCode.INVALID_DATA)
EXIT_PARTIAL_PUBLISH: int = int(ExitCode.PARTIAL_PUBLISH)
EXIT_PARTIAL_REJECTED: int = int(ExitCode.PARTIAL_REJECTED)

OUTCOME_TO_EXIT_CODE: dict[Outcome, int] = {
    "ok": EXIT_OK,
    "error": EXIT_ERROR,
    "usage": EXIT_USAGE,
    "not_ready": EXIT_NOT_READY,
    "unavailable": EXIT_UNAVAILABLE,
    "invalid_data": EXIT_INVALID_DATA,
    "partial_publish": EXIT_PARTIAL_PUBLISH,
    "partial_rejected": EXIT_PARTIAL_REJECTED,
}

EXIT_CODE_TO_OUTCOME: dict[int, Outcome] = {code: outcome for outcome, code in OUTCOME_TO_EXIT_CODE.items()}

KNOWN_PHASES: frozenset[str] = frozenset({"started", "loaded", "publishing", "done"})

SOFT_OUTCOMES: frozenset[Outcome] = frozenset({"not_ready", "unavailable", "partial_rejected"})
"""Outcomes that trigger reschedule, retry, or warn-succeed ONLY when confirmed by a valid TerminationStatus payload."""
