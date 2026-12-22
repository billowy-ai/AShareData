from datetime import date


def test_lifecycle_table_preserves_cross_source_conflicts_and_deduplicates(tmp_path):
    from ashare_data.security_pipeline import build_lifecycle_event_table
    from ashare_data.schema.registry import load_registry
    from ashare_data.quality.validator import QualityValidator
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    validator = QualityValidator(
        root / "configs/schemas/registry.yaml",
        root / "configs/quality/rules.yaml",
    )
    table, report, conflicts = build_lifecycle_event_table({
        "tqcenter": [{
            "security_code": "600000.SH", "J_start": "19991110",
            "IsQuitGP": "1",
        }],
        "baostock": [{
            "code": "sh.600000", "type": "1", "ipoDate": "1999-11-11",
            "outDate": "", "status": "1",
        }],
    }, registry_path=root / "configs/schemas/registry.yaml",
       validator=validator, run_id="lifecycle-test")
    assert report.passed
    assert table.num_rows == 2
    assert {row.as_py() for row in table["event_type"]} == {"listing"}
    assert len(conflicts) == 1
    assert conflicts[0]["source_dates"] == ["1999-11-10", "1999-11-11"]


def test_baostock_lifecycle_collector_is_injectable_and_filters_non_stocks():
    from types import SimpleNamespace
    from ashare_data.collection.lifecycle import BaoStockLifecycleCollector
    from ashare_data.collection.protocol import CollectionRequest

    class Result:
        fields = ["code", "type", "ipoDate", "outDate", "status"]
        def __init__(self):
            self.rows = [
                ["sh.600000", "1", "1999-11-10", "", "1"],
                ["sh.510300", "2", "2012-05-28", "", "1"],
            ]
            self.index = 0
        def next(self):
            return self.index < len(self.rows)
        def get_row_data(self):
            row = self.rows[self.index]
            self.index += 1
            return row

    calls = []
    collector = BaoStockLifecycleCollector(
        login=lambda: SimpleNamespace(error_code="0"),
        query_stock_basic=lambda: Result(),
        logout=lambda: calls.append("logout"),
    )
    request = CollectionRequest("baostock", "security_lifecycle_source", "lifecycle-test")
    rows = list(collector.collect(request))
    assert len(rows) == 1
    assert rows[0]["code"] == "sh.600000"
    assert calls == ["logout"]
