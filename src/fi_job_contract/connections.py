"""Canonical, secure-by-default MSSQL ODBC connection strings built from structured config.

Key Vault holds only credentials (`${WAREHOUSE_PWD}`), never a whole connection string; the server, database, and
TLS settings live in `environments.toml`:

    [environments.prod.sources.warehouse]
    kind = "mssql"
    server = "sql.contoso.com"
    database = "warehouse"

    [environments.prod.sources.warehouse.write]
    user = "etl_writer"
    password = "${WAREHOUSE_WRITE_PWD}"

The defaults are `Encrypt=yes` and `TrustServerCertificate=no`. Every value is quoted with ODBC brace escaping, and
`options` can never override a credential, the target, or a TLS setting. The emitted string carries no `Driver`
key; a framework that needs one passes it through `options`.
"""

import re
from collections.abc import Mapping
from typing import Literal

type MssqlAuth = Literal["entra", "entra_msi", "entra_interactive", "entra_device_code", "entra_integrated", "sql", "integrated"]
type MssqlEncrypt = Literal["yes", "strict", "no"]

MSSQL_STRUCTURED_KEYS: frozenset[str] = frozenset({"server", "database", "port", "auth", "user", "password", "encrypt", "trust_server_certificate", "options"})
"""Config keys of the structured form; none may sit beside `connection_string` in the same table."""

_CONNECTION_STRING_KEY = "connection_string"
_INHERITED_KEYS: frozenset[str] = frozenset({"server", "database", "port", "encrypt", "trust_server_certificate", "options"})
"""Keys a nested block (such as `write`) takes from its parent. Credentials (`auth`, `user`, `password`) never inherit."""
_AUTH_BY_NAME: dict[str, MssqlAuth] = {
    "entra": "entra",
    "entra_msi": "entra_msi",
    "entra_interactive": "entra_interactive",
    "entra_device_code": "entra_device_code",
    "entra_integrated": "entra_integrated",
    "sql": "sql",
    "integrated": "integrated",
}
_ENTRA_AUTHENTICATION: dict[str, str] = {
    "entra": "ActiveDirectoryDefault",
    "entra_msi": "ActiveDirectoryMSI",
    "entra_interactive": "ActiveDirectoryInteractive",
    "entra_device_code": "ActiveDirectoryDeviceCode",
    "entra_integrated": "ActiveDirectoryIntegrated",
}
"""The ODBC `Authentication` value of each Entra mode. `entra` (`ActiveDirectoryDefault`) walks a credential chain,
which on an Azure VM or Citrix VDI tries IMDS before the Azure CLI; an explicit mode skips the chain."""
_ENCRYPT_BY_NAME: dict[str, MssqlEncrypt] = {"yes": "yes", "strict": "strict", "no": "no"}
_BOOL_BY_NAME: dict[str, bool] = {"true": True, "yes": True, "false": False, "no": False}
_RESERVED_OPTION_KEYS: frozenset[str] = frozenset(
    {"server", "address", "addr", "database", "uid", "pwd", "user", "password", "authentication", "trusted_connection", "encrypt", "trustservercertificate", "dsn", "filedsn"}
)
"""Lower-cased option keys that would change the target, the credentials, or TLS, or load them from elsewhere."""
_OPTION_KEY_RE = re.compile(r"^[A-Za-z0-9_]+$")
_FORBIDDEN_CHARS = ("\x00", "\r", "\n")
_SERVER_KEYS = ("server", "address", "addr", "data source", "network address")
_DATABASE_KEYS = ("database", "initial catalog")
_MAX_PORT = 65535


def quote_odbc_value(value: str) -> str:
    """`value` as an ODBC connection-string value: wrapped in `{...}`, with `}` doubled, only when it needs to be.

    Raises `ValueError` for NUL, CR, or LF, which no escaping can carry safely.
    """
    if any(char in value for char in _FORBIDDEN_CHARS):
        msg = "an ODBC connection-string value must not contain NUL, CR, or LF"
        raise ValueError(msg)
    if any(char in value for char in ";{}") or value != value.strip():
        return "{" + value.replace("}", "}}") + "}"
    return value


def build_mssql_connection_string(  # noqa: PLR0913 -- structured MSSQL connection parameters are keyword-only
    server: str,
    database: str,
    *,
    port: int | None = None,
    auth: MssqlAuth | None = None,
    user: str | None = None,
    password: str | None = None,
    encrypt: MssqlEncrypt = "yes",
    trust_server_certificate: bool = False,
    options: Mapping[str, str] | None = None,
) -> str:
    """An MSSQL ODBC connection string, secure by default (`Encrypt=yes;TrustServerCertificate=no`).

    `auth` defaults to `"sql"` when `user` or `password` is given, else `"entra"` (`ActiveDirectoryDefault`). The
    explicit Entra modes `"entra_msi"`, `"entra_interactive"`, `"entra_device_code"`, and `"entra_integrated"` map to
    `ActiveDirectoryMSI`, `ActiveDirectoryInteractive`, `ActiveDirectoryDeviceCode`, and `ActiveDirectoryIntegrated`.
    Every Entra mode and `"integrated"` reject a `user` or `password`; `"sql"` requires both. `port` is appended as
    `server,port` unless `server` already names one. `options` adds driver keys such as `ApplicationName`, and
    rejects any key that would override the target, credentials, or TLS settings.
    """
    server = _required_text(server, name="server")
    database = _required_text(database, name="database")
    target = server if port is None or "," in server else f"{server},{_checked_port(port)}"
    if encrypt not in _ENCRYPT_BY_NAME:
        msg = f"MSSQL encrypt must be one of {sorted(_ENCRYPT_BY_NAME)}, not {encrypt!r}"
        raise ValueError(msg)
    if not isinstance(trust_server_certificate, bool):
        msg = f"MSSQL trust_server_certificate must be a bool, not {type(trust_server_certificate).__name__}"
        raise TypeError(msg)
    parts = [("Server", target), ("Database", database), *_auth_parts(auth, user=user, password=password)]
    parts += [("Encrypt", encrypt), ("TrustServerCertificate", "yes" if trust_server_certificate else "no")]
    parts += _option_parts(options)
    return ";".join(f"{key}={quote_odbc_value(value)}" for key, value in parts)


def _required_text(value: str, *, name: str) -> str:
    if not isinstance(value, str):
        msg = f"MSSQL {name} must be a string, not {type(value).__name__}"
        raise TypeError(msg)
    if not value.strip():
        msg = f"MSSQL {name} must be a non-empty string"
        raise ValueError(msg)
    return value.strip()


def _checked_port(port: int) -> int:
    if isinstance(port, bool) or not isinstance(port, int):
        msg = f"MSSQL port must be an int, not {type(port).__name__}"
        raise TypeError(msg)
    if not 1 <= port <= _MAX_PORT:
        msg = f"MSSQL port must be between 1 and {_MAX_PORT}, not {port}"
        raise ValueError(msg)
    return port


def _auth_parts(auth: MssqlAuth | None, *, user: str | None, password: str | None) -> list[tuple[str, str]]:
    has_credentials = user is not None or password is not None
    resolved = auth if auth is not None else ("sql" if has_credentials else "entra")
    if resolved == "sql":
        if user is None or not user.strip() or password is None or not password:
            msg = "MSSQL auth 'sql' needs both a non-empty user and a non-empty password"
            raise ValueError(msg)
        return [("UID", user.strip()), ("PWD", password)]
    if resolved not in _AUTH_BY_NAME:
        msg = f"MSSQL auth must be one of {sorted(_AUTH_BY_NAME)}, not {resolved!r}"
        raise ValueError(msg)
    if has_credentials:
        msg = f"MSSQL auth {resolved!r} does not take a user or password; remove them, or set auth = 'sql'"
        raise ValueError(msg)
    if resolved == "integrated":
        return [("Trusted_Connection", "yes")]
    return [("Authentication", _ENTRA_AUTHENTICATION[resolved])]


def _option_parts(options: Mapping[str, str] | None) -> list[tuple[str, str]]:
    if options is None:
        return []
    parts: list[tuple[str, str]] = []
    for key, value in options.items():
        if not isinstance(key, str) or not _OPTION_KEY_RE.match(key):
            msg = f"MSSQL option key {key!r} must be a non-empty string of letters, digits, and underscores"
            raise ValueError(msg)
        if key.lower() in _RESERVED_OPTION_KEYS:
            msg = f"MSSQL option {key!r} would override the target, credentials, or TLS settings; use the structured field instead"
            raise ValueError(msg)
        if not isinstance(value, str):
            msg = f"MSSQL option {key!r} must be a string, not {type(value).__name__}"
            raise TypeError(msg)
        parts.append((key, value))
    return parts


def resolve_mssql_connection_string(config: Mapping[str, object], *, parent: Mapping[str, object] | None = None) -> str:
    """The connection string for an MSSQL config table, with `${VAR}` already substituted.

    The table holds either a raw `connection_string` (legacy) or the structured `MSSQL_STRUCTURED_KEYS`, never
    both. A nested block such as `write` passes its source table as `parent`: it inherits `server`, `database`,
    `port`, `encrypt`, `trust_server_certificate`, and `options` (each replaced, not merged, when the block sets
    it), never credentials. A block that sets no connection key at all resolves to `parent` unchanged.
    """
    present = {key for key, value in config.items() if value is not None}
    if parent is not None and not present & (MSSQL_STRUCTURED_KEYS | {_CONNECTION_STRING_KEY}):
        return resolve_mssql_connection_string(parent)
    if _CONNECTION_STRING_KEY in present:
        if structured := sorted(present & MSSQL_STRUCTURED_KEYS):
            msg = f"MSSQL config sets both connection_string and {structured}; use one form or the other"
            raise ValueError(msg)
        raw = config[_CONNECTION_STRING_KEY]
        if not isinstance(raw, str):
            msg = f"MSSQL connection_string must be a string, not {type(raw).__name__}"
            raise TypeError(msg)
        if not raw.strip():
            msg = "MSSQL connection_string must be a non-empty string"
            raise ValueError(msg)
        return raw
    merged: dict[str, object] = {}
    if parent is not None:
        merged.update({key: value for key, value in parent.items() if key in _INHERITED_KEYS and value is not None})
    merged.update({key: config[key] for key in present & MSSQL_STRUCTURED_KEYS})
    if "server" not in merged or "database" not in merged:
        msg = "MSSQL config needs either connection_string, or server and database" + (" (on the block or its parent)" if parent is not None else "")
        raise ValueError(msg)
    return build_mssql_connection_string(
        _config_str(merged["server"], name="server"),
        _config_str(merged["database"], name="database"),
        port=_config_port(merged.get("port")),
        auth=_config_auth(merged.get("auth")),
        user=_optional_config_str(merged.get("user"), name="user"),
        password=_optional_config_str(merged.get("password"), name="password"),
        encrypt=_config_encrypt(merged.get("encrypt", "yes")),
        trust_server_certificate=_config_bool(merged.get("trust_server_certificate", False), name="trust_server_certificate"),
        options=_config_options(merged.get("options")),
    )


def _config_str(value: object, *, name: str) -> str:
    if not isinstance(value, str):
        msg = f"MSSQL {name} must be a string, not {type(value).__name__}"
        raise TypeError(msg)
    return value


def _optional_config_str(value: object, *, name: str) -> str | None:
    return None if value is None else _config_str(value, name=name)


def _config_port(value: object) -> int | None:
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    if isinstance(value, str) and value.strip().isdecimal():
        return int(value.strip())
    msg = f"MSSQL port must be an integer, not {value!r}"
    raise ValueError(msg)


def _config_auth(value: object) -> MssqlAuth | None:
    if value is None:
        return None
    if isinstance(value, str) and (auth := _AUTH_BY_NAME.get(value)) is not None:
        return auth
    msg = f"MSSQL auth must be one of {sorted(_AUTH_BY_NAME)}, not {value!r}"
    raise ValueError(msg)


def _config_encrypt(value: object) -> MssqlEncrypt:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and (encrypt := _ENCRYPT_BY_NAME.get(value)) is not None:
        return encrypt
    msg = f"MSSQL encrypt must be one of {sorted(_ENCRYPT_BY_NAME)}, not {value!r}"
    raise ValueError(msg)


def _config_bool(value: object, *, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and (flag := _BOOL_BY_NAME.get(value.strip().lower())) is not None:
        return flag
    msg = f"MSSQL {name} must be true or false, not {value!r}"
    raise ValueError(msg)


def _config_options(value: object) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        msg = f"MSSQL options must be a table, not {type(value).__name__}"
        raise TypeError(msg)
    options: dict[str, str] = {}
    for key, item in value.items():
        if isinstance(item, bool):
            options[str(key)] = "yes" if item else "no"
        elif isinstance(item, (str, int)):
            options[str(key)] = str(item)
        else:
            msg = f"MSSQL option {key!r} must be a string, integer, or bool, not {type(item).__name__}"
            raise TypeError(msg)
    return options


def describe_mssql_target(config_or_conn_str: Mapping[str, object] | str) -> str:
    """`"<server>, database <database>"` for logs and errors, from a config table or a raw connection string.

    Only the server and database are read, so credentials never appear. Missing parts read as `<unknown>`.
    """
    server: str | None = None
    database: str | None = None
    if isinstance(config_or_conn_str, str):
        server, database = _describe_raw(config_or_conn_str)
    elif isinstance(raw := config_or_conn_str.get(_CONNECTION_STRING_KEY), str):
        server, database = _describe_raw(raw)
    else:
        found_server = config_or_conn_str.get("server")
        found_database = config_or_conn_str.get("database")
        port = config_or_conn_str.get("port")
        if isinstance(found_server, str) and found_server.strip():
            server = found_server.strip()
            if isinstance(port, (int, str)) and not isinstance(port, bool) and "," not in server:
                server = f"{server},{port}"
        if isinstance(found_database, str) and found_database.strip():
            database = found_database.strip()
    return f"{server or '<unknown>'}, database {database or '<unknown>'}"


def _describe_raw(conn_str: str) -> tuple[str | None, str | None]:
    pairs = _parse_odbc(conn_str)
    server = next((pairs[key] for key in _SERVER_KEYS if pairs.get(key, "") != ""), None)
    database = next((pairs[key] for key in _DATABASE_KEYS if pairs.get(key, "") != ""), None)
    return server, database


def _parse_odbc(conn_str: str) -> dict[str, str]:
    """Lower-cased keys to values; stops at the first malformed pair so a broken string never echoes raw text."""
    pairs: dict[str, str] = {}
    index = 0
    while index < len(conn_str):
        equals = conn_str.find("=", index)
        if equals < 0:
            break
        key = conn_str[index:equals].strip().lower()
        index = equals + 1
        while index < len(conn_str) and conn_str[index] == " ":
            index += 1
        if conn_str.startswith("{", index):
            value_chars: list[str] = []
            index += 1
            while index < len(conn_str):
                if conn_str[index] == "}":
                    if conn_str.startswith("}}", index):
                        value_chars.append("}")
                        index += 2
                        continue
                    break
                value_chars.append(conn_str[index])
                index += 1
            else:
                break
            value = "".join(value_chars)
            index = conn_str.find(";", index + 1)
            index = len(conn_str) if index < 0 else index + 1
        else:
            end = conn_str.find(";", index)
            end = len(conn_str) if end < 0 else end
            value = conn_str[index:end].strip()
            index = end + 1
        if key:
            pairs[key] = value
    return pairs
