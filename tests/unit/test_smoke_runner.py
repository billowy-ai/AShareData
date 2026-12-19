from datetime import date
import json

import pytest

from ashare_data.smoke import run_bounded_real_data_smoke


def test_calendar_smoke_writes_raw_normalized_report_and_rt_evidence(tmp_path):
    rows = [
        {"calendar_date": "2026-12-17", "is_trading_day": "1"},
        {"calendar_date": "2026-12-18", "is_trading_day": "1"},
    ]
    report = run_bounded_real_data_smoke(
        test_id="RT-008", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
        output_dir=tmp_path, fetch_calendar=lambda start, end: rows,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    target = tmp_path / report["run_id"]
    raw = (target / "raw.jsonl").read_text(encoding="utf-8")
    normalized = (target / "normalized.jsonl").read_text(encoding="utf-8")
    evidence = json.loads((target / "evidence.json").read_text(encoding="utf-8"))
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_schema_version"] == "1.0.0"
    assert manifest["run_id"] == report["run_id"]
    assert manifest["test_id"] == "RT-008"
    assert '"is_trading_day": "1"' in raw
    assert '"is_open": true' in normalized
    assert evidence["evidence_records"][0]["levels"] == {
        "L1": "passed", "L2": "not_tested", "L3": "not_tested", "L4": "not_tested"
    }
    assert evidence["evidence_records"][0]["test_id"] == "RT-008"
    integrity = evidence["evidence_records"][0]["evidence"]["artifact_integrity"]
    assert integrity["algorithm"] == "sha256"
    import hashlib
    for artifact_name in ("raw", "normalized", "report"):
        filename = f"{artifact_name}.jsonl" if artifact_name != "report" else "report.json"
        payload = (target / filename).read_bytes()
        artifact = integrity["artifacts"][artifact_name]
        assert artifact["sha256"] == hashlib.sha256(payload).hexdigest()
        assert artifact["size_bytes"] == len(payload)
    from ashare_data.metadata import MetadataCatalog
    from ashare_data.real_data_validation import parse_real_data_validation_ledger
    from ashare_data.validation_evidence import register_validation_evidence
    ledger = parse_real_data_validation_ledger("| RT-008 | AKShare calendar | CN | L1-L2 | 未验证 |")
    with MetadataCatalog(tmp_path / "evidence-catalog.duckdb") as catalog:
        result = register_validation_evidence(catalog, evidence, ledger, evidence_base_dir=target)
        assert result["registered_evidence_count"] == 1
        rows = catalog.real_data_validation_evidence()
        assert '"artifact_manifest_verification": {"manifest_id":' in rows[0]["evidence_json"]


def test_daily_bars_smoke_requires_one_security_and_is_bounded(tmp_path):
    with pytest.raises(ValueError, match="exactly one"):
        run_bounded_real_data_smoke(
            test_id="RT-018", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
            output_dir=tmp_path, fetch_daily_bars=lambda *args: [],
            provider_version="test", branch="future", commit_sha="a" * 40,
        )
    with pytest.raises(ValueError, match="10 calendar days"):
        run_bounded_real_data_smoke(
            test_id="RT-008", start_date=date(2026, 12, 1), end_date=date(2026, 12, 11),
            output_dir=tmp_path, fetch_calendar=lambda *args: [],
            provider_version="test", branch="future", commit_sha="a" * 40,
        )


def test_smoke_runner_refuses_unregistered_rt_targets(tmp_path):
    with pytest.raises(ValueError, match="not enabled"):
        run_bounded_real_data_smoke(
            test_id="RT-019", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
            output_dir=tmp_path, provider_version="test", branch="future",
            commit_sha="a" * 40,
        )



def test_smoke_runner_persists_failure_evidence_without_retry(tmp_path):
    def unavailable(start, end):
        raise ConnectionError("private provider detail should not be copied into evidence")

    report = run_bounded_real_data_smoke(
        test_id="RT-008", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
        output_dir=tmp_path, fetch_calendar=unavailable,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    target = tmp_path / report["run_id"]
    evidence = json.loads((target / "evidence.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["error_type"] == "ConnectionError"
    assert evidence["evidence_records"][0]["levels"]["L1"] == "failed"
    assert evidence["evidence_records"][0]["evidence"]["raw"]
    assert "private provider detail" not in (target / "report.json").read_text(encoding="utf-8")


def test_daily_bars_smoke_uses_one_raw_response_and_persists_quality(tmp_path):
    raw = [{
        "date": "2026-12-17", "open": "10", "high": "11", "low": "9",
        "close": "10.5", "volume": "1200", "amount": "12345",
    }]
    report = run_bounded_real_data_smoke(
        test_id="RT-017", start_date=date(2026, 12, 17), end_date=date(2026, 12, 17),
        security_code="600000.SH", output_dir=tmp_path,
        fetch_daily_bars=lambda code, start, end: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["raw_row_count"] == 1
    assert report["normalized_row_count"] == 1
    assert report["quality"]["quality_passed"] is True
    assert report["scope"]["securities"] == ["600000.SH"]



def test_baostock_index_daily_smoke_uses_one_index_and_unadjusted_sample(tmp_path):
    raw = [{
        "date": "2026-12-17", "code": "sh.000001", "open": "3900",
        "high": "3920", "low": "3890", "close": "3910",
        "volume": "1200", "amount": "12345",
    }]
    report = run_bounded_real_data_smoke(
        test_id="RT-032", start_date=date(2026, 12, 17), end_date=date(2026, 12, 17),
        index_code="000001.SH", output_dir=tmp_path,
        fetch_index_daily=lambda code, start, end: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["provider"] == "baostock"
    assert report["normalized_row_count"] == 1
    assert report["quality"]["quality_passed"] is True
    assert report["scope"]["indices"] == ["000001.SH"]


def test_akshare_index_daily_smoke_normalizes_eastmoney_fields(tmp_path):
    raw = [{
        "日期": "2026-12-17", "开盘": 3900, "最高": 3920, "最低": 3890,
        "收盘": 3910, "成交量": 12, "成交额": 12345,
    }]
    report = run_bounded_real_data_smoke(
        test_id="RT-033", start_date=date(2026, 12, 17), end_date=date(2026, 12, 17),
        index_code="000001.SH", output_dir=tmp_path,
        fetch_index_daily=lambda code, start, end: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["provider"] == "akshare"
    assert report["normalized_row_count"] == 1
    assert report["quality"]["quality_passed"] is True



def test_baostock_index_constituent_smoke_is_one_historical_snapshot(tmp_path):
    snapshot = date(2026, 12, 18)
    raw = [{
        "code": "sh.600000", "code_name": "浦发银行",
        "weight": "1.2", "updateDate": "2026-12-18",
    }]
    report = run_bounded_real_data_smoke(
        test_id="RT-038", start_date=snapshot, end_date=snapshot,
        index_code="000016.SH", snapshot_date=snapshot, output_dir=tmp_path,
        fetch_index_constituents=lambda code, day: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["provider"] == "baostock"
    assert report["normalized_row_count"] == 1
    assert report["quality"]["quality_passed"] is True
    assert report["scope"]["temporal_semantics"] == "snapshot_only"


def test_akshare_index_constituent_smoke_marks_current_snapshot_only(tmp_path):
    snapshot = date(2026, 12, 19)
    raw = [{
        "成分券代码": "600000", "成分券名称": "浦发银行", "权重": "1.2%",
    }]
    report = run_bounded_real_data_smoke(
        test_id="RT-039", start_date=snapshot, end_date=snapshot,
        index_code="000016.SH", snapshot_date=snapshot, output_dir=tmp_path,
        fetch_index_constituents=lambda code, day: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["provider"] == "akshare"
    assert report["normalized_row_count"] == 1
    assert report["quality"]["quality_passed"] is True
    assert report["scope"]["temporal_semantics"] == "snapshot_only"


def test_constituent_smoke_requires_snapshot_date_to_match_bounds(tmp_path):
    with pytest.raises(ValueError, match="snapshot_date"):
        run_bounded_real_data_smoke(
            test_id="RT-038", start_date=date(2026, 12, 17), end_date=date(2026, 12, 18),
            index_code="000016.SH", snapshot_date=date(2026, 12, 18),
            output_dir=tmp_path, provider_version="test", branch="future",
            commit_sha="a" * 40,
        )



def test_constituent_smoke_is_restricted_to_small_csi50_universe(tmp_path):
    with pytest.raises(ValueError, match="CSI 50"):
        run_bounded_real_data_smoke(
            test_id="RT-038", start_date=date(2026, 12, 18), end_date=date(2026, 12, 18),
            index_code="000300.SH", snapshot_date=date(2026, 12, 18),
            output_dir=tmp_path, provider_version="test", branch="future",
            commit_sha="a" * 40,
        )
    with pytest.raises(ValueError, match="max_rows between 50 and 100"):
        run_bounded_real_data_smoke(
            test_id="RT-039", start_date=date(2026, 12, 19), end_date=date(2026, 12, 19),
            index_code="000016.SH", snapshot_date=date(2026, 12, 19),
            max_rows=10, output_dir=tmp_path, provider_version="test",
            branch="future", commit_sha="a" * 40,
        )



def test_baostock_dividend_smoke_is_one_security_one_year(tmp_path):
    raw = [{"security_code": "600000.SH", "dividCashPsBeforeTax": "0.5",
            "dividStocksPs": "0", "dividReserveToStockPs": "0"}]
    report = run_bounded_real_data_smoke(
        test_id="RT-051", start_date=date(2025, 1, 1), end_date=date(2025, 12, 31),
        security_code="600000.SH", year=2025, year_type="operate",
        output_dir=tmp_path,
        fetch_dividend=lambda code, year, year_type, limit: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["provider"] == "baostock"
    assert report["raw_row_count"] == 1
    assert report["scope"]["year"] == 2025
    assert report["scope"]["provider_granularity"] == "one_security_one_year"
    assert report["quality"]["normalization_status"] == "not_attempted"


def test_akshare_dividend_smoke_is_one_security_one_ex_date(tmp_path):
    ex_date = date(2026, 12, 18)
    raw = [{"security_code": "600000.SH", "requested_ex_date": ex_date.isoformat(),
            "indicator": "分红", "source_payload": {"派息比例": "5"}}]
    report = run_bounded_real_data_smoke(
        test_id="RT-052", start_date=ex_date, end_date=ex_date,
        security_code="600000.SH", ex_date=ex_date, indicator="分红",
        output_dir=tmp_path,
        fetch_dividend=lambda code, day, indicator, limit: raw,
        provider_version="test", branch="future", commit_sha="a" * 40,
    )
    assert report["provider"] == "akshare"
    assert report["raw_row_count"] == 1
    assert report["scope"]["ex_date"] == ex_date.isoformat()
    assert report["quality"]["normalization_status"] == "not_attempted"
