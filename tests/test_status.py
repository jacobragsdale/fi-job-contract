from pathlib import Path

import pytest

from fi_job_contract import (
    EXIT_INVALID_DATA,
    EXIT_NOT_READY,
    EXIT_OK,
    EXIT_UNAVAILABLE,
    MAX_TERMINATION_BYTES,
    TERMINATION_LOG_ENV,
    TerminationStatus,
    TerminationTracker,
    parse_termination_status,
    write_status,
)
from fi_job_contract.exit_codes import SideEffects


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


def _written(target: Path) -> TerminationStatus:
    status = parse_termination_status(target.read_text(encoding="utf-8"))
    assert status is not None
    return status


def test_tracker_writes_each_phase_and_finishes_committed(tmp_path: Path) -> None:
    target = tmp_path / "termination-log"
    tracker = TerminationTracker(framework="job-framework", job="prices", partition="2026-12-05", path=target)
    assert (tracker.start().phase, _written(target).phase) == ("started", "started")
    loaded = tracker.mark_loaded("r1")
    assert (loaded.phase, loaded.side_effects, loaded.run_id) == ("loaded", "none", "r1")
    publishing = tracker.mark_publishing()
    assert (publishing.phase, publishing.side_effects) == ("publishing", "unknown")
    done = tracker.finish(side_effects="committed", summary="1,204 rows")
    assert _written(target) == done == tracker.status
    assert (done.phase, done.outcome, done.exit_code, done.side_effects, done.run_id, done.partition) == ("done", "ok", EXIT_OK, "committed", "r1", "2026-12-05")


def test_tracker_soft_outcome_before_publishing_reports_no_side_effects(tmp_path: Path) -> None:
    tracker = TerminationTracker(framework="trellis", job="income", path=tmp_path / "log")
    tracker.start()
    done = tracker.finish("not_ready", summary="upstream not landed")
    assert (done.outcome, done.exit_code, done.side_effects) == ("not_ready", EXIT_NOT_READY, "none")


@pytest.mark.parametrize(("claimed", "expected"), [(None, "unknown"), ("none", "unknown"), ("partial", "partial")])
def test_fail_after_publishing_never_downgrades_side_effects(tmp_path: Path, claimed: SideEffects | None, expected: SideEffects) -> None:
    target = tmp_path / "termination-log"
    tracker = TerminationTracker(framework="job-framework", job="prices", path=target, recover_cmd="job resume prices --run-id r1")
    tracker.mark_loaded("r1")
    tracker.mark_publishing()
    failed = tracker.fail(side_effects=claimed, summary="lost connection")
    assert _written(target) == failed
    assert (failed.phase, failed.outcome, failed.exit_code, failed.side_effects) == ("done", "error", 1, expected)
    assert (failed.run_id, failed.recover_cmd) == ("r1", "job resume prices --run-id r1")


def test_partial_side_effects_survive_a_later_generic_failure(tmp_path: Path) -> None:
    tracker = TerminationTracker(framework="job-framework", job="prices", path=tmp_path / "log")
    tracker.mark_publishing()
    tracker.fail(EXIT_INVALID_DATA, side_effects="partial", recover_cmd="job resume prices")
    failed = tracker.fail()
    assert (failed.side_effects, failed.recover_cmd) == ("partial", "job resume prices")


def test_fail_before_publishing_reports_no_side_effects(tmp_path: Path) -> None:
    tracker = TerminationTracker(framework="job-framework", job="prices", path=tmp_path / "log")
    tracker.mark_loaded("r1")
    failed = tracker.fail(EXIT_UNAVAILABLE, summary="warehouse down")
    assert (failed.outcome, failed.side_effects, failed.run_id) == ("unavailable", "none", "r1")
