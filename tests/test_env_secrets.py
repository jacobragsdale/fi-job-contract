import pytest

from fi_job_contract import extract_env_vars, is_secret_var


@pytest.mark.parametrize("var_name", ["ORACLE_PWD", "ORACLE_DSN", "DB_CONN", "FOO", "WEBHOOK_URL", "API_KEY_HOST", "SESSION_DIR", "CONNECTION_STRING", "SIGNING_PATH"])
def test_unknown_or_sensitive_vars_are_secret_by_default(var_name: str) -> None:
    assert is_secret_var(var_name) is True


@pytest.mark.parametrize("var_name", ["ETL_ENVIRONMENT", "TRELLIS_ENVIRONMENT", "FI_ENVIRONMENT", "TZ", "WAREHOUSE_HOST", "WAREHOUSE_PORT", "SNAPSHOT_ROOT", "ALERTS_CHANNEL", "WORKER_TIMEOUT_S"])
def test_known_safe_vars_are_not_secret(var_name: str) -> None:
    assert is_secret_var(var_name) is False


def test_safe_leaf_key_makes_unknown_var_plain_but_indicators_win() -> None:
    assert is_secret_var("FOO", key_path="sources.warehouse.host") is False
    assert is_secret_var("FOO", key_path="sources.warehouse.password") is True
    assert is_secret_var("ORACLE_PWD", key_path="sources.warehouse.host") is True
    assert is_secret_var("WAREHOUSE_HOST", key_path="sources.warehouse.connection_string") is True
    assert is_secret_var("FOO", key_path="alerting.notifiers.slack.webhook_url") is True


def test_explicit_allowlist_overrides_everything() -> None:
    assert is_secret_var("ORACLE_DSN", key_path="sources.oracle.dsn", extra_non_secret_vars={"ORACLE_DSN"}) is False


def test_extract_env_vars_partitions_and_secret_wins() -> None:
    config = {
        "snapshot_root": "${SNAPSHOT_ROOT}",
        "sources": {
            "warehouse": {"kind": "mssql", "host": "${WAREHOUSE_HOST}", "connection_string": "Server=${WAREHOUSE_HOST};Pwd=${WAREHOUSE_PWD}"},
            "feeds": {"kind": "file", "root": "${FEEDS_ROOT}", "paths": ("${FEEDS_ROOT}/a", "${MYSTERY}")},
        },
        "alerting": [{"webhook_url": "${SLACK_WEBHOOK}"}, {"default_channel": "${ALERTS_CHANNEL}"}],
        "port": 1433,
    }
    env_vars, secret_vars = extract_env_vars(config)
    assert env_vars == {"SNAPSHOT_ROOT", "FEEDS_ROOT", "ALERTS_CHANNEL"}
    assert secret_vars == {"WAREHOUSE_HOST", "WAREHOUSE_PWD", "MYSTERY", "SLACK_WEBHOOK"}

    env_vars, secret_vars = extract_env_vars(config, extra_non_secret_vars=("MYSTERY",))
    assert "MYSTERY" in env_vars
    assert "MYSTERY" not in secret_vars
