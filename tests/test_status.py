from pathlib import Path

import pytest

from fi_job_contract import EXIT_NOT_READY, EXIT_OK, EXIT_UNAVAILABLE, MAX_TERMINATION_BYTES, TERMINATION_LOG_ENV, TerminationStatus, parse_termination_status, write_status


def test_phase_status_round_trips_and_truncates_utf8_bytes(tmp_path: Path) -> None:
    target = tmp_path / "termination-log"
    started = TerminationStatus(framework="etl-framework", job="prices", phase="started", side_effects="none", run_id="r1", partition="2026-12-05")
    assert write_status(started, path=target) is True
    assert parse_termination_status(target.read_text(encoding="utf-8")) == started

    # Overwrite with a done payload carrying a huge multibyte summary; byte cap must hold.
    huge = "é" * 5000
    done = TerminationStatus(framework="etl-framework", job="prices", phase="done", outcome="ok", exit_code=EXIT_OK, side_effects="committed", run_id="r1", partition="2026-12-05", summary=huge)
    assert write_status(done, path=target) is True
    raw = target.read_text(encoding="utf-8").strip()
    assert len(raw.encode("utf-8")) <= MAX_TERMINATION_BYTES
    parsed = parse_termination_status(raw)
    assert parsed is not None
    assert parsed.phase == "done"
    assert parsed.exit_code == EXIT_OK
    assert parsed.summary.endswith("...")


def test_status_rejects_mismatched_done_fields() -> None:
    with pytest.raises(ValueError, match="requires both outcome and exit_code"):
        TerminationStatus(framework="etl-framework", job="prices", phase="done", side_effects="none")
    with pytest.raises(ValueError, match="expects exit_code=3"):
        TerminationStatus(framework="etl-framework", job="prices", phase="done", outcome="not_ready", exit_code=EXIT_UNAVAILABLE, side_effects="none")


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        "{not json",
        "[]",
        '{"schema_version": 99, "framework": "etl-framework", "job": "j", "phase": "started", "side_effects": "none"}',
        '{"schema_version": true, "framework": "etl-framework", "job": "j", "phase": "started", "side_effects": "none"}',
        '{"schema_version": 1, "framework": "", "job": "j", "phase": "started", "side_effects": "none"}',
        '{"schema_version": 1, "framework": "etl-framework", "job": "j", "phase": "", "side_effects": "none"}',
        '{"schema_version": 1, "framework": "etl-framework", "job": "j", "phase": "started", "side_effects": "maybe"}',
        '{"schema_version": 1, "framework": "etl-framework", "job": "j", "phase": "done", "outcome": "not_ready", "exit_code": 4, "side_effects": "none"}',
        '{"schema_version": 1, "framework": "etl-framework", "job": "j", "phase": "done", "outcome": "not_ready", "exit_code": true, "side_effects": "none"}',
    ],
)
def test_parse_rejects_invalid_or_mismatched_payloads(raw: str | None) -> None:
    assert parse_termination_status(raw) is None


def test_write_status_uses_env_var_and_noops_when_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "status.json"
    monkeypatch.setenv(TERMINATION_LOG_ENV, str(target))
    status = TerminationStatus(framework="trellis", job="income", phase="done", outcome="not_ready", exit_code=EXIT_NOT_READY, side_effects="none")
    assert write_status(status) is True
    assert parse_termination_status(target.read_text(encoding="utf-8")) == status

    monkeypatch.setenv(TERMINATION_LOG_ENV, "")
    assert write_status(status) is False
