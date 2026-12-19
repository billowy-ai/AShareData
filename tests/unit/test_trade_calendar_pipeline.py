from datetime import date, datetime, timezone
import json
from pathlib import Path

from ashare_data.calendar import reconcile_market_trade_calendar
from ashare_data.collection.calendar import AKShareCalendarCollector, BaoStockCalendarCollector, TQCenterCalendarCollector
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.metadata import MetadataCatalog
from ashare_data.quality.validator import QualityValidator

ROOT=Path(__file__).resolve().parents[2]
START=date(2026,12,14)
END=date(2026,12,18)
NOW=datetime(2026,12,18,tzinfo=timezone.utc)

def test_three_provider_calendar_raw_to_normalized_manifest_lineage(tmp_path):
    source_rows={
      "baostock":[{"calendar_date":"2026-12-14","is_trading_day":"1"},{"calendar_date":"2026-12-15","is_trading_day":"0"}],
      "akshare":[{"calendar_date":"2026-12-15","is_trading_day":"1"},{"calendar_date":"2026-12-16","is_trading_day":"1"}],
      "tqcenter":[{"calendar_date":"2026-12-16","is_trading_day":"1"}],
    }
    collectors=CollectorRegistry()
    collectors.register(BaoStockCalendarCollector(lambda *_:source_rows["baostock"]))
    collectors.register(AKShareCalendarCollector(lambda *_:source_rows["akshare"]))
    collectors.register(TQCenterCalendarCollector(lambda *_:source_rows["tqcenter"]))
    data_root=tmp_path/"data"
    with MetadataCatalog(tmp_path/"catalog.duckdb") as catalog:
        engine=CollectionEngine(registry_path=ROOT/"configs/sources/registry.yaml",
            raw_root=data_root/"raw",manifest_root=tmp_path/"manifests",catalog=catalog,
            collectors=collectors,code_version="fixture")
        raw_results={}
        raw_records={}
        for source in ("baostock","akshare","tqcenter"):
            result=engine.run(CollectionRequest(source,"trade_calendar_raw",f"calendar-e2e-{source}",
                start_date=START,end_date=END,parameters={"market":"CN"}))
            raw_results[source]=result
            with result.raw_file.open(encoding="utf-8") as stream:
                raw_records[source]=[json.loads(line) for line in stream if line.strip()]
        rows,warnings=reconcile_market_trade_calendar(raw_records,market="CN",collected_at=NOW,
            start_date=START,end_date=END)
        assert len(warnings)==1
        by_date={row["trade_date"]:row for row in rows}
        assert by_date[date(2026,12,15)]["is_open"] is False
        assert by_date[date(2026,12,16)]["source"]=="akshare+tqcenter"
        validator=QualityValidator(ROOT/"configs/schemas/registry.yaml",ROOT/"configs/quality/rules.yaml")
        table,report=build_dataset_table(rows,dataset_name="trade_calendar",
            registry_path=ROOT/"configs/schemas/registry.yaml",validator=validator,
            run_id="calendar-e2e-normalized",expected_start_date=START,expected_end_date=END)
        manifest,path=publish_dataset(table,dataset_name="trade_calendar",
            path=data_root/"normalized"/"market"/"trade_calendar"/"CN"/"fixture.parquet",
            data_root=data_root,manifest_root=tmp_path/"manifests",catalog=catalog,
            source_id=None,run_id="calendar-e2e-normalized",dataset_version="1.4.0",
            schema_registry_path=ROOT/"configs/schemas/registry.yaml",code_version="fixture",
            quality_report=report,parent_manifest_ids=tuple(raw_results[s].manifest_id for s in source_rows),
            min_date=min(row["trade_date"] for row in rows),max_date=max(row["trade_date"] for row in rows),
            parameters={"market":"CN","conflict_warnings":warnings})
        assert path.exists()
        assert set(catalog.lineage(manifest.manifest_id))=={r.manifest_id for r in raw_results.values()}
        assert catalog.list_manifests("trade_calendar")[0]["manifest_id"]==manifest.manifest_id


def test_tqcenter_native_calendar_uses_documented_bounded_sh_query(monkeypatch):
    from ashare_data.collection import tqcenter_client
    from ashare_data.collection.calendar import fetch_tqcenter_trading_dates

    calls = []
    class FakeTQ:
        def get_trading_dates(self, **kwargs):
            calls.append(kwargs)
            return ["20261214", "20261215", "20261216"]
    fake = FakeTQ()
    monkeypatch.setattr(tqcenter_client, "get_tqcenter_client", lambda path: fake)
    rows = fetch_tqcenter_trading_dates(
        START, END, initialize_path="C:/tdx/calendar.py", market="SH",
    )
    assert calls == [{
        "market": "SH", "start_time": "20261214",
        "end_time": "20261218", "count": -1,
    }]
    assert [row["calendar_date"] for row in rows] == [
        "2026-12-14", "2026-12-15", "2026-12-16",
    ]
    assert all(row["is_trading_day"] == "1" for row in rows)
