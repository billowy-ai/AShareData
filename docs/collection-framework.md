# A1.7 统一采集框架

## 目标与边界

A1.7 提供可复用的 Python 采集执行层。每个数据源/数据集只实现提取逻辑，通用层负责请求范围校验、运行隔离、原始数据归档、有限重试、Manifest 生成和 DuckDB 元数据登记。

本阶段只使用模拟 Collector 验证框架，不调用 TQCenter、AKShare、交易所或巨潮资讯，不启动历史全量采集。来源适配器按数据域在 B/C/D/E 阶段逐步实现和实测。

## Collector 契约

- `BaseCollector.collect(request)`：返回 source-native Mapping 记录的可迭代对象。
- `CollectorRegistry`：按 `(source_id, dataset_name)` 唯一注册和解析 Collector，禁止重复注册。
- `CollectionRequest`：明确来源、数据集、唯一 run_id、起止日期、证券范围、参数和数据版本。
- 日期范围为闭区间；证券代码必须携带 SH/SZ/BJ 后缀。
- 如果返回记录包含 `trade_date` / `effective_date` 或 `security_code`，引擎会检查是否超出请求范围。适配器仍需在接口请求侧实施相同过滤，不能依赖事后过滤来节省接口额度。

## 执行流程

1. 加载并校验 `configs/sources/registry.yaml`，自动登记来源到 DuckDB。
2. 验证来源存在且未 disabled，按来源和数据集解析 Collector。
3. 使用调用方提供的 `run_id` 作为幂等键；同一个 run_id 绑定唯一请求指纹。不同请求不得复用 run_id。
4. 将请求描述写入 `data/raw/{source}/{dataset}/{run_id}/request.json`。
5. 将原始记录写入同目录 `records.jsonl`，保留源字段，不做标准化转换；日期/时间使用 ISO 8601，Decimal 使用字符串，键按字典序排序。
6. 先写同目录临时文件，再使用硬链接原子发布，默认不覆盖。临时网络故障最多重试配置次数（默认 2 次）；参数、记录类型、范围错误不重试。
7. 生成 `raw_{dataset}` Manifest，记录文件 SHA-256、行数、日期范围、请求指纹和代码版本。
8. 写入 Manifest 文件，并将来源、Manifest 和文件元数据登记到 DuckDB。

相同 run_id 和相同请求再次执行时，返回已有 Manifest，不重新调用来源；相同 run_id 对应不同请求时拒绝执行。若原始文件已发布但元数据登记中断，重试会校验请求描述并复用已归档文件，补齐 Manifest 和 Catalog。

## 文件布局

```text
data/raw/
  akshare/
    stock_daily/
      sample-run-001/
        request.json
        records.jsonl

metadata/manifests/
  raw_stock_daily/
    <manifest-sha256>.json
```

原始 JSONL 是来源记录归档，不是标准化数据集。后续 Normalizer 将负责 Schema Registry 校验、字段映射、单位转换、去重和 Parquet 发布。

## 最小用法

```python
from datetime import date
from ashare_data.collection import (
    BaseCollector, CollectionEngine, CollectionRequest, CollectorRegistry,
)
from ashare_data.metadata import MetadataCatalog

class ExampleCollector(BaseCollector):
    source_id = "akshare"
    dataset_name = "stock_daily"

    def collect(self, request):
        # Replace with a bounded source API call in a source-specific adapter.
        yield {
            "security_code": "600000.SH",
            "trade_date": "2026-12-18",
            "close": "10.50",
        }

registry = CollectorRegistry()
registry.register(ExampleCollector())

with MetadataCatalog("metadata/catalog.duckdb") as catalog:
    engine = CollectionEngine(
        registry_path="configs/sources/registry.yaml",
        raw_root="data/raw",
        manifest_root="metadata/manifests",
        catalog=catalog,
        collectors=registry,
        code_version="git-commit-sha",
    )
    result = engine.run(CollectionRequest(
        source_id="akshare",
        dataset_name="stock_daily",
        run_id="manual-sample-001",
        start_date=date(2026, 12, 18),
        end_date=date(2026, 12, 18),
        security_codes=("600000.SH",),
    ))
```

## 测试

```bash
PYTHONPATH=src python -m pytest tests/unit/test_collection_engine.py -q
```

测试使用 FakeCollector，覆盖原始 JSONL、Manifest 和 Catalog 登记、重复运行幂等、run_id 请求冲突、临时连接错误重试、参数/范围错误不重试、证券和日期边界及重复 Collector 注册。

## 当前限制与后续

- 当前没有 TQCenter/AKShare 的真实数据源适配器；适配器必须在后续数据域任务中分别开发和实测。
- 当前 RAW 使用 JSONL，尚未实现原始响应二进制/PDF 归档；公告 PDF 原件归后续公告采集器扩展。
- 当前未实现并发任务队列、速率限制、断点续采和进度持久化；后续按真实接口限流与任务规模确定。
- 当前不自动做 NORMALIZED Parquet 转换；归一化与数据质量校验属于 A1.8 及各数据域采集任务。
- 无行记录仍会保留一个空 JSONL 和 Manifest，最终是否接受空数据集由 A1.8 质量规则判断。
- 原子发布沿用 A1.4 的硬链接文件系统要求；Windows 行为暂不验证。
