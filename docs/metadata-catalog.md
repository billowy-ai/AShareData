# A1.6 数据源登记、Manifest、版本与血缘

## 目标与边界

A1.6 为数据资产建立可追溯元数据层。原始数据和标准化/派生 Parquet 文件仍保存在文件系统；DuckDB 只保存来源、数据集版本、Manifest 文件索引和血缘，不复制行情数据。

## 数据源登记

唯一机器可读配置为 configs/sources/registry.yaml。每个来源包含稳定的 source_id、名称、来源类型、状态、优先级、支持的数据域和说明。状态含义：

- configured：已纳入配置，尚不代表接口验证通过。
- unverified：已登记但接口能力未验证。
- validated：对应接口和字段已完成实测。
- disabled：当前不参与采集。

来源优先级只是采集/核验策略提示，不代表自动覆盖冲突数据。TQCenter 为主要行情源，AKShare 为补充源；BaoStock 保留为历史/参考来源；巨潮资讯和交易所为公告证据与核验来源。不登记 Tushare。

## Manifest 契约

DatasetManifest 记录 dataset_name、dataset_version、layer、source_id、collected_at、run_id、schema_registry_version、code_version、文件相对路径、SHA-256、字节数、可选行数和 Schema fingerprint、总行数、数据日期范围、父 Manifest ID、参数和质量状态。

Manifest ID 是规范化 JSON payload 的 SHA-256，因此相同元数据内容会产生相同 ID。文件记录通过分块读取计算 SHA-256。Manifest 写入采用临时文件和同目录硬链接发布，避免覆盖已有内容；目标文件系统不支持硬链接时会明确失败。

文件路径必须是 Manifest 根目录下的相对路径，拒绝绝对路径和路径穿越。collected_at 必须带时区并统一转为 UTC。数据版本由调用方显式提供；不自动将“最新采集”覆盖为唯一历史版本。

## DuckDB 元数据目录

MetadataCatalog 管理以下表：

- data_sources：来源定义；
- datasets：数据集及最新登记版本指针；
- manifests：每次采集/转换的版本记录；
- manifest_files：文件级校验和、大小、行数和 Schema fingerprint；
- manifest_lineage：父子 Manifest 关系。

注册派生 Manifest 时，父 Manifest 必须先存在。来源 ID 必须已登记。元数据写入使用事务；失败时回滚。重复 Manifest ID 采用幂等插入，不覆盖已有文件记录。

## 最小用法

```python
from datetime import datetime, timezone
from pathlib import Path

from ashare_data.metadata import (
    MetadataCatalog, build_manifest, file_record,
    load_source_registry, write_manifest,
)

registry = load_source_registry("configs/sources/registry.yaml")
with MetadataCatalog("metadata/catalog.duckdb") as catalog:
    catalog.register_source_registry(registry)
    root = Path("data/normalized/market/stock_daily")
    file_info = file_record(root / "year=2026" / "part-000.parquet", root=root)
    manifest = build_manifest(
        dataset_name="stock_daily", dataset_version="2026.12.18.1",
        layer="NORMALIZED", source_id="tqcenter",
        collected_at=datetime.now(timezone.utc), run_id="collector-run-001",
        schema_registry_version="1.0.0", code_version="git-commit-sha",
        files=[file_info], row_count=file_info.row_count or 0,
    )
    manifest_path = write_manifest(manifest, "metadata/manifests")
    catalog.register_manifest(manifest, manifest_path=manifest_path)
```

## 测试

```bash
PYTHONPATH=src python -m pytest tests/unit/test_metadata_registry.py tests/unit/test_dataset_manifest.py tests/unit/test_metadata_catalog.py -q
```

测试覆盖来源配置校验、重复 YAML key、文件 SHA-256、路径安全、Manifest 内容哈希和篡改检测、序列化往返、DuckDB 持久化、来源/父版本约束及 lineage 查询。

## 当前限制

- A1.6 提供登记与元数据 API；A1.7 再把采集/标准化任务自动接入。
- 文件 SHA-256 在 Manifest 创建时计算；当前不自动验证 Parquet 内容与 Schema Registry 的一致性，该项纳入 A1.8。
- 数据集最新版本指针用于快速发现最近登记版本，不作为删除或覆盖旧版本的依据。
- Windows 硬链接行为沿用 A1.4 的已知限制，本阶段不新增 Windows runner。
