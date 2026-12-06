"""Pure, zero-dependency alert payload and Slack/Email/digest formatters shared across orchestrators and frameworks."""

import html
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Self

from fi_job_contract.meta import MetaSpec, OwnerSpec, RunbookSpec, SlaSpec, Tier

type AlertSeverity = Literal["critical", "error", "warning", "info"]
type AlertEvent = Literal["failure", "not_ready", "sla_warning", "check_failed", "partial_rejected", "recovered", "success"]

_SEVERITY_TAG: dict[AlertSeverity, str] = {"critical": "CRITICAL", "error": "ERROR", "warning": "WARNING", "info": "INFO"}


@dataclass(frozen=True)
class AlertPayload:
    """Structured incident record formatted by orchestrator callbacks, freshness watchdogs, or local job runs."""

    job: str
    run_id: str | None
    severity: AlertSeverity
    event: AlertEvent
    exit_code: int | None
    summary: str
    retry_safe: bool
    at: datetime
    partition: str | None = None
    owner: OwnerSpec | None = None
    tier: Tier | None = None
    sla: SlaSpec | None = None
    runbook: RunbookSpec | None = None
    blast_radius: tuple[str, ...] = ()
    recover_cmd: str | None = None
    reasons: tuple[str, ...] = ()
    error: str | None = None
    environment: str | None = None
    category: str | None = None

    @classmethod
    def from_meta(  # noqa: PLR0913 -- explicit keyword-only incident fields
        cls,
        *,
        job: str,
        run_id: str | None,
        severity: AlertSeverity,
        event: AlertEvent,
        exit_code: int | None,
        summary: str,
        retry_safe: bool,
        at: datetime,
        meta: MetaSpec | None = None,
        partition: str | None = None,
        recover_cmd: str | None = None,
        reasons: tuple[str, ...] = (),
        error: str | None = None,
        environment: str | None = None,
        category: str | None = None,
    ) -> Self:
        return cls(
            job=job,
            run_id=run_id,
            severity=severity,
            event=event,
            exit_code=exit_code,
            summary=summary,
            retry_safe=retry_safe,
            at=at,
            partition=partition,
            owner=meta.owner if meta is not None else None,
            tier=meta.tier if meta is not None else None,
            sla=meta.sla if meta is not None else None,
            runbook=meta.runbook if meta is not None else None,
            blast_radius=meta.blast_radius if meta is not None else (),
            recover_cmd=recover_cmd,
            reasons=reasons,
            error=error,
            environment=environment,
            category=category,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "job": self.job,
            "run_id": self.run_id,
            "partition": self.partition,
            "severity": self.severity,
            "event": self.event,
            "exit_code": self.exit_code,
            "category": self.category,
            "summary": self.summary,
            "retry_safe": self.retry_safe,
            "tier": self.tier,
            "environment": self.environment,
            "owner": self.owner.to_dict() if self.owner is not None else None,
            "sla": self.sla.to_dict() if self.sla is not None else None,
            "runbook": self.runbook.to_dict() if self.runbook is not None else None,
            "blast_radius": list(self.blast_radius),
            "recover_cmd": self.recover_cmd,
            "reasons": list(self.reasons),
            "error": self.error,
            "at": self.at.isoformat(),
        }


@dataclass(frozen=True)
class DigestSummary:
    """Positive morning digest so silence is never the success signal."""

    partition: str
    total_jobs: int
    succeeded_jobs: int
    late_jobs: tuple[str, ...] = field(default_factory=tuple)
    failed_jobs: tuple[str, ...] = field(default_factory=tuple)
    environment: str | None = None


def format_slack_payload(alert: AlertPayload) -> dict[str, object]:
    """Build a Slack Block Kit + machine-readable metadata payload (ready for any webhook or bot client)."""
    tag = _SEVERITY_TAG[alert.severity]
    env_label = f" [{alert.environment}]" if alert.environment is not None else ""
    header = f"[{tag}] {alert.job}{env_label} — {alert.event}"
    fields: list[dict[str, str]] = [
        {"type": "mrkdwn", "text": f"*Run ID:*\n`{alert.run_id or 'none'}`"},
        {"type": "mrkdwn", "text": f"*Partition:*\n`{alert.partition or 'unscoped'}`"},
        {"type": "mrkdwn", "text": f"*Tier:*\n`{alert.tier or 'unset'}`"},
        {"type": "mrkdwn", "text": f"*Exit / Category:*\n`{alert.exit_code}` (`{alert.category or alert.event}`)"},
        {"type": "mrkdwn", "text": f"*Retry Safe:*\n`{alert.retry_safe}`"},
    ]
    if alert.owner is not None:
        fields.append({"type": "mrkdwn", "text": f"*Owner:*\n{alert.owner.team} (`{alert.owner.primary}`)"})
    if alert.sla is not None:
        fields.append({"type": "mrkdwn", "text": f"*SLA:*\n`{alert.sla.deadline} {alert.sla.timezone}`"})

    blocks: list[dict[str, object]] = [
        {"type": "header", "text": {"type": "plain_text", "text": header[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": alert.summary}},
        {"type": "section", "fields": fields[:10]},
    ]
    if alert.blast_radius:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*Blast Radius:* " + ", ".join(f"`{item}`" for item in alert.blast_radius)}})
    if alert.reasons:
        bullet_lines = "\n".join(f"- {reason}" for reason in alert.reasons[:8])
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Reasons:*\n{bullet_lines}"}})
    elif alert.error is not None:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Error:*\n```{alert.error[:1500]}```"}})
    if alert.runbook is not None:
        rb_lines = [f"*Impact:* {alert.runbook.impact}"]
        if alert.runbook.steps:
            rb_lines.append("*Runbook:*\n" + "\n".join(f"{idx}. {step}" for idx, step in enumerate(alert.runbook.steps, start=1)))
        if alert.runbook.url is not None:
            rb_lines.append(f"*Docs:* {alert.runbook.url}")
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(rb_lines)}})
    if alert.recover_cmd is not None:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Recovery:*\n`{alert.recover_cmd}`"}})
    return {"text": f"{header}: {alert.summary}", "blocks": blocks, "metadata": {"event_type": "fi_job_alert", "event_payload": alert.to_dict()}}


def format_email_text(alert: AlertPayload) -> str:
    tag = _SEVERITY_TAG[alert.severity]
    lines = [
        f"[{tag}] {alert.job} ({alert.environment or 'unknown'}) — {alert.event}",
        f"Summary: {alert.summary}",
        f"Run ID: {alert.run_id or 'none'} | Partition: {alert.partition or 'unscoped'} | Exit: {alert.exit_code} | Category: {alert.category or alert.event}",
        f"Tier: {alert.tier or 'unset'} | Retry safe: {alert.retry_safe}",
    ]
    if alert.owner is not None:
        lines.append(f"Owner: {alert.owner.label()}")
    if alert.sla is not None:
        lines.append(f"SLA: {alert.sla.deadline} {alert.sla.timezone}")
    if alert.blast_radius:
        lines.append("Blast radius: " + ", ".join(alert.blast_radius))
    if alert.reasons:
        lines.append("Reasons:\n" + "\n".join(f"  - {reason}" for reason in alert.reasons))
    elif alert.error is not None:
        lines.append(f"Error: {alert.error}")
    if alert.runbook is not None:
        lines.append(f"Impact: {alert.runbook.impact}")
        if alert.runbook.steps:
            lines.append("Steps:\n" + "\n".join(f"  {i}. {s}" for i, s in enumerate(alert.runbook.steps, start=1)))
    if alert.recover_cmd is not None:
        lines.append(f"Recovery: {alert.recover_cmd}")
    return "\n".join(lines) + "\n"


def format_email_html(alert: AlertPayload) -> str:
    esc = html.escape
    tag = _SEVERITY_TAG[alert.severity]
    rows = [
        ("Job", esc(alert.job)),
        ("Event", esc(alert.event)),
        ("Run ID", esc(alert.run_id or "none")),
        ("Partition", esc(alert.partition or "unscoped")),
        ("Exit / Category", esc(f"{alert.exit_code} ({alert.category or alert.event})")),
        ("Tier / Retry safe", esc(f"{alert.tier or 'unset'} / {alert.retry_safe}")),
    ]
    if alert.owner is not None:
        rows.append(("Owner", esc(alert.owner.label())))
    if alert.recover_cmd is not None:
        rows.append(("Recovery", f"<code>{esc(alert.recover_cmd)}</code>"))
    table = "".join(f"<tr><td><b>{label}</b></td><td>{value}</td></tr>" for label, value in rows)
    return f"<html><body><h3>[{esc(tag)}] {esc(alert.job)}</h3><p>{esc(alert.summary)}</p><table>{table}</table></body></html>"


def format_morning_digest(digest: DigestSummary, *, note: str = "") -> dict[str, object]:
    """Build a Slack payload summarizing morning publication status."""
    status = "GREEN" if not digest.failed_jobs and not digest.late_jobs else "ATTENTION"
    env_label = f" [{digest.environment}]" if digest.environment is not None else ""
    headline = f"[{status}] Morning Digest{env_label} ({digest.partition}): {digest.succeeded_jobs}/{digest.total_jobs} jobs published"
    lines: list[str] = [headline]
    if digest.failed_jobs:
        lines.append("Failed: " + ", ".join(f"`{name}`" for name in digest.failed_jobs))
    if digest.late_jobs:
        lines.append("Late / pending: " + ", ".join(f"`{name}`" for name in digest.late_jobs))
    if note:
        lines.append(note)
    blocks: list[dict[str, object]] = [{"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}]
    return {"text": headline, "blocks": blocks}


def missing_sla_jobs(expected: Sequence[str], succeeded: set[str]) -> tuple[str, ...]:
    """Helper for freshness watchdogs: returns sorted expected jobs that have not succeeded yet."""
    return tuple(sorted(name for name in expected if name not in succeeded))
