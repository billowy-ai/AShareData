from datetime import date
from decimal import Decimal
import pytest
from ashare_data.index_constituent_reconciliation import reconcile_index_constituent_snapshots

def row(source,code,day,weight=None,unit="provider_native",update=None):
    return {"source":source,"index_code":"000300.SH","snapshot_date":day,"source_update_date":update,"security_code":code,"weight":weight,"weight_unit":unit}

def test_matching_snapshots_and_coverage():
    d=date(2026,12,18)
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d),row("baostock","000001.SZ",d)],"tqcenter":[row("tqcenter","600000.SH",d),row("tqcenter","000001.SZ",d)]})
    assert r["snapshot_comparisons"][0]["comparison_status"]=="matched"
    assert r["coverage"][0]["member_count"]==2

def test_membership_mismatch_is_reported_without_resolution():
    d=date(2026,12,18)
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d),row("baostock","000001.SZ",d)],"tqcenter":[row("tqcenter","600000.SH",d)]})
    x=r["snapshot_comparisons"][0]
    assert x["comparison_status"]=="mismatch" and x["symmetric_difference_count"]==1
    assert x["source_differences"]["tqcenter"]["missing_members_vs_union"]==["000001.SZ"]

def test_missing_source_snapshot_is_coverage_gap():
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",date(2026,12,18))],"tqcenter":[row("tqcenter","600000.SH",date(2026,12,17))]})
    assert r["counts"]["coverage_gap"]==2

def test_temporal_changes_and_large_change_flag():
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",date(2026,12,11)),row("baostock","600000.SH",date(2026,12,18)),row("baostock","000001.SZ",date(2026,12,18))]},large_change_ratio=Decimal("0.5"))
    x=r["temporal_changes"][0]
    assert x["added_members"]==["000001.SZ"] and x["large_change"] is True
    assert x["effective_date_inferred"] is False

def test_provider_native_weights_not_compared_across_sources():
    d=date(2026,12,18)
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d,"1.2")],"tqcenter":[row("tqcenter","600000.SH",d,"0.012")]})
    assert r["snapshot_comparisons"][0]["comparable_weight_differences"]==[]

def test_explicit_same_weight_unit_is_compared():
    d=date(2026,12,18)
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d,"1.2","percent")],"tqcenter":[row("tqcenter","600000.SH",d,"1.5","percent")]})
    assert len(r["snapshot_comparisons"][0]["comparable_weight_differences"])==1

def test_duplicate_empty_and_invalid_weight_rejected():
    d=date(2026,12,18)
    with pytest.raises(ValueError,match="duplicate"):
        reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d),row("baostock","600000.SH",d)]})
    with pytest.raises(ValueError,match="no constituent"):
        reconcile_index_constituent_snapshots({"baostock":[]})
    with pytest.raises(ValueError,match="non-negative"):
        reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d,"-1","percent")]})

def test_source_update_date_is_not_effective_date():
    d=date(2026,12,18)
    r=reconcile_index_constituent_snapshots({"baostock":[row("baostock","600000.SH",d,update=date(2026,12,12))]})
    assert r["coverage"][0]["source_update_dates"]==["2026-12-12"]
    assert r["semantics"]["source_update_date_is_effective_date"] is False

def test_mismatch_and_missing_source_are_both_counted():
    day = date(2026, 12, 18)
    report = reconcile_index_constituent_snapshots({
        "baostock": [row("baostock", "600000.SH", day), row("baostock", "000001.SZ", day)],
        "tqcenter": [row("tqcenter", "600000.SH", day)],
        "akshare": [row("akshare", "600000.SH", date(2026, 12, 17))],
    })
    item = next(x for x in report["snapshot_comparisons"] if x["snapshot_date"] == day.isoformat())
    assert item["comparison_status"] == "mismatch"
    assert item["source_coverage_ratio"] == "0.6666666666666666666666666667"
    assert report["counts"]["coverage_gap"] == 2


def test_noncanonical_security_code_rejected():
    with pytest.raises(ValueError, match="canonical"):
        reconcile_index_constituent_snapshots({
            "baostock": [row("baostock", "600000.XX", date(2026, 12, 18))],
        })

def test_reconciliation_cli_reads_parquet_and_writes_json(tmp_path, monkeypatch):
    import json
    import pyarrow as pa
    import pyarrow.parquet as pq
    import sys
    from scripts.reconcile_index_constituent_snapshots import main

    source = tmp_path / "baostock.parquet"
    pq.write_table(pa.Table.from_pylist([{
        "index_code": "000300.SH", "snapshot_date": date(2026, 12, 18),
        "source_update_date": None, "security_code": "600000.SH",
        "security_name": "浦发银行", "weight": Decimal("1.2"),
        "weight_unit": "provider_native", "source": "baostock",
    }]), source)
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", [
        "reconcile_index_constituent_snapshots.py",
        "--input", f"baostock={source}", "--output", str(output),
    ])
    main()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["counts"]["single_source"] == 1
    assert report["semantics"]["snapshot_date_is_effective_date"] is False



def test_expected_snapshot_grid_reports_groups_missing_from_every_source():
    report = reconcile_index_constituent_snapshots(
        {"baostock": [row("baostock", "600000.SH", date(2026, 12, 18))],
         "tqcenter": []},
        expected_index_codes=["000300.SH", "000905.SH"],
        expected_snapshot_dates=[date(2026, 12, 18), date(2026, 12, 25)],
    )
    assert report["counts"]["expected_snapshot_groups"] == 4
    assert report["counts"]["missing_snapshot_groups"] == 3
    assert report["counts"]["snapshot_coverage_ratio"] == "0.25"
    missing = next(item for item in report["snapshot_comparisons"] if item["index_code"] == "000905.SH")
    assert missing["comparison_status"] == "coverage_gap"
    assert missing["missing_source_ids"] == ["baostock", "tqcenter"]


def test_expected_snapshot_grid_requires_both_dimensions_and_unique_values():
    with pytest.raises(ValueError, match="supplied together"):
        reconcile_index_constituent_snapshots({"baostock": []}, expected_index_codes=["000300.SH"])
    with pytest.raises(ValueError, match="unique"):
        reconcile_index_constituent_snapshots(
            {"baostock": []}, expected_index_codes=["000300.SH", "000300.SH"],
            expected_snapshot_dates=[date(2026, 12, 18)],
        )
