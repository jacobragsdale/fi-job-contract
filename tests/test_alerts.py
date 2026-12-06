from datetime import UTC, datetime

from fi_job_contract import AlertPayload, DigestSummary, MetaSpec, OwnerSpec, RunbookSpec, SlaSpec, format_email_html, format_email_text, format_morning_digest, format_slack_payload, missing_sla_jobs


def test_alert_formatters_and_morning_digest() -> None:
    meta = MetaSpec(
        owner=OwnerSpec(team="Contoso Quant", primary="alice", slack="#contoso-alerts"),
        tier="critical",
        sla=SlaSpec(deadline="07:00:00"),
        runbook=RunbookSpec(impact="Orders delayed.", steps=("Run recover command.",)),
        blast_radius=("orders_eod",),
    )
    alert = AlertPayload.from_meta(
        job="prep_prices",
        run_id="0193a5c2-0000-7000-8000-000000000001",
        partition="2026-12-05",
        severity="critical",
        event="failure",
        exit_code=6,
        category="partial_publish",
        summary="SQL committed, HTTP sink failed",
        retry_safe=True,
        at=datetime(2026, 12, 6, 11, 0, tzinfo=UTC),
        meta=meta,
        recover_cmd="etl resume prep_prices 0193a5c2-0000-7000-8000-000000000001",
        environment="prod",
    )
    slack = format_slack_payload(alert)
    assert "prep_prices" in str(slack["text"])
    assert isinstance(slack["metadata"], dict)
    text = format_email_text(alert)
    assert "etl resume prep_prices" in text
    html_body = format_email_html(alert)
    assert "partial_publish" in html_body

    digest = format_morning_digest(DigestSummary(partition="2026-12-05", total_jobs=12, succeeded_jobs=12, environment="prod"))
    assert "[GREEN]" in str(digest["text"])
    assert missing_sla_jobs(["b", "a", "c"], {"a"}) == ("b", "c")
