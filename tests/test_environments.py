from pathlib import Path

import pytest

from fi_job_contract import FI_ENVIRONMENTS_ENV, environment_base_dir, read_environment_section, read_environment_text, resolve_environments_location, resolve_snapshot_root, substitute_env_vars

_TOML = """
[environments.prod]
snapshot_root = "${SNAPSHOT_ROOT}"
data = ["mock/warehouse"]
provider = "project_one"

[environments.prod.providers]
prices = "project_two"
curves = { primary = "project_one", shadow = "project_two" }

[environments.prod.sources.warehouse]
kind = "mssql"
connection_string = "${WAREHOUSE_CONNECTION_STRING}"

[environments.prod.sources.snowflake]
kind = "contoso_adapters.snowflake:SnowflakeSource"

[environments.prod.destinations.targets]
kind = "mssql-table"
table = "staging.targets"

[environments.prod.destinations.local_dev]
kind = "parquet-table"
root = "local_tables"

[environments.prod.destinations.skipped]
kind = "noop"

[environments.prod.alerting.notifiers.slack]
kind = "slack"
webhook_url = "${SLACK_WEBHOOK_URL}"
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "environments.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_resolve_location_precedence() -> None:
    environ = {FI_ENVIRONMENTS_ENV: "/etc/contoso/environments.toml", "ETL_ENVIRONMENTS": "local.toml"}
    assert resolve_environments_location("explicit.toml", env_var_names=("ETL_ENVIRONMENTS",), environ=environ) == "explicit.toml"
    assert resolve_environments_location(None, env_var_names=("ETL_ENVIRONMENTS",), environ=environ) == "/etc/contoso/environments.toml"
    assert resolve_environments_location(None, env_var_names=("ETL_ENVIRONMENTS",), environ={FI_ENVIRONMENTS_ENV: " ", "ETL_ENVIRONMENTS": "local.toml"}) == "local.toml"
    assert resolve_environments_location(None, env_var_names=("TRELLIS_ENVIRONMENTS",), environ={}) is None


def test_read_section_keeps_vars_and_validates_kinds(tmp_path: Path) -> None:
    path = _write(tmp_path, _TOML)
    section = read_environment_section("environments.toml", "prod", relative_to=tmp_path)
    assert section.file == str(path)
    assert section.snapshot_root == "${SNAPSHOT_ROOT}"
    assert section.sources["warehouse"]["connection_string"] == "${WAREHOUSE_CONNECTION_STRING}"
    assert section.destinations["targets"]["kind"] == "mssql-table"
    assert section.data == ("mock/warehouse",)
    assert section.provider == "project_one"
    assert section.providers["prices"] == "project_two"
    assert isinstance(section.alerting["notifiers"], dict)


def test_unknown_section_key_fails_loudly(tmp_path: Path) -> None:
    path = _write(tmp_path, '[environments.prod.proivders]\nprices = "project_two"\n')
    with pytest.raises(ValueError, match=r"unknown keys \['proivders'\]"):
        read_environment_section(str(path), "prod")


@pytest.mark.parametrize(
    ("text", "error", "match"),
    [
        ('[environments.prod.sources.x]\nkind = "postgres"\n', ValueError, "kind 'postgres'"),
        ('[environments.prod.destinations.x]\nkind = "mssql-view"\n', ValueError, "kind 'mssql-view'"),
        ("[environments.prod.sources.x]\nhost = 'h'\n", TypeError, "string 'kind'"),
        ("[environments.prod.sources]\nx = 1\n", TypeError, "string 'kind'"),
        ("[environments.prod]\ndata = 'mock'\n", TypeError, "data"),
        ("[environments.prod]\nprovider = 1\n", TypeError, "provider"),
        ("[environments.prod\n", ValueError, "not valid TOML"),
    ],
)
def test_invalid_sections_raise(tmp_path: Path, text: str, error: type[Exception], match: str) -> None:
    path = _write(tmp_path, text)
    with pytest.raises(error, match=match):
        read_environment_section(str(path), "prod")


def test_missing_environment_names_the_hint(tmp_path: Path) -> None:
    path = _write(tmp_path, _TOML)
    with pytest.raises(LookupError, match="set ETL_ENVIRONMENT to one of them"):
        read_environment_section(str(path), "qa", env_var_hint="ETL_ENVIRONMENT")


def test_read_text_from_package_resource_and_missing_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = tmp_path / "contoso_envs"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "environments.toml").write_text(_TOML, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    section = read_environment_section("contoso_envs:environments.toml", "prod")
    assert section.file == "contoso_envs:environments.toml"
    assert environment_base_dir("contoso_envs:environments.toml") == package
    assert "warehouse" in section.sources

    with pytest.raises(FileNotFoundError, match=r"CONTOSO_ENVIRONMENTS=contoso_missing_pkg:environments\.toml"):
        read_environment_text("contoso_missing_pkg:environments.toml", label="CONTOSO_ENVIRONMENTS")
    with pytest.raises(FileNotFoundError, match=r"no missing\.toml in package contoso_envs"):
        read_environment_text("contoso_envs:missing.toml")
    with pytest.raises(FileNotFoundError, match="there is no file"):
        read_environment_text("missing.toml", relative_to=tmp_path)


def test_windows_drive_letter_is_a_path_not_a_package() -> None:
    with pytest.raises(FileNotFoundError, match="there is no file"):
        read_environment_text("C:\\contoso\\environments.toml")


def test_keyvault_string_and_table_forms(tmp_path: Path) -> None:
    url = "https://kv-contoso-quant-ro.vault.azure.net"
    path = _write(tmp_path, f'[environments.prod]\nkeyvault = "{url}"\n')
    assert read_environment_section(str(path), "prod").keyvault == url

    table_toml = f'[environments.prod.keyvault]\nurl = "{url}"\n[environments.prod.keyvault.secrets]\nWAREHOUSE_PWD = "wh-ro-pwd"\n'
    path = _write(tmp_path, table_toml)
    assert read_environment_section(str(path), "prod").keyvault == {"url": url, "secrets": {"WAREHOUSE_PWD": "wh-ro-pwd"}}

    for bad, exc, match in [
        ('[environments.prod]\nkeyvault = ""\n', TypeError, "non-empty URL"),
        ("[environments.prod]\nkeyvault = 123\n", TypeError, "URL string or a table"),
        ('[environments.prod.keyvault]\nurl = "https://kv.example"\nextra = 1\n', ValueError, "unknown keys"),
        ("[environments.prod.keyvault]\nsecrets = {}\n", TypeError, "requires a non-empty string 'url'"),
        ('[environments.prod.keyvault]\nurl = "https://kv.example"\n[environments.prod.keyvault.secrets]\nA = 1\n', TypeError, "must be a non-empty string"),
    ]:
        path = _write(tmp_path, bad)
        with pytest.raises(exc, match=match):
            read_environment_section(str(path), "prod")


def test_substitute_env_vars_is_recursive_and_names_missing_vars() -> None:
    value = {"conn": "Server=${HOST};Pwd=${PWD_X}", "list": ["${HOST}"], "tuple": ("${HOST}",), "port": 1433}
    environ = {"HOST": "db.contoso.com", "PWD_X": "s3cret"}
    assert substitute_env_vars(value, where="test", environ=environ) == {"conn": "Server=db.contoso.com;Pwd=s3cret", "list": ["db.contoso.com"], "tuple": ("db.contoso.com",), "port": 1433}
    with pytest.raises(LookupError, match=r"test needs \$\{PWD_X\}"):
        substitute_env_vars(value, where="test", environ={"HOST": "h"})


def test_substitute_env_vars_names_every_missing_var_once() -> None:
    value = {"user": "${WRITE_USER}", "password": "${WRITE_PWD}", "again": ["${WRITE_PWD}"]}
    with pytest.raises(LookupError, match=r"warehouse.write needs \$\{WRITE_USER\}, \$\{WRITE_PWD\}, which are not set"):
        substitute_env_vars(value, where="warehouse.write", environ={})


def test_substitute_env_vars_skip_keys_keeps_write_block_unresolved() -> None:
    source = {"server": "${HOST}", "write": {"user": "etl_writer", "password": "${WAREHOUSE_WRITE_PWD}"}}
    resolved = substitute_env_vars(source, where="warehouse", environ={"HOST": "sql.contoso.com"}, skip_keys=("write",))
    assert resolved == {"server": "sql.contoso.com", "write": {"user": "etl_writer", "password": "${WAREHOUSE_WRITE_PWD}"}}
    with pytest.raises(LookupError, match=r"WAREHOUSE_WRITE_PWD"):
        substitute_env_vars(source, where="warehouse", environ={"HOST": "sql.contoso.com"})


def test_resolve_snapshot_root_precedence() -> None:
    environ = {"SNAPSHOT_ROOT": "abfs://snapshots@contoso"}
    toml_root = "${SNAPSHOT_ROOT}/prod"
    assert resolve_snapshot_root(explicit="/cli", env_var_value="/env", environment_snapshot_root=toml_root, fallback="./snapshots", environ=environ) == "/cli"
    assert resolve_snapshot_root(explicit=" ", env_var_value="/env", environment_snapshot_root=toml_root, fallback="./snapshots", environ=environ) == "/env"
    assert resolve_snapshot_root(env_var_value="", environment_snapshot_root=toml_root, fallback="./snapshots", environ=environ) == "abfs://snapshots@contoso/prod"
    assert resolve_snapshot_root(fallback="./snapshots", environ=environ) == "./snapshots"
    assert resolve_snapshot_root(environ=environ) is None
    with pytest.raises(LookupError, match=r"prod snapshot_root needs \$\{SNAPSHOT_ROOT\}"):
        resolve_snapshot_root(environment_snapshot_root="${SNAPSHOT_ROOT}", environ={}, where="prod snapshot_root")
