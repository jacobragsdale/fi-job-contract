import pytest

from fi_job_contract import EXIT_ERROR, EXIT_INVALID_DATA, EXIT_NOT_READY, EXIT_OK, EXIT_PARTIAL_PUBLISH, EXIT_PARTIAL_REJECTED, EXIT_UNAVAILABLE, EXIT_USAGE, PodState, TerminationStatus, classify_pod


def _msg(status: TerminationStatus) -> str:
    return status.to_json()


@pytest.mark.parametrize(
    ("pod", "retry_safe", "expected_action", "expected_category"),
    [
        # 1. Pod vanished (404 at re-entry)
        (PodState(vanished=True), True, "retry", "pod_vanished"),
        (PodState(vanished=True), False, "fail", "pod_vanished"),
        # 2. DisruptionTarget=True (node-pressure eviction / drain)
        (PodState(disruption_target=True, termination_message=_msg(TerminationStatus(framework="trellis", job="m", phase="loaded", side_effects="none"))), False, "retry", "pod_disrupted"),
        (PodState(disruption_target=True, termination_message=_msg(TerminationStatus(framework="trellis", job="m", phase="publishing", side_effects="unknown"))), False, "fail", "pod_disrupted"),
        (PodState(disruption_target=True, termination_message=_msg(TerminationStatus(framework="etl-framework", job="j", phase="publishing", side_effects="unknown"))), True, "retry", "pod_disrupted"),
        # 3. Evicted WITHOUT DisruptionTarget -> ephemeral-storage / emptyDir exceeded -> fail fast
        (PodState(pod_reason="Evicted"), True, "fail", "ephemeral_storage_evicted"),
        # 4. Startup image pull errors -> retry
        (PodState(waiting_reason="ImagePullBackOff"), False, "retry", "image_pull_error"),
        (PodState(waiting_reason="ErrImagePull"), False, "retry", "image_pull_error"),
        # 5. Missing ConfigMap / Secret -> fail fast
        (PodState(waiting_reason="CreateContainerConfigError"), True, "fail", "container_config_error"),
        # 6. OOMKilled -> fail fast
        (PodState(terminated_reason="OOMKilled", exit_code=137), True, "fail", "oom_killed"),
        # 7. 137 without OOMKilled -> SIGKILL after grace period (disruption)
        (PodState(exit_code=137, termination_message=_msg(TerminationStatus(framework="etl-framework", job="j", phase="started", side_effects="none"))), False, "retry", "pod_disrupted"),
        (PodState(exit_code=137), False, "fail", "pod_disrupted"),
        # 8. 143 without DisruptionTarget -> timeout or manual cancel -> fail fast
        (PodState(exit_code=143), True, "fail", "terminated_sigterm"),
        # 9. Clean exit 0 succeeds even if termination log was lost
        (PodState(exit_code=EXIT_OK), False, "succeed", "ok"),
        # 10. Soft outcomes require matching TerminationStatus payload
        (
            PodState(exit_code=EXIT_NOT_READY, termination_message=_msg(TerminationStatus(framework="etl-framework", job="j", phase="done", outcome="not_ready", exit_code=3, side_effects="none"))),
            False,
            "reschedule",
            "not_ready",
        ),
        (PodState(exit_code=EXIT_NOT_READY, termination_message=None), True, "fail", "unclassified_error"),
        (
            PodState(exit_code=EXIT_UNAVAILABLE, termination_message=_msg(TerminationStatus(framework="trellis", job="m", phase="done", outcome="unavailable", exit_code=4, side_effects="none"))),
            False,
            "retry",
            "unavailable",
        ),
        (
            PodState(
                exit_code=EXIT_UNAVAILABLE, termination_message=_msg(TerminationStatus(framework="etl-framework", job="j", phase="done", outcome="unavailable", exit_code=4, side_effects="partial"))
            ),
            True,
            "fail",
            "partial_publish",
        ),
        (PodState(exit_code=EXIT_UNAVAILABLE, termination_message=None), True, "fail", "unclassified_error"),
        (
            PodState(
                exit_code=EXIT_PARTIAL_REJECTED,
                termination_message=_msg(TerminationStatus(framework="trellis", job="m", phase="done", outcome="partial_rejected", exit_code=7, side_effects="committed")),
            ),
            False,
            "succeed_warn",
            "partial_rejected",
        ),
        (PodState(exit_code=EXIT_PARTIAL_REJECTED, termination_message=None), False, "fail", "unclassified_error"),
        # Hard failure codes always fail fast
        (
            PodState(
                exit_code=EXIT_INVALID_DATA, termination_message=_msg(TerminationStatus(framework="etl-framework", job="j", phase="done", outcome="invalid_data", exit_code=5, side_effects="none"))
            ),
            True,
            "fail",
            "invalid_data",
        ),
        (
            PodState(
                exit_code=EXIT_PARTIAL_PUBLISH,
                termination_message=_msg(TerminationStatus(framework="etl-framework", job="j", phase="done", outcome="partial_publish", exit_code=6, side_effects="partial")),
            ),
            True,
            "fail",
            "partial_publish",
        ),
        (PodState(exit_code=EXIT_ERROR), True, "fail", "unclassified_error"),
        (PodState(exit_code=EXIT_USAGE), True, "fail", "unclassified_error"),
    ],
)
def test_classify_pod_precedence(pod: PodState, *, retry_safe: bool, expected_action: str, expected_category: str) -> None:
    verdict = classify_pod(pod, retry_safe=retry_safe)
    assert verdict.action == expected_action
    assert verdict.category == expected_category
