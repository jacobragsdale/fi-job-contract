import pytest

from fi_job_contract import SAFE_NON_SECRET_VARS, extract_env_vars, is_secret_var


@pytest.mark.parametrize("var_name", ["ORACLE_PWD", "ORACLE_DSN", "DB_CONN", "FOO", "WEBHOOK_URL", "API_KEY_HOST", "SESSION_DIR", "CONNECTION_STRING", "SIGNING_PATH"])
def test_unknown_or_sensitive_vars_are_secret_by_default(var_name: str) -> None:
    assert is_secret_var(var_name) is True


@pytest.mark.parametrize(
    "var_name",
    [
        "FI_ENVIRONMENT",
        "FI_ENVIRONMENTS",
        "JOB_FRAMEWORK_SNAPSHOT_ROOT",
        "JOB_FRAMEWORK_LOG_LEVEL",
        "JOB_FRAMEWORK_LOG_FORMAT",
        "JOB_FRAMEWORK_GIT_SHA",
        "JOB_FRAMEWORK_IMAGE",
        "JOB_FRAMEWORK_PACKAGE_INDEX",
        "TRELLIS_ENVIRONMENT",
        "ETL_ENVIRONMENT",
        "TZ",
        "WAREHOUSE_HOST",
        "WAREHOUSE_PORT",
        "SNAPSHOT_ROOT",
        "ALERTS_CHANNEL",
        "WORKER_TIMEOUT_S",
    ],
)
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


def test_legacy_etl_vars_are_not_named_but_unknown_job_framework_vars_stay_secret() -> None:
    assert not any(name.startswith("ETL_") for name in SAFE_NON_SECRET_VARS)
    assert is_secret_var("JOB_FRAMEWORK_SIGNING_KEY") is True
    assert is_secret_var("JOB_FRAMEWORK_TELEMETRY") is True
    assert is_secret_var("JOB_FRAMEWORK_PACKAGE_INDEX", key_path="index.password") is True
