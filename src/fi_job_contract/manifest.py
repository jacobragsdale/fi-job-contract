"""Flat, orchestrator-agnostic deployment manifest schema (v2) emitted by the `job-framework` and `trellis` manifest commands.

Versioning is readers-first: unknown keys in any manifest object are ignored, and `framework`, `compute_profile`,
`partitioning`, and `date_arg` are open strings, so additive fields and new values never break older readers.
"""

import json
from dataclasses import dataclass
from typing import cast

from fi_job_contract.assets import ASSET_NAME_RE, AssetRef, validate_asset_name, validate_asset_uri
from fi_job_contract.exit_codes import Framework
from fi_job_contract.meta import VALID_TIERS, MetaSpec, Owner, OwnerSpec, Runbook, RunbookSpec, Sla, SlaSpec, Tier

MANIFEST_SCHEMA_VERSION = "2"
SUPPORTED_MANIFEST_VERSIONS: frozenset[str] = frozenset({"2"})
CONTRACT_VERSION = 1
SUPPORTED_CONTRACT_VERSIONS: frozenset[int] = frozenset({1})

type ComputeProfile = str
"""Open, non-empty compute profile name (e.g. `small`, `medium`, `large`, `optimizer`)."""
type Partitioning = str
"""Open, non-empty partitioning scheme (e.g. `daily`, `none`)."""
type DateArg = str
"""Open, non-empty CLI flag that carries the partition date (e.g. `--as-of`, `--interval`)."""

__all__ = [
    "ASSET_NAME_RE",
    "CONTRACT_VERSION",
    "MANIFEST_SCHEMA_VERSION",
    "SUPPORTED_CONTRACT_VERSIONS",
    "SUPPORTED_MANIFEST_VERSIONS",
    "AssetRef",
    "ComputeProfile",
    "DateArg",
    "JobManifest",
    "ManifestJobError",
    "MetaSpec",
    "Owner",
    "OwnerSpec",
    "Partitioning",
    "RepoManifest",
    "Runbook",
    "RunbookSpec",
    "Sla",
    "SlaSpec",
    "Tier",
    "dump_manifest",
    "load_manifest",
    "load_manifest_partial",
    "validate_asset_name",
    "validate_asset_uri",
]

_VALID_TIERS: frozenset[str] = VALID_TIERS


@dataclass(frozen=True)
class JobManifest:
    """Flat, orchestrator-agnostic description of one scheduled or event-driven job."""

    name: str
    framework: Framework
    module: str
    args: tuple[str, ...]
    """CLI arguments passed after the image ENTRYPOINT; the framework or DAG factory decides their shape."""
    partitioning: Partitioning = "daily"
    date_arg: DateArg | None = "--as-of"
    image: str | None = None
    schedule: str | None = None
    consumes: tuple[str, ...] = ()
    produces: tuple[AssetRef, ...] = ()
    retry_safe: bool = False
    compute_profile: ComputeProfile = "small"
    timeout_minutes: int | None = None
    sources: tuple[str, ...] = ()
    destinations: tuple[str, ...] = ()
    required_env_vars: tuple[str, ...] = ()
    required_secrets: tuple[str, ...] = ()
    meta: MetaSpec | None = None

    def __post_init__(self) -> None:
        for field_name, value in (("name", self.name), ("framework", self.framework), ("partitioning", self.partitioning), ("compute_profile", self.compute_profile)):
            if not value.strip():
                msg = f"JobManifest.{field_name} must not be empty"
                raise ValueError(msg)
        if self.date_arg is not None and not self.date_arg.strip():
            msg = "JobManifest.date_arg must be a non-empty string or None"
            raise ValueError(msg)
        if not self.args:
            msg = "JobManifest.args must not be empty"
            raise ValueError(msg)
        if self.schedule is not None and self.consumes:
            msg = f"job {self.name!r} sets both schedule and consumes; use schedule (cron) OR consumes (assets), and put deadlines in meta.sla"
            raise ValueError(msg)
        for item in self.consumes:
            if "://" in item:
                validate_asset_uri(item)
            else:
                validate_asset_name(item)
        if self.timeout_minutes is not None and self.timeout_minutes <= 0:
            msg = "JobManifest.timeout_minutes must be > 0"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "framework": self.framework,
            "module": self.module,
            "image": self.image,
            "args": list(self.args),
            "partitioning": self.partitioning,
            "date_arg": self.date_arg,
            "schedule": self.schedule,
            "consumes": list(self.consumes),
            "produces": [asset.to_dict() for asset in self.produces],
            "retry_safe": self.retry_safe,
            "compute_profile": self.compute_profile,
            "timeout_minutes": self.timeout_minutes,
            "sources": list(self.sources),
            "destinations": list(self.destinations),
            "required_env_vars": list(self.required_env_vars),
            "required_secrets": list(self.required_secrets),
            "meta": self.meta.to_dict() if self.meta is not None else None,
        }


@dataclass(frozen=True)
class RepoManifest:
    """Top-level manifest emitted per repository."""

    framework: Framework
    framework_version: str
    repo: str
    jobs: tuple[JobManifest, ...]
    environment: str | None = None
    schema_version: str = MANIFEST_SCHEMA_VERSION
    contract_version: int = CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.schema_version not in SUPPORTED_MANIFEST_VERSIONS:
            msg = f"unsupported manifest schema_version {self.schema_version!r}"
            raise ValueError(msg)
        if self.contract_version not in SUPPORTED_CONTRACT_VERSIONS:
            msg = f"unsupported manifest contract_version {self.contract_version!r}"
            raise ValueError(msg)
        if not self.repo.strip():
            msg = "RepoManifest.repo must not be empty"
            raise ValueError(msg)
        if not self.framework.strip():
            msg = "RepoManifest.framework must not be empty"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "contract_version": self.contract_version,
            "framework": self.framework,
            "framework_version": self.framework_version,
            "repo": self.repo,
            "environment": self.environment,
            "jobs": [job.to_dict() for job in self.jobs],
        }


def dump_manifest(manifest: RepoManifest) -> str:
    return json.dumps(manifest.to_dict(), indent=2) + "\n"


@dataclass(frozen=True)
class ManifestJobError:
    """A job entry that failed to parse or validate in `load_manifest_partial`."""

    index: int
    name: str | None
    error: str


def load_manifest(raw: str | bytes) -> RepoManifest:
    """Parse and strictly validate a `manifest.json` payload, raising on the first invalid job."""
    header, raw_jobs = _parse_header(raw)
    return _build_repo(header, tuple(_parse_job(item) for item in raw_jobs))


def load_manifest_partial(raw: str | bytes) -> tuple[RepoManifest, tuple[ManifestJobError, ...]]:
    """Parse a `manifest.json` payload, keeping every valid job and reporting each invalid one.

    The top-level header (versions, framework, repo) is still validated strictly and raises on error, so one broken
    job cannot take down its siblings but an unsupported manifest is never half-read.
    """
    header, raw_jobs = _parse_header(raw)
    jobs: list[JobManifest] = []
    errors: list[ManifestJobError] = []
    for index, item in enumerate(raw_jobs):
        try:
            jobs.append(_parse_job(item))
        except (TypeError, ValueError) as error:
            errors.append(ManifestJobError(index=index, name=_job_name_hint(item), error=str(error)))
    return _build_repo(header, tuple(jobs)), tuple(errors)


@dataclass(frozen=True)
class _ManifestHeader:
    schema_version: str
    contract_version: int
    framework: str
    framework_version: str
    repo: str
    environment: str | None


def _parse_header(raw: str | bytes) -> tuple[_ManifestHeader, list[object]]:
    parsed: object = json.loads(raw)
    data = _require_dict(parsed, "manifest")
    header = _ManifestHeader(
        schema_version=_require_str(data, "schema_version"),
        contract_version=_require_int(data, "contract_version"),
        framework=_require_non_empty_str(data, "framework"),
        framework_version=_require_str(data, "framework_version"),
        repo=_require_str(data, "repo"),
        environment=_optional_str(data, "environment"),
    )
    if header.schema_version not in SUPPORTED_MANIFEST_VERSIONS:
        msg = f"unsupported manifest schema_version {header.schema_version!r}"
        raise ValueError(msg)
    if header.contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        msg = f"unsupported manifest contract_version {header.contract_version!r}"
        raise ValueError(msg)
    raw_jobs = data.get("jobs")
    if not isinstance(raw_jobs, list):
        msg = "manifest.jobs must be a list"
        raise TypeError(msg)
    return header, cast("list[object]", raw_jobs)


def _build_repo(header: _ManifestHeader, jobs: tuple[JobManifest, ...]) -> RepoManifest:
    return RepoManifest(
        schema_version=header.schema_version,
        contract_version=header.contract_version,
        framework=header.framework,
        framework_version=header.framework_version,
        repo=header.repo,
        environment=header.environment,
        jobs=jobs,
    )


def _job_name_hint(raw: object) -> str | None:
    if isinstance(raw, dict):
        name = cast("dict[object, object]", raw).get("name")
        if isinstance(name, str):
            return name
    return None


def _parse_job(raw: object) -> JobManifest:
    data = _require_dict(raw, "job")
    raw_produces = data.get("produces", [])
    if not isinstance(raw_produces, list):
        msg = "job.produces must be a list"
        raise TypeError(msg)
    produces = tuple(_parse_asset(item) for item in raw_produces)
    raw_meta = data.get("meta")
    meta = _parse_meta(raw_meta) if raw_meta is not None else None
    raw_date_arg = _optional_str(data, "date_arg")
    raw_timeout = data.get("timeout_minutes")
    timeout_minutes: int | None = None
    if raw_timeout is not None:
        timeout_minutes = _require_int(data, "timeout_minutes")
    return JobManifest(
        name=_require_str(data, "name"),
        framework=_require_non_empty_str(data, "framework"),
        module=_require_str(data, "module"),
        image=_optional_str(data, "image"),
        args=_require_str_tuple(data, "args"),
        partitioning=_require_non_empty_str(data, "partitioning"),
        date_arg=raw_date_arg,
        schedule=_optional_str(data, "schedule"),
        consumes=_require_str_tuple(data, "consumes", default=()),
        produces=produces,
        retry_safe=_require_bool(data, "retry_safe"),
        compute_profile=_require_non_empty_str(data, "compute_profile"),
        timeout_minutes=timeout_minutes,
        sources=_require_str_tuple(data, "sources", default=()),
        destinations=_require_str_tuple(data, "destinations", default=()),
        required_env_vars=_require_str_tuple(data, "required_env_vars", default=()),
        required_secrets=_require_str_tuple(data, "required_secrets", default=()),
        meta=meta,
    )


def _parse_asset(raw: object) -> AssetRef:
    data = _require_dict(raw, "asset")
    return AssetRef(name=_require_str(data, "name"), uri=_require_str(data, "uri"))


def _parse_meta(raw: object) -> MetaSpec:
    data = _require_dict(raw, "meta")
    owner_data = _require_dict(data.get("owner"), "meta.owner")
    owner = OwnerSpec(
        team=_require_str(owner_data, "team"),
        primary=_require_str(owner_data, "primary"),
        backup=_optional_str(owner_data, "backup"),
        slack=_optional_str(owner_data, "slack"),
        email=_require_str_tuple(owner_data, "email", default=()),
    )
    runbook_data = _require_dict(data.get("runbook"), "meta.runbook")
    runbook = RunbookSpec(
        impact=_require_str(runbook_data, "impact"),
        upstream=_optional_str(runbook_data, "upstream") or "",
        steps=_require_str_tuple(runbook_data, "steps", default=()),
        url=_optional_str(runbook_data, "url"),
    )
    raw_sla = data.get("sla")
    sla: SlaSpec | None = None
    if raw_sla is not None:
        sla_data = _require_dict(raw_sla, "meta.sla")
        sla = SlaSpec(
            deadline=_require_str(sla_data, "deadline"), timezone=_optional_str(sla_data, "timezone") or "America/New_York", warn_before_minutes=_require_int(sla_data, "warn_before_minutes")
        )
    return MetaSpec(owner=owner, tier=cast("Tier", _require_literal(data, "tier", _VALID_TIERS)), runbook=runbook, sla=sla, blast_radius=_require_str_tuple(data, "blast_radius", default=()))


def _require_dict(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        msg = f"{label} must be a JSON object"
        raise TypeError(msg)
    out: dict[str, object] = {}
    for k, v in value.items():
        if not isinstance(k, str):
            msg = f"{label} keys must be strings"
            raise TypeError(msg)
        out[k] = v
    return out


def _require_str(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        msg = f"field {key!r} must be a string"
        raise TypeError(msg)
    return value


def _require_non_empty_str(data: dict[str, object], key: str) -> str:
    value = _require_str(data, key)
    if not value.strip():
        msg = f"field {key!r} must not be empty"
        raise ValueError(msg)
    return value


def _optional_str(data: dict[str, object], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        msg = f"field {key!r} must be a string or null"
        raise TypeError(msg)
    return value


def _require_int(data: dict[str, object], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"field {key!r} must be an integer"
        raise TypeError(msg)
    return value


def _require_bool(data: dict[str, object], key: str) -> bool:
    value = data.get(key)
    if not isinstance(value, bool):
        msg = f"field {key!r} must be a boolean"
        raise TypeError(msg)
    return value


def _require_literal(data: dict[str, object], key: str, allowed: frozenset[str]) -> str:
    value = _require_str(data, key)
    if value not in allowed:
        msg = f"field {key!r} must be one of {sorted(allowed)}, got {value!r}"
        raise ValueError(msg)
    return value


def _require_str_tuple(data: dict[str, object], key: str, *, default: tuple[str, ...] | None = None) -> tuple[str, ...]:
    if key not in data:
        if default is not None:
            return default
        msg = f"missing required field {key!r}"
        raise ValueError(msg)
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        msg = f"field {key!r} must be a list of strings"
        raise ValueError(msg)
    return tuple(cast("list[str]", value))
