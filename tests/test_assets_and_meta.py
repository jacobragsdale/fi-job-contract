from dataclasses import replace
from datetime import time

import pytest

from fi_job_contract import ASSET_URI_SCHEME, AssetRef, MetaSpec, Owner, OwnerSpec, RunbookSpec, Sla, SlaSpec, model_asset_uri, normalize_asset_name, parse_declared_asset, table_asset_uri
from fi_job_contract import manifest as manifest_module


def test_asset_helpers_build_fi_uris() -> None:
    assert ASSET_URI_SCHEME == "fi"
    assert table_asset_uri("warehouse", "prices_eod") == "fi://table/warehouse/prices_eod"
    assert model_asset_uri("taxable_sma", "targets") == "fi://trellis/taxable_sma/targets"


@pytest.mark.parametrize(("raw", "expected"), [("Prices EOD", "prices_eod"), ("  123-Curves!! ", "curves_"), ("dbo.Prices", "dbo.prices")])
def test_normalize_asset_name(raw: str, expected: str) -> None:
    assert normalize_asset_name(raw) == expected


def test_normalize_asset_name_rejects_unusable_input() -> None:
    with pytest.raises(ValueError, match="cannot derive"):
        normalize_asset_name("123 !!")


def test_parse_declared_asset() -> None:
    assert parse_declared_asset("prices_eod") == AssetRef(name="prices_eod", uri="fi://datasets/prices_eod")
    assert parse_declared_asset("fi://table/warehouse/Prices_EOD") == AssetRef(name="prices_eod", uri="fi://table/warehouse/Prices_EOD")
    assert parse_declared_asset("s3://contoso-bucket") == AssetRef(name="contoso-bucket", uri="s3://contoso-bucket")
    with pytest.raises(ValueError, match="asset name"):
        parse_declared_asset("Prices EOD")
    with pytest.raises(ValueError, match="asset URI"):
        parse_declared_asset("fi://datasets/{date}")


def test_manifest_module_reexports_moved_symbols() -> None:
    assert manifest_module.AssetRef is AssetRef
    assert manifest_module.OwnerSpec is OwnerSpec
    assert manifest_module.SlaSpec is SlaSpec


def test_owner_label_and_list_coercion() -> None:
    owner = OwnerSpec(team="Contoso Quant", primary="alice", email=["quant@contoso.com"])  # ty: ignore[invalid-argument-type] -- list input is coerced
    assert owner.email == ("quant@contoso.com",)
    assert owner.label() == "Contoso Quant (alice)"
    assert Owner is OwnerSpec
    with pytest.raises(ValueError, match="alert target"):
        OwnerSpec(team="Contoso Quant", primary="alice")


def test_sla_accepts_time_and_keeps_v01_dict_shape() -> None:
    from_time = SlaSpec(deadline=time(6, 45))
    from_str = Sla("06:45:00")
    assert from_time == from_str
    assert from_time.deadline_time == time(6, 45)
    assert from_time.to_dict() == {"deadline": "06:45:00", "timezone": "America/New_York", "warn_before_minutes": 15}
    assert replace(from_time, warn_before_minutes=5).warn_before_minutes == 5
    with pytest.raises(ValueError, match="ISO time"):
        SlaSpec(deadline="6.45")
    with pytest.raises(ValueError, match="IANA"):
        SlaSpec(deadline="06:45", timezone="Contoso/Nowhere")
    with pytest.raises(ValueError, match=">= 0"):
        SlaSpec(deadline="06:45", warn_before_minutes=-1)


def test_runbook_and_meta_validation() -> None:
    runbook = RunbookSpec(impact="Desk delayed.", steps=["Re-run."])  # ty: ignore[invalid-argument-type] -- list input is coerced
    assert runbook.steps == ("Re-run.",)
    owner = OwnerSpec(team="Contoso Quant", primary="alice", slack="#contoso-alerts")
    with pytest.raises(ValueError, match="tier"):
        MetaSpec(owner=owner, tier="urgent", runbook=runbook)  # ty: ignore[invalid-argument-type] -- testing runtime rejection
    with pytest.raises(ValueError, match="impact"):
        RunbookSpec(impact=" ")
