"""Operational metadata (owner, SLA, runbook, tier) shared by manifests, alerts, and framework job definitions."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

type Tier = Literal["critical", "standard", "best_effort"]

VALID_TIERS: frozenset[str] = frozenset({"critical", "standard", "best_effort"})

_MONTHS = frozenset({"JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"})
_WEEKDAYS = frozenset({"SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"})
_CRON_FIELDS: tuple[tuple[str, int, int, frozenset[str]], ...] = (
    ("minute", 0, 59, frozenset()),
    ("hour", 0, 23, frozenset()),
    ("day of month", 1, 31, frozenset()),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _WEEKDAYS),
)
_CRON_SEPARATORS = re.compile(r"[,/-]")


def validate_cron(expression: str) -> None:
    """Raise `ValueError` unless `expression` is a standard 5-field cron (minute hour day-of-month month day-of-week).

    Each field is `*`, numbers in range, or `JAN`-`DEC` / `SUN`-`SAT` names, combined with `,` lists, `-` ranges, and
    `/` steps. Six-field (seconds) and `@daily`-style shorthands are rejected so every scheduler reads it the same way.
    """
    fields = expression.split()
    if len(fields) != len(_CRON_FIELDS):
        msg = f"cron {expression!r} must have 5 fields (minute hour day-of-month month day-of-week), got {len(fields)}"
        raise ValueError(msg)
    for text, (label, low, high, names) in zip(fields, _CRON_FIELDS, strict=True):
        for part in _CRON_SEPARATORS.split(text):
            valid = part == "*" or part.upper() in names or (part.isascii() and part.isdigit() and low <= int(part) <= high)
            if not valid:
                msg = f"cron {expression!r}: {label} field {text!r} has invalid part {part!r}; use *, {low}-{high}{', names' if names else ''}, and , - /"
                raise ValueError(msg)


def _str_tuple(values: Iterable[str]) -> tuple[str, ...]:
    return values if isinstance(values, tuple) else tuple(values)


@dataclass(frozen=True)
class OwnerSpec:
    team: str
    primary: str
    backup: str | None = None
    slack: str | None = None
    email: tuple[str, ...] = ()
    """A list is accepted and stored as a tuple."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "email", _str_tuple(self.email))
        if not self.team.strip():
            msg = "OwnerSpec.team must not be empty"
            raise ValueError(msg)
        if not self.primary.strip():
            msg = "OwnerSpec.primary must not be empty"
            raise ValueError(msg)
        if (self.slack is None or not self.slack.strip()) and not self.email:
            msg = "OwnerSpec requires at least one alert target (slack or email)"
            raise ValueError(msg)

    def label(self) -> str:
        return f"{self.team} ({self.primary})"

    def to_dict(self) -> dict[str, object]:
        return {"team": self.team, "primary": self.primary, "backup": self.backup, "slack": self.slack, "email": list(self.email)}


@dataclass(frozen=True)
class SlaSpec:
    deadline: str
    """Wall-clock HH:MM or HH:MM:SS in `timezone`. A `datetime.time` is accepted and stored as its ISO string."""
    timezone: str = "America/New_York"
    warn_before_minutes: int = 15

    def __init__(self, deadline: str | time, timezone: str = "America/New_York", warn_before_minutes: int = 15) -> None:
        if isinstance(deadline, time):
            deadline = deadline.isoformat()
        object.__setattr__(self, "deadline", deadline)
        object.__setattr__(self, "timezone", timezone)
        object.__setattr__(self, "warn_before_minutes", warn_before_minutes)
        self.__post_init__()

    def __post_init__(self) -> None:
        try:
            time.fromisoformat(self.deadline)
        except ValueError as error:
            msg = f"SlaSpec.deadline {self.deadline!r} must be ISO time (HH:MM or HH:MM:SS)"
            raise ValueError(msg) from error
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            msg = f"SlaSpec.timezone {self.timezone!r} is not a valid IANA time zone"
            raise ValueError(msg) from error
        if self.warn_before_minutes < 0:
            msg = "SlaSpec.warn_before_minutes must be >= 0"
            raise ValueError(msg)

    @property
    def deadline_time(self) -> time:
        return time.fromisoformat(self.deadline)

    def to_dict(self) -> dict[str, object]:
        return {"deadline": self.deadline, "timezone": self.timezone, "warn_before_minutes": self.warn_before_minutes}


@dataclass(frozen=True)
class RunbookSpec:
    impact: str
    upstream: str = ""
    steps: tuple[str, ...] = ()
    """A list is accepted and stored as a tuple."""
    url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", _str_tuple(self.steps))
        if not self.impact.strip():
            msg = "RunbookSpec.impact must not be empty"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, object]:
        return {"impact": self.impact, "upstream": self.upstream, "steps": list(self.steps), "url": self.url}


@dataclass(frozen=True)
class MetaSpec:
    owner: OwnerSpec
    tier: Tier
    runbook: RunbookSpec
    sla: SlaSpec | None = None
    blast_radius: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "blast_radius", _str_tuple(self.blast_radius))
        if self.tier not in VALID_TIERS:
            msg = f"MetaSpec.tier must be one of {sorted(VALID_TIERS)}, got {self.tier!r}"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, object]:
        return {
            "owner": self.owner.to_dict(),
            "tier": self.tier,
            "sla": self.sla.to_dict() if self.sla is not None else None,
            "runbook": self.runbook.to_dict(),
            "blast_radius": list(self.blast_radius),
        }


Owner = OwnerSpec
Sla = SlaSpec
Runbook = RunbookSpec
