import importlib.util
import json
import sys
from pathlib import Path

from ashare_data.metadata import read_manifest


ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    path = ROOT / "scripts/collect_security_master.py"
    spec = importlib.util.spec_from_file_location("collect_security_master_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tqcenter_security_master_cli_chunks_explicit_codes_and_preserves_raw_lineage(
    tmp_path, monkeypatch, capsys,
):
    module = _load_script()
    calls = []

    class FakeCollector:
        source_id = "tqcenter"
        dataset_name = "security_master"

        def __init__(self, *, initialize_path=None):
            pass

        def collect(self, request):
            calls.append(request.security_codes)
            assert 1 <= len(request.security_codes) <= 10
            return [{
                "security_code": code,
                "Code": code.split(".")[0],
                "Name": f"样本{code[:6]}",
                "J_start": "20000101",
                "IsSTGP": "0",
            } for code in request.security_codes]

    monkeypatch.setattr(module, "TQCenterBatchSecurityMasterCollector", FakeCollector)
    codes = [f"{value:06d}.SZ" for value in range(1, 12)]
    args = [
        "collect_security_master.py",
        "--security-codes", ",".join(codes),
        "--run-id", "tq-security-sample",
        "--data-root", str(tmp_path / "data"),
        "--manifest-root", str(tmp_path / "manifests"),
        "--catalog-path", str(tmp_path / "catalog.duckdb"),
    ]
    monkeypatch.setattr(sys, "argv", args)
    assert module.main() == 0
    first = json.loads(capsys.readouterr().out)
    assert first["requested_security_count"] == 11
    assert first["batch_size"] == 10
    assert first["batch_count"] == 2
    assert [item["normalized_row_count"] for item in first["batches"]] == [10, 1]
    assert len(calls) == 2

    for item in first["batches"]:
        manifest = read_manifest(item["manifest_path"])
        assert manifest.parent_manifest_ids == (item["raw_manifest_id"],)
        assert manifest.parameters["snapshot_id"] == "tq-security-sample"

    # Repeating the same snapshot reuses RAW and NORMALIZED manifests without
    # invoking the provider a second time or overwriting immutable Parquet.
    monkeypatch.setattr(sys, "argv", args)
    assert module.main() == 0
    second = json.loads(capsys.readouterr().out)
    assert all(item["normalized_reused"] for item in second["batches"])
    assert len(calls) == 2



def test_tqcenter_security_master_cli_discovers_all_a_shares_before_batch_details(
    tmp_path, monkeypatch, capsys,
):
    module = _load_script()
    discovered = []
    requested_batches = []

    class FakeUniverseCollector:
        source_id = "tqcenter"
        dataset_name = "security_universe"

        def __init__(self, *, initialize_path=None):
            pass

        def collect(self, request):
            discovered.append(dict(request.parameters))
            assert request.security_codes == ()
            return [
                {"Code": "600000", "Name": "浦发银行", "security_code": "600000.SH",
                 "universe_market": "50", "security_type": "stock"},
                {"Code": "000001", "Name": "平安银行", "security_code": "000001.SZ",
                 "universe_market": "50", "security_type": "stock"},
                {"Code": "430047", "Name": "诺思兰德", "security_code": "430047.BJ",
                 "universe_market": "53", "security_type": "stock"},
            ]

    class FakeBatchCollector:
        source_id = "tqcenter"
        dataset_name = "security_master"

        def __init__(self, *, initialize_path=None):
            pass

        def collect(self, request):
            requested_batches.append(request.security_codes)
            return [{
                "security_code": code, "Code": code.split(".")[0],
                "Name": f"样本{code[:6]}", "J_start": "20000101",
                "IsSTGP": "0",
            } for code in request.security_codes]

    monkeypatch.setattr(module, "TQCenterAShareUniverseCollector", FakeUniverseCollector)
    monkeypatch.setattr(module, "TQCenterBatchSecurityMasterCollector", FakeBatchCollector)
    args = [
        "collect_security_master.py", "--all-a-shares",
        "--run-id", "tq-all-a-shares",
        "--data-root", str(tmp_path / "data"),
        "--manifest-root", str(tmp_path / "manifests"),
        "--catalog-path", str(tmp_path / "catalog.duckdb"),
    ]
    monkeypatch.setattr(sys, "argv", args)
    assert module.main() == 0
    result = json.loads(capsys.readouterr().out)

    assert discovered == [{"snapshot_id": "tq-all-a-shares", "market": "50+53", "list_type": 1}]
    assert requested_batches == [
        ("600000.SH", "000001.SZ", "430047.BJ"),
    ]
    assert result["requested_security_count"] == 3
    assert result["universe_discovery"] == "tqcenter_market_50_plus_53"
    assert result["universe_raw_manifest_id"]
    assert result["live_scope"] == "TQCenter market='50' SH/SZ plus market='53' BSE A-share stock universe only"
