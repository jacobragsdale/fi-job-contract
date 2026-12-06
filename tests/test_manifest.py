import pytest

from fi_job_contract import AssetRef, JobManifest, MetaSpec, OwnerSpec, RepoManifest, RunbookSpec, SlaSpec, dump_manifest, load_manifest


def _sample_meta() -> MetaSpec:
    return MetaSpec(
        owner=OwnerSpec(team="Contoso Fixed Income", primary="alice", slack="#contoso-alerts"),
        tier="critical",
        sla=SlaSpec(deadline="06:45:00", timezone="America/New_York", warn_before_minutes=15),
        runbook=RunbookSpec(impact="Morning pricing delayed.", steps=("Inspect snapshot.",)),
        blast_radius=("prices_eod",),
    )


def test_manifest_round_trips_deterministically() -> None:
    manifest = RepoManifest(
        framework="etl-framework",
        framework_version="0.2.0",
        repo="contoso-pricing-etl",
        environment="prod",
        jobs=(
            JobManifest(
                name="prep_prices",
                framework="etl-framework",
                module="jobs.prep_prices.job",
                image="contoso.azurecr.io/pricing-etl@sha256:deadbeef",
                args=("run", "prep_prices", "--params", "jobs/prep_prices/params/default.json", "--publish"),
                partitioning="daily",
                date_arg="--as-of",
                schedule="0 6 * * 1-5",
                produces=(AssetRef(name="prices_eod", uri="fi://datasets/prices_eod"),),
                retry_safe=True,
                compute_profile="small",
                timeout_minutes=30,
                sources=("vendor_prices",),
                destinations=("warehouse",),
                required_env_vars=("ETL_ENVIRONMENT",),
                required_secrets=("WAREHOUSE_WRITE_CONN",),
                meta=_sample_meta(),
            ),
        ),
    )
    dumped = dump_manifest(manifest)
    assert '"airflow"' not in dumped
    assert load_manifest(dumped) == manifest


def test_manifest_rejects_schedule_plus_consumes() -> None:
    with pytest.raises(ValueError, match="both schedule and consumes"):
        JobManifest(
            name="taxable_sma",
            framework="trellis",
            module="models.sma.model",
            args=("run", "taxable_sma", "--params", "models/sma/params/default.json"),
            schedule="30 6 * * 1-5",
            consumes=("prices_eod",),
        )


@pytest.mark.parametrize("bad_uri", ["file://quant_lake/curves/{start:%Y-%m-%d}.parquet", "not-a-uri", "fi://spaces in uri"])
def test_asset_ref_rejects_invalid_or_templated_uris(bad_uri: str) -> None:
    with pytest.raises(ValueError, match="asset URI"):
        AssetRef(name="curves_eod", uri=bad_uri)
