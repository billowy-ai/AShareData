from datetime import datetime, timezone
from pathlib import Path

from scripts.publish_index_master import load_index_master


def test_publish_index_master_normalizes_curated_registry():
    root = Path(__file__).resolve().parents[2]
    rows = load_index_master(
        root / "configs/indexes/cn_important.yaml",
        collected_at=datetime(2026,12,18,tzinfo=timezone.utc),
    )
    assert len(rows) == 8
    assert rows[0]["market"] == "CN"
    assert rows[0]["index_code"] == "000001.SH"
    assert rows[0]["baostock_symbol"] == "sh.000001"
    assert rows[0]["index_registry_version"] == "1.0.0"


def test_publish_index_master_cli_is_idempotent(tmp_path):
    import json
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    command = [
        sys.executable, str(root / "scripts/publish_index_master.py"),
        "--run-id","index-master-e2e",
        "--data-root",str(tmp_path/"data"),
        "--manifest-root",str(tmp_path/"manifests"),
        "--catalog-path",str(tmp_path/"catalog.duckdb"),
    ]
    env = {**os.environ, "PYTHONPATH":str(root/"src")}
    first = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    assert first.returncode == 0, first.stdout + first.stderr
    assert json.loads(first.stdout)["reused"] is False
    second = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    assert second.returncode == 0, second.stdout + second.stderr
    assert json.loads(second.stdout)["reused"] is True


def test_index_master_rejects_exchange_code_mismatch(tmp_path):
    import yaml
    import pytest

    root = Path(__file__).resolve().parents[2]
    data = yaml.safe_load((root / "configs/indexes/cn_important.yaml").read_text(encoding="utf-8"))
    data["indexes"][0]["exchange"] = "SZ"
    path = tmp_path / "bad-indexes.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="exchange does not match"):
        load_index_master(path, collected_at=datetime(2026,12,18,tzinfo=timezone.utc))
