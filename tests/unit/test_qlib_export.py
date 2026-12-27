import sys
from datetime import date
from decimal import Decimal

import pytest


def test_qlib_qfq_factor_multiplies_future_ex_date_factors():
    from scripts.export_qlib_csv import _factor_map, _qfq_factor
    rows = [
        {"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("2")},
        {"security_code":"600000.SH","ex_date":date(2026,3,1),"adjustment_factor":Decimal("1.25")},
    ]
    factors = _factor_map(rows,date(2026,1,1),date(2026,2,15))
    assert _qfq_factor("600000.SH",date(2026,1,1),factors)==Decimal("0.40")
    assert _qfq_factor("600000.SH",date(2026,2,15),factors)==Decimal("0.8")
    assert _qfq_factor("600000.SH",date(2026,3,1),factors)==Decimal("1")


def test_qlib_export_symbol_uses_qlib_exchange_prefix():
    from scripts.export_qlib_csv import _symbol
    assert _symbol("600000.SH")=="SH600000"
    assert _symbol("000001.SZ")=="SZ000001"
    assert _symbol("430047.BJ")=="BJ430047"


def test_qlib_export_factor_ignores_actions_on_or_before_bar_date():
    from scripts.export_qlib_csv import _factor_map, _qfq_factor
    rows = [{"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("0.5")}]
    factors = _factor_map(rows,date(2026,1,1),date(2026,3,1))
    assert _qfq_factor("600000.SH",date(2026,2,1),factors)==Decimal("1")


def test_qlib_qfq_prices_and_volume_are_adjusted_consistently():
    from scripts.export_qlib_csv import _qlib_factor, _adjusted_value, _factor_map
    events = _factor_map([
        {"security_code":"600000.SH","ex_date":date(2026,2,1),"adjustment_factor":Decimal("1.1111111111111111")},
    ],date(2026,1,1))
    factor = _qlib_factor("600000.SH",date(2026,1,1),date(2026,1,1),events)
    assert factor == Decimal("1")
    later = _qlib_factor("600000.SH",date(2026,2,2),date(2026,1,1),events)
    assert later > Decimal("1")
    assert _adjusted_value(10,later) == Decimal("10") * later
    assert _adjusted_value(1000,later,divide=True) == Decimal("1000") / later


def test_qlib_export_only_blocks_conflicts_inside_selected_date_range():
    from scripts.export_qlib_csv import _select_export_rows
    rows = [
        {"security_code":"600000.SH","trade_date":date(2025,12,31),"reconciliation_status":"conflict"},
        {"security_code":"600000.SH","trade_date":date(2026,1,5),"reconciliation_status":"preferred"},
        {"security_code":"600000.SH","trade_date":date(2026,1,6),"reconciliation_status":"preferred"},
    ]
    selected, start, end, conflicts = _select_export_rows(rows,date(2026,1,1),date(2026,1,31))
    assert len(selected)==2 and start==date(2026,1,1) and end==date(2026,1,31)
    assert conflicts==0


def test_qlib_export_rejects_conflict_inside_selected_date_range():
    import pytest
    from scripts.export_qlib_csv import _select_export_rows
    rows = [{"security_code":"600000.SH","trade_date":date(2026,1,5),"reconciliation_status":"conflict"}]
    with pytest.raises(ValueError,match="inside the requested export range"):
        _select_export_rows(rows,date(2026,1,1),date(2026,1,31))


def test_qlib_export_allows_selected_conflicts_only_with_explicit_override():
    from scripts.export_qlib_csv import _select_export_rows
    rows = [{"security_code":"600000.SH","trade_date":date(2026,1,5),"reconciliation_status":"conflict"}]
    selected, _, _, conflicts = _select_export_rows(rows,date(2026,1,1),date(2026,1,31),allow_conflicts=True)
    assert len(selected)==1 and conflicts==1


def _write_csv(path, rows):
    import csv
    with path.open("w",newline="",encoding="utf-8") as stream:
        writer=csv.writer(stream)
        writer.writerow(["date","open","high","low","close","volume","money","factor"])
        writer.writerows(rows)


def test_qlib_csv_converter_input_audit_accepts_valid_instrument(tmp_path):
    from scripts.convert_qlib_csv_to_bin import validate_qlib_csv_inputs
    _write_csv(tmp_path/"SH600000.csv",[
        ["2026-01-05","10","11","9","10.5","100","1000","1"],
        ["2026-01-06","10.5","12","10","11","200","2200","1.1"],
    ])
    audit=validate_qlib_csv_inputs(tmp_path)
    assert audit["instrument_count"]==1 and audit["row_count"]==2
    assert audit["calendar_date_count"]==2 and audit["instruments"]==["SH600000"]


def test_qlib_csv_converter_rejects_duplicate_or_unsorted_dates(tmp_path):
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_csv_inputs
    _write_csv(tmp_path/"SZ000001.csv",[
        ["2026-01-06","10","11","9","10.5","100","1000","1"],
        ["2026-01-06","10.5","12","10","11","200","2200","1"],
    ])
    with pytest.raises(ValueError,match="strictly increasing and unique"):
        validate_qlib_csv_inputs(tmp_path)


def test_qlib_csv_converter_rejects_invalid_ohlc(tmp_path):
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_csv_inputs
    _write_csv(tmp_path/"BJ430047.csv",[["2026-01-05","10","9","8","10.5","100","1000","1"]])
    with pytest.raises(ValueError,match="high is below"):
        validate_qlib_csv_inputs(tmp_path)


def test_qlib_csv_converter_rejects_invalid_instrument_filename(tmp_path):
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_csv_inputs
    _write_csv(tmp_path/"SHABCDEF.csv",[["2026-01-05","10","11","9","10.5","100","1000","1"]])
    with pytest.raises(ValueError,match="invalid Qlib CN instrument filename"):
        validate_qlib_csv_inputs(tmp_path)


def test_qlib_csv_converter_checks_qLib_calendar_instruments_and_feature_bins(tmp_path):
    import struct
    from scripts.convert_qlib_csv_to_bin import validate_qlib_bin_outputs
    qlib=tmp_path/"qlib"
    (qlib/"calendars").mkdir(parents=True)
    (qlib/"instruments").mkdir()
    (qlib/"features"/"SH600000").mkdir(parents=True)
    (qlib/"calendars"/"day.txt").write_text("2026-01-05\n2026-01-06\n",encoding="utf-8")
    (qlib/"instruments"/"all.txt").write_text("SH600000 2026-01-05 2026-01-06\n",encoding="utf-8")
    for field in ("open","high","low","close","volume","money","factor"):
        (qlib/"features"/"SH600000"/f"{field}.day.bin").write_bytes(struct.pack("<fff",0.0,10.0,11.0))
    audit={"instruments":["SH600000"],"calendar_dates":["2026-01-05","2026-01-06"],"files":[{"symbol":"SH600000","row_count":2,"first_date":"2026-01-05","last_date":"2026-01-06"}]}
    result=validate_qlib_bin_outputs(qlib,audit)
    assert result["calendar_rows"]==2 and result["instrument_rows"]==1
    assert result["feature_bin_count"]==7


def test_qlib_bin_audit_accepts_official_dump_bin_lowercase_feature_directories(tmp_path):
    import struct
    from scripts.convert_qlib_csv_to_bin import validate_qlib_bin_outputs

    qlib = tmp_path / "qlib"
    (qlib / "calendars").mkdir(parents=True)
    (qlib / "instruments").mkdir()
    feature_dir = qlib / "features" / "sh600000"
    feature_dir.mkdir(parents=True)
    (qlib / "calendars" / "day.txt").write_text("2026-01-05\n2026-01-06\n", encoding="utf-8")
    (qlib / "instruments" / "all.txt").write_text("SH600000 2026-01-05 2026-01-06\n", encoding="utf-8")
    for field in ("open", "high", "low", "close", "volume", "money", "factor"):
        (feature_dir / f"{field}.day.bin").write_bytes(struct.pack("<fff", 0.0, 10.0, 11.0))
    audit = {
        "instruments": ["SH600000"], "calendar_dates": ["2026-01-05", "2026-01-06"],
        "files": [{"symbol": "SH600000", "row_count": 2, "first_date": "2026-01-05", "last_date": "2026-01-06"}],
    }
    result = validate_qlib_bin_outputs(qlib, audit)
    assert result["feature_bin_count"] == 7
    assert result["feature_files"][0]["file"].replace("\\", "/").startswith("features/sh600000/")


@pytest.mark.skipif(sys.platform == "win32", reason="case-insensitive filesystem")
def test_qlib_bin_audit_rejects_duplicate_case_feature_directories(tmp_path):
    import struct
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_bin_outputs

    qlib = tmp_path / "qlib"
    (qlib / "calendars").mkdir(parents=True)
    (qlib / "instruments").mkdir()
    for name in ("SH600000", "sh600000"):
        feature_dir = qlib / "features" / name
        feature_dir.mkdir(parents=True)
        for field in ("open", "high", "low", "close", "volume", "money", "factor"):
            (feature_dir / f"{field}.day.bin").write_bytes(struct.pack("<fff", 0.0, 10.0, 11.0))
    (qlib / "calendars" / "day.txt").write_text("2026-01-05\n2026-01-06\n", encoding="utf-8")
    (qlib / "instruments" / "all.txt").write_text("SH600000 2026-01-05 2026-01-06\n", encoding="utf-8")
    audit = {
        "instruments": ["SH600000"], "calendar_dates": ["2026-01-05", "2026-01-06"],
        "files": [{"symbol": "SH600000", "row_count": 2, "first_date": "2026-01-05", "last_date": "2026-01-06"}],
    }
    with pytest.raises(RuntimeError, match="duplicate feature instrument directory"):
        validate_qlib_bin_outputs(qlib, audit)


def test_qlib_csv_manifest_hash_mismatch_is_rejected(tmp_path):
    import json
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_csv_inputs
    _write_csv(tmp_path/"SH600000.csv",[["2026-01-05","10","11","9","10.5","100","1000","1"]])
    manifest={
        "format":"qlib_csv","symbols":1,"rows":1,
        "start_date":"2026-01-05","end_date":"2026-01-05",
        "files":[{"symbol":"SH600000","file":"SH600000.csv","row_count":1,"sha256":"bad"}],
    }
    (tmp_path/"qlib_export_manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
    with pytest.raises(ValueError,match="integrity check failed"):
        validate_qlib_csv_inputs(tmp_path)


def test_qlib_bin_audit_rejects_truncated_feature_for_instrument(tmp_path):
    import struct
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_bin_outputs

    qlib = tmp_path / "qlib"
    (qlib / "calendars").mkdir(parents=True)
    (qlib / "instruments").mkdir()
    feature_dir = qlib / "features" / "SH600000"
    feature_dir.mkdir(parents=True)
    (qlib / "calendars" / "day.txt").write_text("2026-01-05\n2026-01-06\n", encoding="utf-8")
    (qlib / "instruments" / "all.txt").write_text("SH600000 2026-01-05 2026-01-06\n", encoding="utf-8")
    for field in ("open", "high", "low", "close", "volume", "money", "factor"):
        (feature_dir / f"{field}.day.bin").write_bytes(struct.pack("<ff", 0.0, 10.0))
    audit = {
        "instruments": ["SH600000"], "calendar_dates": ["2026-01-05", "2026-01-06"],
        "files": [{"symbol": "SH600000", "row_count": 2, "first_date": "2026-01-05", "last_date": "2026-01-06"}],
    }
    with pytest.raises(RuntimeError, match="row count mismatch"):
        validate_qlib_bin_outputs(qlib, audit)


def test_qlib_bin_audit_rejects_instrument_interval_mismatch(tmp_path):
    import struct
    import pytest
    from scripts.convert_qlib_csv_to_bin import validate_qlib_bin_outputs

    qlib = tmp_path / "qlib"
    (qlib / "calendars").mkdir(parents=True)
    (qlib / "instruments").mkdir()
    feature_dir = qlib / "features" / "SZ000001"
    feature_dir.mkdir(parents=True)
    (qlib / "calendars" / "day.txt").write_text("2026-01-05\n2026-01-06\n", encoding="utf-8")
    (qlib / "instruments" / "all.txt").write_text("SZ000001 2026-01-05 2026-01-05\n", encoding="utf-8")
    for field in ("open", "high", "low", "close", "volume", "money", "factor"):
        (feature_dir / f"{field}.day.bin").write_bytes(struct.pack("<fff", 0.0, 10.0, 11.0))
    audit = {
        "instruments": ["SZ000001"], "calendar_dates": ["2026-01-05", "2026-01-06"],
        "files": [{"symbol": "SZ000001", "row_count": 2, "first_date": "2026-01-05", "last_date": "2026-01-06"}],
    }
    with pytest.raises(RuntimeError, match="interval mismatch"):
        validate_qlib_bin_outputs(qlib, audit)


def test_qlib_export_coverage_gate_requires_exact_date_range_and_baselines():
    import pytest
    from scripts.export_qlib_csv import _validate_export_coverage

    audit = {
        "status": "complete", "expected_start_date": "2026-01-05",
        "expected_end_date": "2026-01-06", "calendar_baseline_complete": True,
        "suspension_events_complete": True,
    }
    preferred = {"expected_rows": 2, "observed_rows": 2, "missing_rows": 0, "out_of_scope_rows": 0}
    _validate_export_coverage(
        audit, preferred, export_start=date(2026, 1, 5),
        export_end=date(2026, 1, 6), row_count=2,
    )
    with pytest.raises(ValueError, match="start date"):
        _validate_export_coverage(
            audit, preferred, export_start=date(2026, 1, 4),
            export_end=date(2026, 1, 6), row_count=2,
        )
    unverified = {**audit, "suspension_events_complete": False}
    with pytest.raises(ValueError, match="suspension-event baseline"):
        _validate_export_coverage(
            unverified, preferred, export_start=date(2026, 1, 5),
            export_end=date(2026, 1, 6), row_count=2,
        )


def test_qlib_export_lifecycle_gate_requires_exact_universe_and_verified_sources():
    import pytest
    from scripts.export_qlib_csv import _validate_lifecycle_coverage

    audit = {
        "status": "complete", "source_coverage_verified": True,
        "expected_start_date": "2020-01-01", "expected_end_date": "2026-12-31",
        "covered_symbols": ["SH600000", "SZ000001"],
        "missing_security_count": 0, "conflict_count": 0, "unknown_interval_count": 0,
    }
    _validate_lifecycle_coverage(
        audit, symbols=["SH600000", "SZ000001"],
        export_start=date(2020, 1, 1), export_end=date(2026, 12, 31),
    )
    with pytest.raises(ValueError, match="security universe"):
        _validate_lifecycle_coverage(
            {**audit, "covered_symbols": ["SH600000"]},
            symbols=["SH600000", "SZ000001"],
            export_start=date(2020, 1, 1), export_end=date(2026, 12, 31),
        )
    with pytest.raises(ValueError, match="source coverage"):
        _validate_lifecycle_coverage(
            {**audit, "source_coverage_verified": False},
            symbols=["SH600000", "SZ000001"],
            export_start=date(2020, 1, 1), export_end=date(2026, 12, 31),
        )
    with pytest.raises(ValueError, match="unknown security intervals"):
        _validate_lifecycle_coverage(
            {**audit, "unknown_interval_count": 1},
            symbols=["SH600000", "SZ000001"],
            export_start=date(2020, 1, 1), export_end=date(2026, 12, 31),
        )



def test_qlib_provider_readback_requires_exact_dates_and_all_fields():
    import pytest
    from scripts.validate_qlib_provider import FIELDS, validate_provider_rows

    expected = [{
        "date": date(2026, 1, 5),
        **{field: Decimal("10.0") for field in FIELDS},
    }, {
        "date": date(2026, 1, 6),
        **{field: Decimal("11.0") for field in FIELDS},
    }]
    actual = [dict(row) for row in expected]
    result = validate_provider_rows(expected, actual, symbol="SH600000")
    assert result["row_count"] == 2
    assert result["max_absolute_error"] == "0"

    with pytest.raises(ValueError, match="date mismatch"):
        validate_provider_rows(expected, actual[:1], symbol="SH600000")

    bad = [dict(row) for row in actual]
    bad[1]["close"] = Decimal("12")
    with pytest.raises(ValueError, match="value mismatch"):
        validate_provider_rows(expected, bad, symbol="SH600000")


def test_qlib_qfq_requires_exact_adjustment_coverage():
    import pytest
    from scripts.export_qlib_csv import _validate_adjustment_coverage

    audit = {
        "status": "complete", "source_coverage_verified": True,
        "expected_start_date": "2020-01-01", "covered_through_date": "2026-12-31",
        "coverage_as_of_date": "2026-12-31",
        "covered_symbols": ["SH600000"], "missing_security_count": 0,
        "missing_factor_count": 0, "conflict_count": 0, "unknown_terms_count": 0,
    }
    _validate_adjustment_coverage(
        audit, symbols=["SH600000"], export_start=date(2020, 1, 1),
        export_end=date(2026, 12, 31),
    )
    with pytest.raises(ValueError, match="verified as-of horizon"):
        _validate_adjustment_coverage(
            {**audit, "covered_through_date": "2026-12-30"},
            symbols=["SH600000"], export_start=date(2020, 1, 1),
            export_end=date(2026, 12, 31),
        )
    with pytest.raises(ValueError, match="valid coverage_as_of_date"):
        _validate_adjustment_coverage(
            {**audit, "coverage_as_of_date": None},
            symbols=["SH600000"], export_start=date(2020, 1, 1),
            export_end=date(2026, 12, 31),
        )
    with pytest.raises(ValueError, match="unknown corporate-action terms"):
        _validate_adjustment_coverage(
            {**audit, "unknown_terms_count": 1},
            symbols=["SH600000"], export_start=date(2020, 1, 1),
            export_end=date(2026, 12, 31),
        )


def test_qlib_factor_map_ignores_unrelated_market_wide_adjustment_rows():
    import pytest
    from scripts.export_qlib_csv import _factor_map, _qfq_factor

    rows = [
        {"security_code": "600000.SH", "ex_date": date(2026, 2, 1), "adjustment_factor": Decimal("2")},
        # Duplicate event in a different security is irrelevant to this export.
        {"security_code": "000001.SZ", "ex_date": date(2026, 2, 1), "adjustment_factor": Decimal("1.5")},
        {"security_code": "000001.SZ", "ex_date": date(2026, 2, 1), "adjustment_factor": Decimal("1.6")},
    ]
    factors = _factor_map(rows, date(2026, 1, 1), security_codes={"600000.SH"})
    assert _qfq_factor("600000.SH", date(2026, 1, 1), factors) == Decimal("0.5")
    assert "000001.SZ" not in factors

    with pytest.raises(ValueError, match="duplicate adjustment factor event"):
        _factor_map(rows, date(2026, 1, 1), security_codes={"600000.SH", "000001.SZ"})


def test_qlib_provider_lineage_rejects_changed_csv_or_bin_outputs(tmp_path):
    import hashlib
    import json
    import struct
    import pytest
    from scripts.validate_qlib_provider import FIELDS, validate_conversion_lineage

    csv_dir = tmp_path / "csv"
    qlib_dir = tmp_path / "qlib"
    csv_dir.mkdir()
    feature_dir = qlib_dir / "features" / "SH600000"
    feature_dir.mkdir(parents=True)
    csv_file = csv_dir / "SH600000.csv"
    _write_csv(csv_file, [[
        "2026-01-05", "10", "11", "9", "10.5", "100", "1000", "1",
    ]])

    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    export_manifest = csv_dir / "qlib_export_manifest.json"
    export_manifest.write_text(json.dumps({
        "format": "qlib_csv", "symbols": 1, "rows": 1,
        "start_date": "2026-01-05", "end_date": "2026-01-05",
        "files": [{
            "symbol": "SH600000", "file": "SH600000.csv",
            "row_count": 1, "sha256": sha(csv_file),
        }],
    }), encoding="utf-8")

    feature_files = []
    for field in FIELDS:
        feature = feature_dir / f"{field}.day.bin"
        feature.write_bytes(struct.pack("<ff", 0.0, 10.0))
        feature_files.append({
            "file": f"features/SH600000/{field}.day.bin",
            "size_bytes": feature.stat().st_size, "sha256": sha(feature),
        })
    calendar = qlib_dir / "calendars" / "day.txt"
    calendar.parent.mkdir()
    calendar.write_text("2026-01-05\n", encoding="utf-8")
    instruments = qlib_dir / "instruments" / "all.txt"
    instruments.parent.mkdir()
    instruments.write_text("SH600000 2026-01-05 2026-01-05\n", encoding="utf-8")

    conversion = {
        "status": "completed",
        "input_audit": {
            "export_manifest_sha256": sha(export_manifest),
            "instrument_count": 1, "row_count": 1,
            "calendar_date_count": 1, "instruments": ["SH600000"],
        },
        "output_audit": {
            "instrument_rows": 1, "calendar_rows": 1,
            "feature_bin_count": len(FIELDS), "feature_files": feature_files,
            "calendar_sha256": sha(calendar), "instruments_sha256": sha(instruments),
        },
    }
    (qlib_dir / "asharedata_conversion_manifest.json").write_text(
        json.dumps(conversion), encoding="utf-8",
    )
    result = validate_conversion_lineage(qlib_dir, csv_dir)
    assert result["feature_bin_count"] == len(FIELDS)
    assert result["instrument_count"] == 1

    (feature_dir / "open.day.bin").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="BIN output integrity"):
        validate_conversion_lineage(qlib_dir, csv_dir)



def test_qlib_export_plan_captures_exact_symbol_date_and_row_counts():
    from scripts.plan_qlib_export import build_export_plan

    rows = [
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5), "reconciliation_status": "preferred"},
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 6), "reconciliation_status": "preferred"},
        {"security_code": "000001.SZ", "trade_date": date(2026, 1, 5), "reconciliation_status": "preferred"},
    ]
    plan = build_export_plan(
        rows, stock_daily_manifest_id="daily-manifest",
        start=date(2026, 1, 5), end=date(2026, 1, 6),
    )
    assert plan["plan_only"] is True
    assert plan["symbols"] == 2 and plan["rows"] == 3
    assert plan["files"] == [
        {"symbol": "SH600000", "first_date": "2026-01-05", "last_date": "2026-01-06", "row_count": 2},
        {"symbol": "SZ000001", "first_date": "2026-01-05", "last_date": "2026-01-05", "row_count": 1},
    ]


def test_qlib_export_plan_rejects_duplicate_daily_rows():
    import pytest
    from scripts.plan_qlib_export import build_export_plan

    rows = [
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5), "reconciliation_status": "preferred"},
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5), "reconciliation_status": "preferred"},
    ]
    with pytest.raises(ValueError, match="duplicate preferred stock bar"):
        build_export_plan(
            rows, stock_daily_manifest_id="daily-manifest",
            start=date(2026, 1, 5), end=date(2026, 1, 5),
        )


def test_qlib_export_requires_exact_plan_and_selected_rows():
    import pytest
    from scripts.export_qlib_csv import _validate_export_plan

    rows = [
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)},
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 6)},
    ]
    plan = {
        "format": "qlib_csv", "plan_only": True,
        "stock_daily_manifest_id": "daily-manifest",
        "start_date": "2026-01-05", "end_date": "2026-01-06",
        "allow_conflict_rows": False, "conflict_rows_in_export_range": 0,
        "symbols": 1, "rows": 2,
        "files": [{
            "symbol": "SH600000", "first_date": "2026-01-05",
            "last_date": "2026-01-06", "row_count": 2,
        }],
    }
    _validate_export_plan(
        plan, rows=rows, stock_daily_manifest_id="daily-manifest",
        export_start=date(2026, 1, 5), export_end=date(2026, 1, 6),
        conflict_count=0, allow_conflicts=False,
    )
    with pytest.raises(ValueError, match="row counts do not match"):
        _validate_export_plan(
            {**plan, "files": [{**plan["files"][0], "row_count": 1}]},
            rows=rows, stock_daily_manifest_id="daily-manifest",
            export_start=date(2026, 1, 5), export_end=date(2026, 1, 6),
            conflict_count=0, allow_conflicts=False,
        )



def test_qlib_export_source_manifest_reader_checks_file_hash_and_row_count(tmp_path):
    import hashlib
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pytest
    from scripts.export_qlib_csv import _read_manifest_rows

    root = tmp_path / "data"
    root.mkdir()
    path = root / "bars.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)},
    ]), path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    class Catalog:
        def list_manifests(self, dataset):
            return [{
                "manifest_id": "daily-1", "quality_status": "passed",
                "row_count": 1,
            }]

        def list_files(self, manifest_id):
            return [{"file_path": "bars.parquet", "sha256": digest}]

    rows = _read_manifest_rows(Catalog(), root, "stock_daily_preferred", "daily-1")
    assert len(rows) == 1

    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(ValueError, match="checksum mismatch"):
        _read_manifest_rows(Catalog(), root, "stock_daily_preferred", "daily-1")


def test_qlib_export_source_manifest_reader_rejects_path_traversal(tmp_path):
    import hashlib
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pytest
    from scripts.export_qlib_csv import _read_manifest_rows

    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"security_code": "600000.SH", "trade_date": date(2026, 1, 5)},
    ]), outside)
    digest = hashlib.sha256(outside.read_bytes()).hexdigest()

    class Catalog:
        def list_manifests(self, dataset):
            return [{
                "manifest_id": "daily-1", "quality_status": "passed",
                "row_count": 1,
            }]

        def list_files(self, manifest_id):
            return [{"file_path": "../outside.parquet", "sha256": digest}]

    with pytest.raises(ValueError, match="escapes data root"):
        _read_manifest_rows(Catalog(), root, "stock_daily_preferred", "daily-1")


def test_qlib_provider_readback_rejects_feature_bin_path_traversal(tmp_path, monkeypatch):
    import hashlib
    import json
    import pytest
    from scripts.validate_qlib_provider import validate_conversion_lineage

    qlib_dir = tmp_path / "qlib"
    csv_dir = tmp_path / "csv"
    qlib_dir.mkdir()
    csv_dir.mkdir()
    export_path = csv_dir / "qlib_export_manifest.json"
    export_path.write_text("{}", encoding="utf-8")
    export_sha = hashlib.sha256(export_path.read_bytes()).hexdigest()
    (qlib_dir / "asharedata_conversion_manifest.json").write_text(json.dumps({
        "status": "completed",
        "input_audit": {
            "export_manifest_sha256": export_sha,
            "instrument_count": 1, "row_count": 1,
            "calendar_date_count": 1, "instruments": ["SH600000"],
        },
        "output_audit": {
            "instrument_rows": 1, "calendar_rows": 1,
            "feature_bin_count": 7,
            "feature_files": [{"file": "../outside.bin", "size_bytes": 0, "sha256": "x"}]
                            + [{} for _ in range(6)],
        },
    }), encoding="utf-8")
    monkeypatch.setattr(
        "scripts.convert_qlib_csv_to_bin.validate_qlib_csv_inputs",
        lambda _path: {
            "instrument_count": 1, "row_count": 1,
            "instruments": ["SH600000"],
        },
    )
    with pytest.raises(ValueError, match="escapes provider directory"):
        validate_conversion_lineage(qlib_dir, csv_dir)
