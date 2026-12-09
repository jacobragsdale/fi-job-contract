"""Fail-closed classification of `${VAR}` references into plain env vars (ConfigMap) and secrets (Secret).

A variable is a secret unless it is explicitly allowlisted or it matches a known-safe name, suffix, or config key and
neither its name nor its key path carries a sensitive indicator. Sensitive indicators always win, so a mistake
over-protects a value instead of leaking it into a ConfigMap.
"""

import re
from collections.abc import Collection, Mapping

VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

SENSITIVE_INDICATORS: tuple[str, ...] = (
    "SECRET",
    "PASSWORD",
    "PWD",
    "PASS",
    "TOKEN",
    "KEY",
    "WEBHOOK",
    "CONN",
    "DSN",
    "AUTH",
    "CREDENTIAL",
    "CERT",
    "PRIVATE",
    "SIGNING",
    "COOKIE",
    "SESSION",
    "BEARER",
)
"""Upper-case substrings that mark a variable name or key path as sensitive."""

SAFE_NON_SECRET_VARS: frozenset[str] = frozenset(
    {
        "FI_ENVIRONMENT",
        "FI_ENVIRONMENTS",
        "JOB_FRAMEWORK_SNAPSHOT_ROOT",
        "JOB_FRAMEWORK_LOG_LEVEL",
        "JOB_FRAMEWORK_LOG_FORMAT",
        "JOB_FRAMEWORK_GIT_SHA",
        "JOB_FRAMEWORK_IMAGE",
        "JOB_FRAMEWORK_PACKAGE_INDEX",
        "TRELLIS_ENVIRONMENT",
        "ENVIRONMENT",
        "ENV",
        "LOG_LEVEL",
        "TZ",
        "TIMEZONE",
    }
)
"""Exact variable names that are never secret, unless a sensitive indicator appears in the name or key path."""

SAFE_NON_SECRET_SUFFIXES: tuple[str, ...] = (
    "_ENV",
    "_ENVIRONMENT",
    "_HOST",
    "_HOSTNAME",
    "_PORT",
    "_SCHEMA",
    "_DATABASE",
    "_DB_NAME",
    "_ROOT",
    "_DIR",
    "_PATH",
    "_PREFIX",
    "_BUCKET",
    "_CONTAINER",
    "_REGION",
    "_TIMEOUT",
    "_TIMEOUT_S",
    "_MAX_ROWS",
    "_WORKERS",
    "_CHANNEL",
    "_SENDER",
    "_RECIPIENTS",
    "_LOG_LEVEL",
)

SAFE_NON_SECRET_KEYS: frozenset[str] = frozenset({"host", "port", "schema", "root", "snapshot_root", "timeout_s", "max_rows", "default_channel", "sender", "use_tls", "environment", "log_level"})
"""Lower-case leaf config keys (the last segment of a dotted key path) whose values are not secret."""


def _has_sensitive_indicator(text: str) -> bool:
    upper = text.upper()
    return any(indicator in upper for indicator in SENSITIVE_INDICATORS)


def is_secret_var(var_name: str, *, key_path: str = "", extra_non_secret_vars: Collection[str] = ()) -> bool:
    """Return True unless `var_name` is allowlisted, or is provably safe by name, suffix, or `key_path` leaf.

    `key_path` is the dotted path of the config key whose value references the variable, e.g.
    `sources.warehouse.host`.
    """
    if var_name in extra_non_secret_vars:
        return False
    if _has_sensitive_indicator(var_name) or _has_sensitive_indicator(key_path):
        return True
    upper = var_name.upper()
    if upper in SAFE_NON_SECRET_VARS or upper.endswith(SAFE_NON_SECRET_SUFFIXES):
        return False
    leaf = key_path.rsplit(".", 1)[-1].lower()
    return leaf not in SAFE_NON_SECRET_KEYS


def extract_env_vars(value: object, *, extra_non_secret_vars: Collection[str] = ()) -> tuple[set[str], set[str]]:
    """Walk strings, mappings, lists, and tuples for `${VAR}` references without resolving them.

    Returns `(env_vars, secret_vars)`; a variable referenced anywhere in a secret context is only a secret.
    """
    env_vars: set[str] = set()
    secret_vars: set[str] = set()

    def walk(node: object, key_path: str) -> None:
        if isinstance(node, str):
            for match in VAR_PATTERN.finditer(node):
                var_name = match.group(1)
                target = secret_vars if is_secret_var(var_name, key_path=key_path, extra_non_secret_vars=extra_non_secret_vars) else env_vars
                target.add(var_name)
        elif isinstance(node, Mapping):
            for key, item in node.items():
                walk(item, f"{key_path}.{key}" if key_path else str(key))
        elif isinstance(node, list | tuple):
            for item in node:
                walk(item, key_path)

    walk(value, "")
    env_vars -= secret_vars
    return env_vars, secret_vars
