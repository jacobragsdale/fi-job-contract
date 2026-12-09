from collections.abc import Mapping

import pytest

from fi_job_contract import MSSQL_STRUCTURED_KEYS, MssqlAuth, MssqlEncrypt, build_mssql_connection_string, describe_mssql_target, quote_odbc_value, resolve_mssql_connection_string

_SECURE_TAIL = "Encrypt=yes;TrustServerCertificate=no"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("plain", "plain"),
        ("", ""),
        ("with space inside", "with space inside"),
        ("a=b", "a=b"),
        ("p;w", "{p;w}"),
        ("p}w", "{p}}w}"),
        ("{pw", "{{pw}"),
        (" padded", "{ padded}"),
        ("padded\t", "{padded\t}"),
        ("x;}}y{", "{x;}}}}y{}"),
    ],
)
def test_quote_odbc_value(value: str, expected: str) -> None:
    assert quote_odbc_value(value) == expected


@pytest.mark.parametrize("value", ["a\x00b", "a\rb", "a\nb"])
def test_quote_odbc_value_rejects_control_characters(value: str) -> None:
    with pytest.raises(ValueError, match="NUL, CR, or LF"):
        quote_odbc_value(value)


def test_entra_is_the_default_and_secure() -> None:
    assert build_mssql_connection_string(" sql.contoso.com ", "warehouse") == f"Server=sql.contoso.com;Database=warehouse;Authentication=ActiveDirectoryDefault;{_SECURE_TAIL}"


@pytest.mark.parametrize(("user", "password"), [("etl", None), (None, "s3cret"), ("etl", "s3cret")])
def test_entra_rejects_credentials(user: str | None, password: str | None) -> None:
    with pytest.raises(ValueError, match="does not take a user or password"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", auth="entra", user=user, password=password)


@pytest.mark.parametrize(
    ("auth", "authentication"),
    [
        ("entra", "ActiveDirectoryDefault"),
        ("entra_msi", "ActiveDirectoryMSI"),
        ("entra_interactive", "ActiveDirectoryInteractive"),
        ("entra_device_code", "ActiveDirectoryDeviceCode"),
        ("entra_integrated", "ActiveDirectoryIntegrated"),
    ],
)
def test_explicit_entra_modes(auth: MssqlAuth, authentication: str) -> None:
    expected = f"Server=sql.contoso.com;Database=warehouse;Authentication={authentication};{_SECURE_TAIL}"
    assert build_mssql_connection_string("sql.contoso.com", "warehouse", auth=auth) == expected
    assert resolve_mssql_connection_string({"server": "sql.contoso.com", "database": "warehouse", "auth": auth}) == expected


@pytest.mark.parametrize("auth", ["entra_msi", "entra_interactive", "entra_device_code", "entra_integrated"])
@pytest.mark.parametrize(("user", "password"), [("etl", None), (None, "s3cret"), ("etl", "s3cret")])
def test_explicit_entra_modes_reject_credentials(auth: MssqlAuth, user: str | None, password: str | None) -> None:
    with pytest.raises(ValueError, match="does not take a user or password"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", auth=auth, user=user, password=password)
    config: dict[str, object] = {"server": "sql.contoso.com", "database": "warehouse", "auth": auth, "user": user, "password": password}
    with pytest.raises(ValueError, match="does not take a user or password"):
        resolve_mssql_connection_string(config)


def test_explicit_entra_mode_in_write_block_is_not_inherited() -> None:
    parent: dict[str, object] = {"server": "sql.contoso.com", "database": "warehouse", "auth": "entra_msi"}
    write: dict[str, object] = {"user": "etl_writer", "password": "s3cret"}
    assert resolve_mssql_connection_string(write, parent=parent) == f"Server=sql.contoso.com;Database=warehouse;UID=etl_writer;PWD=s3cret;{_SECURE_TAIL}"
    assert "ActiveDirectoryMSI" in resolve_mssql_connection_string({}, parent=parent)


def test_sql_auth_inferred_and_explicit() -> None:
    expected = f"Server=sql.contoso.com;Database=warehouse;UID=etl;PWD=s3cret;{_SECURE_TAIL}"
    assert build_mssql_connection_string("sql.contoso.com", "warehouse", user="etl", password="s3cret") == expected  # noqa: S106 -- synthetic test credential
    assert build_mssql_connection_string("sql.contoso.com", "warehouse", auth="sql", user="etl", password="s3cret") == expected  # noqa: S106 -- synthetic test credential


@pytest.mark.parametrize(("auth", "user", "password"), [("sql", None, None), (None, "etl", None), (None, None, "s3cret"), ("sql", "", "s3cret"), ("sql", "  ", "s3cret"), ("sql", "etl", "")])
def test_sql_auth_requires_user_and_password(auth: MssqlAuth | None, user: str | None, password: str | None) -> None:
    with pytest.raises(ValueError, match="non-empty user and a non-empty password"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", auth=auth, user=user, password=password)


def test_sql_password_is_odbc_escaped() -> None:
    conn = build_mssql_connection_string("sql.contoso.com", "warehouse", user="etl", password="p;w}d=1{")  # noqa: S106 -- synthetic test credential
    assert conn == f"Server=sql.contoso.com;Database=warehouse;UID=etl;PWD={{p;w}}}}d=1{{}};{_SECURE_TAIL}"
    assert describe_mssql_target(conn) == "sql.contoso.com, database warehouse"


@pytest.mark.parametrize("password", ["a\x00b", "a\rb", "a\nb"])
def test_sql_password_rejects_control_characters(password: str) -> None:
    with pytest.raises(ValueError, match="NUL, CR, or LF"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", user="etl", password=password)


def test_integrated_auth() -> None:
    assert build_mssql_connection_string("sql.contoso.com", "warehouse", auth="integrated") == f"Server=sql.contoso.com;Database=warehouse;Trusted_Connection=yes;{_SECURE_TAIL}"
    with pytest.raises(ValueError, match="does not take a user or password"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", auth="integrated", user="etl", password="s3cret")  # noqa: S106 -- synthetic test credential


def test_unknown_auth_is_rejected() -> None:
    with pytest.raises(ValueError, match="auth must be one of"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", auth="kerberos")  # ty: ignore[invalid-argument-type]


def test_port_formatting() -> None:
    assert build_mssql_connection_string("sql.contoso.com", "warehouse", port=1433).startswith("Server=sql.contoso.com,1433;")
    assert build_mssql_connection_string("sql.contoso.com,14330", "warehouse", port=1433).startswith("Server=sql.contoso.com,14330;")


@pytest.mark.parametrize("port", [0, 65536, -1])
def test_port_out_of_range(port: int) -> None:
    with pytest.raises(ValueError, match="between 1 and 65535"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", port=port)


def test_port_must_be_int() -> None:
    with pytest.raises(TypeError, match="port must be an int"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", port=True)


@pytest.mark.parametrize(("server", "database"), [("", "warehouse"), ("  ", "warehouse"), ("sql.contoso.com", ""), ("sql.contoso.com", " ")])
def test_server_and_database_required(server: str, database: str) -> None:
    with pytest.raises(ValueError, match="must be a non-empty string"):
        build_mssql_connection_string(server, database)


@pytest.mark.parametrize("encrypt", ["yes", "strict", "no"])
def test_encrypt_values(encrypt: MssqlEncrypt) -> None:
    conn = build_mssql_connection_string("sql.contoso.com", "warehouse", encrypt=encrypt)
    assert f";Encrypt={encrypt};" in conn


def test_encrypt_rejects_unknown_value() -> None:
    with pytest.raises(ValueError, match="encrypt must be one of"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", encrypt="optional")  # ty: ignore[invalid-argument-type]


def test_trust_server_certificate() -> None:
    assert build_mssql_connection_string("sql.contoso.com", "warehouse").endswith(";TrustServerCertificate=no")
    assert build_mssql_connection_string("sql.contoso.com", "warehouse", trust_server_certificate=True).endswith(";TrustServerCertificate=yes")
    with pytest.raises(TypeError, match="must be a bool"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", trust_server_certificate="no")  # ty: ignore[invalid-argument-type]


def test_options_are_appended_and_quoted() -> None:
    conn = build_mssql_connection_string("sql.contoso.com", "warehouse", options={"ApplicationName": "contoso etl;v1", "MultiSubnetFailover": "yes"})
    assert conn.endswith(f"{_SECURE_TAIL};ApplicationName={{contoso etl;v1}};MultiSubnetFailover=yes")


@pytest.mark.parametrize(
    "key",
    ["encrypt", "Encrypt", "TrustServerCertificate", "TRUSTSERVERCERTIFICATE", "pwd", "PWD", "UID", "user", "Password", "Server", "Address", "Database", "Authentication", "Trusted_Connection", "DSN"],
)
def test_options_reject_reserved_keys(key: str) -> None:
    with pytest.raises(ValueError, match="would override"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", options={key: "x"})


@pytest.mark.parametrize("key", ["", "Application Name", "a;b", "a=b"])
def test_options_reject_malformed_keys(key: str) -> None:
    with pytest.raises(ValueError, match="letters, digits, and underscores"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", options={key: "x"})


def test_options_reject_control_characters_in_values() -> None:
    with pytest.raises(ValueError, match="NUL, CR, or LF"):
        build_mssql_connection_string("sql.contoso.com", "warehouse", options={"ApplicationName": "a\nEncrypt=no"})


def test_structured_keys_constant() -> None:
    assert frozenset({"server", "database", "port", "auth", "user", "password", "encrypt", "trust_server_certificate", "options"}) == MSSQL_STRUCTURED_KEYS


def test_resolve_legacy_connection_string() -> None:
    raw = "Server=sql.contoso.com;Database=warehouse;UID=etl;PWD=s3cret"
    assert resolve_mssql_connection_string({"kind": "mssql", "connection_string": raw}) == raw


@pytest.mark.parametrize("extra", sorted(MSSQL_STRUCTURED_KEYS))
def test_resolve_rejects_both_forms(extra: str) -> None:
    config: dict[str, object] = {"kind": "mssql", "connection_string": "Server=sql.contoso.com;Database=warehouse", extra: "x"}
    with pytest.raises(ValueError, match="both connection_string and"):
        resolve_mssql_connection_string(config)


@pytest.mark.parametrize(("raw", "error"), [("", ValueError), ("  ", ValueError), (5, TypeError)])
def test_resolve_rejects_bad_connection_string(raw: object, error: type[Exception]) -> None:
    with pytest.raises(error, match="connection_string must be"):
        resolve_mssql_connection_string({"connection_string": raw})


def test_resolve_structured() -> None:
    config: dict[str, object] = {
        "kind": "mssql",
        "server": "sql.contoso.com",
        "database": "warehouse",
        "port": "1433",
        "user": "etl",
        "password": "s3;cret",
        "encrypt": "strict",
        "trust_server_certificate": False,
        "options": {"ApplicationName": "contoso-etl", "MultiSubnetFailover": True, "ConnectRetryCount": 3},
        "ledger": "audit.ledger",
    }
    assert resolve_mssql_connection_string(config) == (
        "Server=sql.contoso.com,1433;Database=warehouse;UID=etl;PWD={s3;cret};Encrypt=strict;TrustServerCertificate=no;ApplicationName=contoso-etl;MultiSubnetFailover=yes;ConnectRetryCount=3"
    )


def test_resolve_structured_defaults_to_secure_entra() -> None:
    assert resolve_mssql_connection_string({"server": "sql.contoso.com", "database": "warehouse"}) == f"Server=sql.contoso.com;Database=warehouse;Authentication=ActiveDirectoryDefault;{_SECURE_TAIL}"


@pytest.mark.parametrize(("value", "expected"), [(True, "yes"), (False, "no"), ("true", "yes"), ("No", "no")])
def test_resolve_trust_server_certificate_spellings(value: object, expected: str) -> None:
    conn = resolve_mssql_connection_string({"server": "sql.contoso.com", "database": "warehouse", "trust_server_certificate": value})
    assert conn.endswith(f";TrustServerCertificate={expected}")


@pytest.mark.parametrize(("value", "expected"), [(True, "yes"), (False, "no"), ("strict", "strict")])
def test_resolve_encrypt_spellings(value: object, expected: str) -> None:
    conn = resolve_mssql_connection_string({"server": "sql.contoso.com", "database": "warehouse", "encrypt": value})
    assert f";Encrypt={expected};" in conn


@pytest.mark.parametrize(
    ("extra", "error", "match"),
    [
        ({"port": "14x3"}, ValueError, "port must be an integer"),
        ({"port": True}, ValueError, "port must be an integer"),
        ({"auth": "kerberos"}, ValueError, "auth must be one of"),
        ({"encrypt": "optional"}, ValueError, "encrypt must be one of"),
        ({"trust_server_certificate": "maybe"}, ValueError, "must be true or false"),
        ({"options": "ApplicationName=x"}, TypeError, "options must be a table"),
        ({"options": {"ApplicationName": 1.5}}, TypeError, "must be a string, integer, or bool"),
        ({"options": {"Encrypt": "no"}}, ValueError, "would override"),
        ({"user": 7, "password": "s3cret"}, TypeError, "user must be a string"),
        ({"server": 7}, TypeError, "server must be a string"),
    ],
)
def test_resolve_rejects_bad_structured_values(extra: dict[str, object], error: type[Exception], match: str) -> None:
    with pytest.raises(error, match=match):
        resolve_mssql_connection_string({"server": "sql.contoso.com", "database": "warehouse", **extra})


@pytest.mark.parametrize("config", [{}, {"kind": "mssql"}, {"server": "sql.contoso.com"}, {"database": "warehouse"}])
def test_resolve_needs_a_form(config: Mapping[str, object]) -> None:
    with pytest.raises(ValueError, match="needs either connection_string, or server and database"):
        resolve_mssql_connection_string(config)


_PARENT: dict[str, object] = {
    "kind": "mssql",
    "server": "sql.contoso.com",
    "database": "warehouse",
    "port": 1433,
    "encrypt": "strict",
    "trust_server_certificate": True,
    "options": {"ApplicationName": "contoso-etl"},
    "user": "reader",
    "password": "r3ader",
}


def test_resolve_write_block_inherits_target_and_tls_but_not_credentials() -> None:
    write: dict[str, object] = {"user": "writer", "password": "wr1ter", "ledger": "audit.ledger"}
    assert resolve_mssql_connection_string(write, parent=_PARENT) == (
        "Server=sql.contoso.com,1433;Database=warehouse;UID=writer;PWD=wr1ter;Encrypt=strict;TrustServerCertificate=yes;ApplicationName=contoso-etl"
    )


def test_resolve_write_block_overrides_auth_and_inherited_fields() -> None:
    write: dict[str, object] = {"auth": "entra", "database": "staging", "trust_server_certificate": False, "options": {"MultiSubnetFailover": "yes"}}
    assert resolve_mssql_connection_string(write, parent=_PARENT) == (
        "Server=sql.contoso.com,1433;Database=staging;Authentication=ActiveDirectoryDefault;Encrypt=strict;TrustServerCertificate=no;MultiSubnetFailover=yes"
    )


def test_resolve_block_without_connection_keys_uses_parent() -> None:
    assert resolve_mssql_connection_string({"ledger": "audit.ledger"}, parent=_PARENT) == resolve_mssql_connection_string(_PARENT)
    legacy = {"connection_string": "Server=sql.contoso.com;Database=warehouse"}
    assert resolve_mssql_connection_string({"ledger": "audit.ledger"}, parent=legacy) == legacy["connection_string"]


def test_resolve_block_connection_string_ignores_parent() -> None:
    assert resolve_mssql_connection_string({"connection_string": "Server=other.contoso.com;Database=w"}, parent=_PARENT) == "Server=other.contoso.com;Database=w"


def test_resolve_structured_block_under_legacy_parent_needs_target() -> None:
    with pytest.raises(ValueError, match="on the block or its parent"):
        resolve_mssql_connection_string({"user": "writer", "password": "wr1ter"}, parent={"connection_string": "Server=sql.contoso.com;Database=warehouse"})


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("Server=tcp:sql.contoso.com,1433;Database=warehouse;UID=etl;PWD=s3cret", "tcp:sql.contoso.com,1433, database warehouse"),
        ("DRIVER={ODBC Driver 18 for SQL Server};SERVER=sql.contoso.com;PWD={s3;cret}};x};DATABASE=warehouse", "sql.contoso.com, database warehouse"),
        ("Data Source=sql.contoso.com; Initial Catalog = warehouse ;Password=s3cret", "sql.contoso.com, database warehouse"),
        ("Addr={sql.contoso.com};Database={ware;house}", "sql.contoso.com, database ware;house"),
        ("PWD=s3cret", "<unknown>, database <unknown>"),
        ("Server=sql.contoso.com;PWD={s3cret", "sql.contoso.com, database <unknown>"),
        ("garbage s3cret", "<unknown>, database <unknown>"),
        ({"server": "sql.contoso.com", "database": "warehouse", "port": 1433, "user": "etl", "password": "s3cret"}, "sql.contoso.com,1433, database warehouse"),
        ({"server": "sql.contoso.com,14330", "database": "warehouse", "port": 1433}, "sql.contoso.com,14330, database warehouse"),
        ({"connection_string": "Server=sql.contoso.com;Database=warehouse;PWD=s3cret"}, "sql.contoso.com, database warehouse"),
        ({"user": "etl", "password": "s3cret"}, "<unknown>, database <unknown>"),
    ],
)
def test_describe_target_never_leaks_credentials(target: Mapping[str, object] | str, expected: str) -> None:
    described = describe_mssql_target(target)
    assert described == expected
    assert "s3cret" not in described
    assert "etl" not in described.split(",")[0]


def test_describe_built_connection_string() -> None:
    conn = build_mssql_connection_string("sql.contoso.com", "warehouse", port=1433, user="etl", password="s3cret;}")  # noqa: S106 -- synthetic test credential
    assert describe_mssql_target(conn) == "sql.contoso.com,1433, database warehouse"
