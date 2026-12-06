"""Pure Kubernetes/AKS pod failure classifier.

An orchestrator adapter (such as Airflow 3's `JobPodOperator`) extracts `PodState` from a `V1Pod` and passes it to
`classify_pod`, keeping all failure-precedence rules deterministic, dependency-free, and unit-testable without a
cluster.
"""

from dataclasses import dataclass
from typing import Literal

from fi_job_contract.exit_codes import EXIT_NOT_READY, EXIT_OK, EXIT_PARTIAL_REJECTED, EXIT_UNAVAILABLE
from fi_job_contract.status import TerminationStatus, parse_termination_status

type Action = Literal["succeed", "succeed_warn", "reschedule", "retry", "fail"]

_IMAGE_PULL_REASONS: frozenset[str] = frozenset({"ImagePullBackOff", "ErrImagePull"})
_CONFIG_ERROR_REASONS: frozenset[str] = frozenset({"CreateContainerConfigError", "CreateContainerError", "InvalidImageName"})
_SIGKILL_EXIT = 137
_SIGTERM_EXIT = 143


@dataclass(frozen=True)
class PodState:
    """Minimal orchestrator-agnostic view of a terminated or failed Kubernetes pod."""

    vanished: bool = False
    """True when re-entry received 404 (node drain, autoscaler scale-down, preemption, taint manager, or GC)."""
    disruption_target: bool = False
    """True when the Pod carries condition `DisruptionTarget=True`."""
    pod_reason: str | None = None
    """Top-level `pod.status.reason`, e.g. `'Evicted'`."""
    waiting_reason: str | None = None
    """Container `state.waiting.reason`, e.g. `'ImagePullBackOff'` or `'CreateContainerConfigError'`."""
    terminated_reason: str | None = None
    """Container `state.terminated.reason`, e.g. `'OOMKilled'` or `'Completed'`."""
    exit_code: int | None = None
    """Container `state.terminated.exit_code`."""
    termination_message: str | None = None
    """Container `state.terminated.message` (captured from `/dev/termination-log`)."""


@dataclass(frozen=True)
class Verdict:
    """Actionable classification produced by `classify_pod`."""

    action: Action
    category: str
    reason: str
    status: TerminationStatus | None = None


def classify_pod(pod: PodState, *, retry_safe: bool) -> Verdict:  # noqa: PLR0911 -- ordered precedence table reads clearest as early returns
    """Classify a pod's terminal state in strict precedence order: infra disruption -> resource/config -> payload."""
    status = parse_termination_status(pod.termination_message)

    # 1. Pod vanished (404 at re-entry): drain, scale-down, preemption, taint manager, or GC deleted bare pod.
    if pod.vanished:
        if retry_safe:
            return Verdict("retry", "pod_vanished", "pod disappeared from cluster (404); job is retry_safe")
        return Verdict("fail", "pod_vanished", "pod disappeared from cluster (404) and job is not retry_safe")

    # 2. Explicit Kubernetes disruption condition (node-pressure eviction or graceful node shutdown).
    if pod.disruption_target:
        return _disruption_verdict("pod marked DisruptionTarget by Kubernetes", status=status, retry_safe=retry_safe)

    # 3. Evicted WITHOUT DisruptionTarget means the pod exceeded its own ephemeral-storage / emptyDir limit.
    if pod.pod_reason == "Evicted":
        return Verdict("fail", "ephemeral_storage_evicted", "pod evicted without DisruptionTarget (exceeded ephemeral-storage/emptyDir limit)", status=status)

    # 4. Startup image-pull errors (container never started -> safe to retry once).
    if pod.waiting_reason in _IMAGE_PULL_REASONS:
        return Verdict("retry", "image_pull_error", f"container failed to pull image ({pod.waiting_reason}); container never started")

    # 5. Missing ConfigMap/Secret key or invalid container config -> fail fast.
    if pod.waiting_reason in _CONFIG_ERROR_REASONS:
        return Verdict("fail", "container_config_error", f"container configuration error ({pod.waiting_reason})")

    # 6. OOMKilled (deterministic for same input + compute_profile) -> fail fast.
    if pod.terminated_reason == "OOMKilled":
        return Verdict("fail", "oom_killed", "container terminated with OOMKilled (137); review compute_profile", status=status)

    # 7. SIGKILL without OOMKilled -> grace period expired after disruption.
    if pod.exit_code == _SIGKILL_EXIT:
        return _disruption_verdict("container received SIGKILL (137) without OOMKilled", status=status, retry_safe=retry_safe)

    # 8. SIGTERM without DisruptionTarget -> timeout (active_deadline_seconds) or manual cancel -> fail fast.
    if pod.exit_code == _SIGTERM_EXIT:
        return Verdict("fail", "terminated_sigterm", "container received SIGTERM (143) without DisruptionTarget (timeout or cancel)", status=status)

    # 9. Clean success (exit 0) never depends on the termination log surviving pod GC.
    if pod.exit_code == EXIT_OK:
        return Verdict("succeed", "ok", status.summary if status is not None and status.summary else "job succeeded", status=status)

    # 10. Non-zero exit: soft outcomes (3, 4, 7) require a valid matching TerminationStatus payload.
    return _classify_application_exit(pod.exit_code, status=status)


def _disruption_verdict(reason: str, *, status: TerminationStatus | None, retry_safe: bool) -> Verdict:
    pre_publish = status is not None and status.phase in {"started", "loaded"} and status.side_effects == "none"
    if pre_publish or retry_safe:
        detail = f"{reason}; proven before publishing" if pre_publish else f"{reason}; job is retry_safe"
        return Verdict("retry", "pod_disrupted", detail, status=status)
    return Verdict("fail", "pod_disrupted", f"{reason}; side effects unknown and job is not retry_safe", status=status)


def _classify_application_exit(exit_code: int | None, *, status: TerminationStatus | None) -> Verdict:
    if status is None or status.phase != "done" or status.exit_code != exit_code:
        return Verdict("fail", "unclassified_error", f"container exited with code={exit_code} without a matching termination status payload", status=status)
    if exit_code == EXIT_NOT_READY and status.outcome == "not_ready":
        return Verdict("reschedule", "not_ready", status.summary or "upstream data not ready", status=status)
    if exit_code == EXIT_UNAVAILABLE and status.outcome == "unavailable":
        if status.side_effects == "none":
            return Verdict("retry", "unavailable", status.summary or "transient dependency outage before writes", status=status)
        return Verdict("fail", "partial_publish", f"unavailable reported with side_effects={status.side_effects!r}; refusing automatic retry", status=status)
    if exit_code == EXIT_PARTIAL_REJECTED and status.outcome == "partial_rejected":
        return Verdict("succeed_warn", "partial_rejected", status.summary or "completed with rejected portfolios", status=status)
    return Verdict("fail", status.outcome or "error", status.summary or f"job failed with exit_code={exit_code}", status=status)
