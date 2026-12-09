"""Golden fixtures: payloads written by v0.1 writers must keep parsing, and additive v0.2+ fields must be ignored."""

import json
from pathlib import Path

import pytest

from fi_job_contract import KNOWN_PHASES, PodState, classify_pod, dump_manifest, load_manifest, load_manifest_partial, parse_termination_status

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> dict[str, object]:
    loaded: object = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return {str(key): value for key, value in loaded.items()}


def _jobs(manifest: dict[str, object]) -> list[dict[str, object]]:
    jobs = manifest["jobs"]
    assert isinstance(jobs, list)
    return [{str(key): value for key, value in job.items()} for job in jobs if isinstance(job, dict)]


def test_golden_termination_status_v1_parses() -> None:
    raw = (FIXTURES / "termination_status_v1.json").read_text(encoding="utf-8")
    status = parse_termination_status(raw)
    assert status is not None
    assert (status.framework, status.job, status.phase, status.outcome, status.exit_code, status.side_effects) == ("etl-framework", "prep_prices", "done", "not_ready", 3, "none")
    assert json.loads(status.to_json()) == json.loads(raw)


def test_termination_status_ignores_unknown_additive_keys() -> None:
    payload = _fixture("termination_status_v1.json")
    payload["attempt"] = 2
    payload["metrics"] = {"rows": 10}
    status = parse_termination_status(json.dumps(payload))
    assert status is not None
    assert status.outcome == "not_ready"


_FRAMEWORKS = ["job-framework", "trellis", "etl-framework", "contoso-dbt-runner"]
"""The current frameworks, the legacy `etl-framework` name, and one no reader has heard of."""


@pytest.mark.parametrize("framework", _FRAMEWORKS)
def test_termination_status_accepts_open_framework(framework: str) -> None:
    payload = _fixture("termination_status_v1.json")
    payload["framework"] = framework
    status = parse_termination_status(json.dumps(payload))
    assert status is not None
    assert status.framework == framework


@pytest.mark.parametrize(("written", "expected"), [("none", "unknown"), ("unknown", "unknown"), ("partial", "partial"), ("committed", "committed")])
def test_unknown_phase_is_accepted_and_never_claims_no_side_effects(written: str, expected: str) -> None:
    raw = json.dumps({"schema_version": 1, "framework": "trellis", "job": "m", "phase": "validating", "side_effects": written})
    status = parse_termination_status(raw)
    assert status is not None
    assert "validating" not in KNOWN_PHASES
    assert status.phase == "validating"
    assert status.side_effects == expected


def test_unknown_phase_disruption_is_not_auto_retried() -> None:
    raw = json.dumps({"schema_version": 1, "framework": "trellis", "job": "m", "phase": "validating", "side_effects": "none"})
    verdict = classify_pod(PodState(disruption_target=True, termination_message=raw), retry_safe=False)
    assert verdict.action == "fail"


def test_unknown_status_schema_version_is_rejected() -> None:
    payload = _fixture("termination_status_v1.json")
    payload["schema_version"] = 2
    assert parse_termination_status(json.dumps(payload)) is None


def test_golden_manifest_v2_round_trips() -> None:
    raw = (FIXTURES / "manifest_v2.json").read_text(encoding="utf-8")
    manifest = load_manifest(raw)
    assert [job.name for job in manifest.jobs] == ["prep_prices", "taxable_sma"]
    assert json.loads(dump_manifest(manifest)) == json.loads(raw)


def test_manifest_ignores_unknown_keys_and_accepts_open_vocabulary() -> None:
    payload = _fixture("manifest_v2.json")
    payload["generated_by"] = "contoso-ci"
    payload["framework"] = "contoso-dbt-runner"
    jobs = _jobs(payload)
    jobs[0]["priority_class"] = "batch-high"
    jobs[0]["compute_profile"] = "gpu-xl"
    jobs[0]["partitioning"] = "hourly"
    jobs[0]["date_arg"] = "--window"
    jobs[0]["framework"] = "contoso-dbt-runner"
    jobs[0]["args"] = ["etl", "run", "prep_prices"]
    meta = jobs[0]["meta"]
    assert isinstance(meta, dict)
    jobs[0]["meta"] = {**meta, "escalation": "pager"}
    payload["jobs"] = jobs
    manifest = load_manifest(json.dumps(payload))
    job = manifest.jobs[0]
    assert manifest.framework == "contoso-dbt-runner"
    assert (job.framework, job.compute_profile, job.partitioning, job.date_arg, job.args[0]) == ("contoso-dbt-runner", "gpu-xl", "hourly", "--window", "etl")
    assert "priority_class" not in dump_manifest(manifest)


@pytest.mark.parametrize("framework", _FRAMEWORKS)
def test_manifest_accepts_open_framework(framework: str) -> None:
    payload = _fixture("manifest_v2.json")
    payload["framework"] = framework
    jobs = _jobs(payload)
    jobs[0]["framework"] = framework
    payload["jobs"] = jobs
    manifest = load_manifest(json.dumps(payload))
    assert (manifest.framework, manifest.jobs[0].framework) == (framework, framework)


@pytest.mark.parametrize(("key", "value"), [("compute_profile", ""), ("partitioning", " "), ("framework", ""), ("date_arg", "")])
def test_manifest_rejects_empty_open_strings(key: str, value: str) -> None:
    payload = _fixture("manifest_v2.json")
    jobs = _jobs(payload)
    jobs[0][key] = value
    payload["jobs"] = jobs
    with pytest.raises(ValueError, match=r"must not be empty|non-empty"):
        load_manifest(json.dumps(payload))


def test_load_manifest_partial_keeps_valid_jobs_and_reports_broken_ones() -> None:
    payload = _fixture("manifest_v2.json")
    jobs = _jobs(payload)
    payload["jobs"] = [jobs[0], {**jobs[0], "name": "broken_job", "retry_safe": "yes"}, jobs[1], ["not", "a", "job"]]
    raw = json.dumps(payload)

    with pytest.raises(TypeError, match="retry_safe"):
        load_manifest(raw)

    manifest, errors = load_manifest_partial(raw)
    assert [job.name for job in manifest.jobs] == ["prep_prices", "taxable_sma"]
    assert [(error.index, error.name) for error in errors] == [(1, "broken_job"), (3, None)]
    assert "retry_safe" in errors[0].error


def test_load_manifest_partial_still_rejects_unsupported_header() -> None:
    payload = _fixture("manifest_v2.json")
    payload["schema_version"] = "3"
    with pytest.raises(ValueError, match="schema_version"):
        load_manifest_partial(json.dumps(payload))
    payload["schema_version"] = "2"
    payload["contract_version"] = 9
    with pytest.raises(ValueError, match="contract_version"):
        load_manifest_partial(json.dumps(payload))
