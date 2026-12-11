"""Strict reader for the `environments.toml` dialect shared by `job-framework` and `trellis`.

    [environments.prod.sources.warehouse]
    kind = "mssql"
    connection_string = "${WAREHOUSE_CONNECTION_STRING}"

Each `[environments.<name>]` section may hold only `ENVIRONMENT_SECTION_KEYS`; any other key (such as a misspelled
`proivders`) raises instead of being silently ignored. `${VAR}` references are kept as written: frameworks call
`substitute_env_vars` lazily when a source or destination is opened, so unused credentials need not exist in a pod.
"""

import importlib.resources
import os
import re
import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from fi_job_contract.env_secrets import VAR_PATTERN

FI_ENVIRONMENTS_ENV = "FI_ENVIRONMENTS"
FI_ENVIRONMENT_ENV = "FI_ENVIRONMENT"
SOURCE_KINDS: frozenset[str] = frozenset({"mssql", "oracle", "file", "http"})
DESTINATION_KINDS: frozenset[str] = frozenset({"mssql", "oracle", "file", "http", "mssql-table", "parquet-table", "noop"})
"""`mssql-table` is the legacy trellis spelling of `mssql`; `parquet-table` is a dev-only table store; `noop` skips
delivery explicitly. A kind containing `:` names a `package.module:ClassName` adapter."""
ENVIRONMENT_SECTION_KEYS: frozenset[str] = frozenset({"snapshot_root", "sources", "destinations", "alerting", "data", "provider", "providers", "keyvault"})
_KEYVAULT_KEYS: frozenset[str] = frozenset({"url", "secrets"})

_PACKAGE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:([\\/]|$)")


def resolve_environments_location(explicit: str | None = None, *, env_var_names: Sequence[str] = (), environ: Mapping[str, str] | None = None) -> str | None:
    """The environments file location: `explicit`, else `FI_ENVIRONMENTS`, else the first set of `env_var_names`.

    Empty or whitespace-only values count as unset. Returns None when nothing names a file.
    """
    if explicit is not None and explicit.strip():
        return explicit.strip()
    env = os.environ if environ is None else environ
    for name in (FI_ENVIRONMENTS_ENV, *env_var_names):
        value = env.get(name)
        if value is not None and value.strip():
            return value.strip()
    return None


def _package_resource(location: str) -> tuple[str, str] | None:
    if _DRIVE_RE.match(location):
        return None
    package, colon, resource = location.partition(":")
    if colon and resource and _PACKAGE_RE.match(package):
        return package, resource
    return None


def environment_base_dir(location: str, *, relative_to: Path | None = None) -> Path | None:
    """The directory a `location`'s relative paths resolve against: its parent for a filesystem path, or the package
    resource's parent when backed by a real directory; None for a zipped or virtual package resource."""
    if (found := _package_resource(location)) is not None:
        package, resource = found
        try:
            target = importlib.resources.files(package).joinpath(resource)
        except ModuleNotFoundError, FileNotFoundError, NotADirectoryError:
            return None
        return target.parent if isinstance(target, Path) else None
    path = Path(location)
    if not path.is_absolute() and relative_to is not None:
        path = relative_to / path
    return path.parent


def read_environment_text(location: str, *, relative_to: Path | None = None, label: str = FI_ENVIRONMENTS_ENV) -> tuple[str, str]:
    """Read `location` (a filesystem path or `package:resource.toml`) and return `(text, where)` for messages.

    A relative path is resolved against `relative_to` when given, else the working directory.
    """
    if (found := _package_resource(location)) is not None:
        package, resource = found
        try:
            return importlib.resources.files(package).joinpath(resource).read_text(encoding="utf-8"), location
        except (ModuleNotFoundError, FileNotFoundError, NotADirectoryError) as error:
            msg = f"{label}={location}: there is no {resource} in package {package}: is it installed?"
            raise FileNotFoundError(msg) from error
    path = Path(location)
    if not path.is_absolute() and relative_to is not None:
        path = relative_to / path
    if not path.is_file():
        msg = f"{label}={location}: there is no file {path}"
        raise FileNotFoundError(msg)
    return path.read_text(encoding="utf-8"), str(path)


@dataclass(frozen=True)
class RawEnvironmentSection:
    """One `[environments.<name>]` section, validated for shape, with `${VAR}` still unsubstituted."""

    name: str
    file: str
    """Where it was read from, for messages."""
    snapshot_root: str | None = None
    sources: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    destinations: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    alerting: Mapping[str, object] = field(default_factory=dict)
    data: tuple[str, ...] = ()
    """Data folders as written; resolving relative paths is the framework's job."""
    provider: str | None = None
    providers: Mapping[str, object] = field(default_factory=dict)
    """Per-dataset provider overrides as written (a provider name or a table); frameworks validate the values."""
    keyvault: str | Mapping[str, object] | None = None
    """Optional Azure Key Vault URL, or `{url = "...", secrets = {VAR = "secret-name"}}` for desktop auth."""


def read_environment_section(location: str, environment: str, *, relative_to: Path | None = None, label: str = FI_ENVIRONMENTS_ENV, env_var_hint: str = FI_ENVIRONMENT_ENV) -> RawEnvironmentSection:
    text, where = read_environment_text(location, relative_to=relative_to, label=label)
    try:
        parsed: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        msg = f"{where} is not valid TOML: {error}"
        raise ValueError(msg) from error
    root = _table(parsed, where=where)
    environments = _table(root.get("environments", {}), where=f"{where} [environments]")
    if environment not in environments:
        msg = f"{where} has no environment {environment!r}: it has {sorted(environments) or 'none'}; set {env_var_hint} to one of them"
        raise LookupError(msg)
    prefix = f"{where} [environments.{environment}]"
    section = _table(environments[environment], where=prefix)
    if unknown := sorted(set(section) - ENVIRONMENT_SECTION_KEYS):
        msg = f"{prefix}: unknown keys {unknown}; allowed keys are {sorted(ENVIRONMENT_SECTION_KEYS)}"
        raise ValueError(msg)

    snapshot_root = _optional_str(section.get("snapshot_root"), where=f"{prefix} snapshot_root")
    provider = _optional_str(section.get("provider"), where=f"{prefix} provider")
    raw_data = section.get("data", [])
    if not isinstance(raw_data, list) or not all(isinstance(item, str) for item in cast("list[object]", raw_data)):
        msg = f'{prefix} data: a list of folders, such as data = ["mock/warehouse"]'
        raise TypeError(msg)
    return RawEnvironmentSection(
        name=environment,
        file=where,
        snapshot_root=snapshot_root,
        sources=_kinded_tables(section.get("sources", {}), where=f"{where} [environments.{environment}.sources]", allowed=SOURCE_KINDS),
        destinations=_kinded_tables(section.get("destinations", {}), where=f"{where} [environments.{environment}.destinations]", allowed=DESTINATION_KINDS),
        alerting=_table(section.get("alerting", {}), where=f"{where} [environments.{environment}.alerting]"),
        data=tuple(cast("list[str]", raw_data)),
        provider=provider,
        providers=_table(section.get("providers", {}), where=f"{where} [environments.{environment}.providers]"),
        keyvault=_keyvault(section.get("keyvault"), where=f"{prefix} keyvault"),
    )


def _keyvault(value: object, *, where: str) -> str | Mapping[str, object] | None:
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            msg = f"{where} must be a non-empty URL string or a table with 'url'"
            raise TypeError(msg)
        return value.strip()
    if not isinstance(value, dict):
        msg = f"{where} must be a URL string or a table with 'url'"
        raise TypeError(msg)
    table = _table(value, where=where)
    if unknown := sorted(set(table) - _KEYVAULT_KEYS):
        msg = f"{where}: unknown keys {unknown}; allowed keys are {sorted(_KEYVAULT_KEYS)}"
        raise ValueError(msg)
    url = _optional_str(table.get("url"), where=f"{where}.url")
    if url is None:
        msg = f"{where}: table form requires a non-empty string 'url'"
        raise TypeError(msg)
    raw_secrets = table.get("secrets", {})
    secrets_table = _table(raw_secrets, where=f"{where}.secrets")
    secrets: dict[str, str] = {}
    for var_name, secret_name in secrets_table.items():
        if not isinstance(secret_name, str) or not secret_name.strip():
            msg = f"{where}.secrets.{var_name} must be a non-empty string"
            raise TypeError(msg)
        secrets[var_name] = secret_name.strip()
    return {"url": url, "secrets": secrets}


def _table(value: object, *, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        msg = f"{where} must be a table"
        raise TypeError(msg)
    return {str(key): item for key, item in cast("dict[object, object]", value).items()}


def _optional_str(value: object, *, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        msg = f"{where} must be a non-empty string"
        raise TypeError(msg)
    return value


def _kinded_tables(raw: object, *, where: str, allowed: frozenset[str]) -> dict[str, Mapping[str, object]]:
    result: dict[str, Mapping[str, object]] = {}
    for name, definition in _table(raw, where=where).items():
        if not isinstance(definition, dict):
            msg = f"{where}.{name}: must be a table with a string 'kind'"
            raise TypeError(msg)
        entry = _table(definition, where=f"{where}.{name}")
        kind = entry.get("kind")
        if not isinstance(kind, str):
            msg = f"{where}.{name}: must be a table with a string 'kind'"
            raise TypeError(msg)
        if kind not in allowed and ":" not in kind:
            msg = f"{where}.{name}: kind {kind!r} is none of {sorted(allowed)}, nor an adapter class as package.module:ClassName"
            raise ValueError(msg)
        result[name] = entry
    return result


def substitute_env_vars(value: object, *, where: str, environ: Mapping[str, str] | None = None, skip_keys: Collection[str] = ()) -> object:
    """`value` with every `${VAR}` in its strings replaced from `environ` (default `os.environ`).

    Mappings, lists, and tuples are walked recursively. A mapping entry whose key is in `skip_keys` is kept as written,
    so `skip_keys=("write",)` opens a source read-only without demanding its write credentials. Every variable that is
    not set is named in one `LookupError`.
    """
    env = os.environ if environ is None else environ
    missing: dict[str, None] = {}

    def replace(found: re.Match[str]) -> str:
        var_name = found.group(1)
        if var_name in env:
            return env[var_name]
        missing[var_name] = None
        return found.group(0)

    def walk(node: object) -> object:
        if isinstance(node, str):
            return VAR_PATTERN.sub(replace, node)
        if isinstance(node, Mapping):
            return {str(key): item if key in skip_keys else walk(item) for key, item in node.items()}
        if isinstance(node, list):
            return [walk(item) for item in node]
        if isinstance(node, tuple):
            return tuple(walk(item) for item in node)
        return node

    result = walk(value)
    if missing:
        names = ", ".join(f"${{{name}}}" for name in missing)
        verb = "is" if len(missing) == 1 else "are"
        msg = f"{where} needs {names}, which {verb} not set in the environment"
        raise LookupError(msg)
    return result


def resolve_snapshot_root(  # noqa: PLR0913 -- one keyword per precedence level, plus environ and where
    *,
    explicit: str | None = None,
    env_var_value: str | None = None,
    environment_snapshot_root: str | None = None,
    fallback: str | None = None,
    environ: Mapping[str, str] | None = None,
    where: str = "snapshot_root",
) -> str | None:
    """The snapshot root: `explicit` (a CLI or API override), else `env_var_value` (the framework's variable), else
    `environment_snapshot_root` (from `environments.toml`, with `${VAR}` expanded), else `fallback` (such as
    `./snapshots` for dry or fixture runs). Empty or whitespace-only values count as unset.
    """
    for candidate in (explicit, env_var_value):
        if candidate is not None and candidate.strip():
            return candidate.strip()
    if environment_snapshot_root is not None and environment_snapshot_root.strip():
        return cast("str", substitute_env_vars(environment_snapshot_root.strip(), where=where, environ=environ))
    return fallback
