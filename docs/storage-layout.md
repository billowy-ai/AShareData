# A1.3 数据目录、分区与文件命名规范

- 任务：A1.3
- 版本：1.0.0\n- 状态：已完成（标准目录初始化器、布局检查器和专项测试已实现）
- 日期：2026-12-18
- 关联规范：[Schema 与数据字典](data-schema.md)

## 1. 设计目标

1. RAW、NORMALIZED、DERIVED 三层物理隔离，禁止派生结果覆盖原始事实。
2. 路径可读、稳定、可脚本化；路径表达数据集与分区，不承载不稳定的业务解释。
3. 控制小文件数量；禁止每只股票/每日单独生成一个 Parquet 文件。
4. 同一数据集可以按批次增量写入，并可定位、校验、回滚和重建。
5. 现有 `data/st/` 历史文件只读保留；新规范不要求在 A1.3 迁移或重命名旧文件。

## 2. 目标目录树

```text
configs/
  sources/
  schemas/
  collection/
data/
  raw/
    tqcenter/
    akshare/
    cninfo/
    exchange/
  normalized/
    reference/
      security/
      calendar/
    market/
      stock_daily/
      index_daily/
      sector_daily/
    corporate_actions/
    events/
      security_events/
      trading_status/
    financial/
    shareholders/
    industry/
  derived/
    adjusted/
      forward/
      backward/
      dynamic/
    factors/
      alpha158/
      alpha191/
      financial/
      shareholder/
      industry/
    qlib/
      csv/
      bin/
    research/
metadata/
  catalog.duckdb
  manifests/
  quality_reports/
scripts/
  collectors/
  normalizers/
  validators/
  exporters/
tests/
  unit/
  integration/
  data_quality/
docs/
```

目录按数据域建立，不按来源字段或单一证券建立。只有实际需要的数据域才创建目录，不需要预先创建空目录。现有历史归档 `data/st/` 保留，不与新 NORMALIZED 路径混写。

## 3. 路径规范

### 3.1 RAW 原始数据

建议格式：

```text
data/raw/{source}/{dataset}/ingest_date=YYYY-MM-DD/batch_id={batch_id}/{original_filename}
```

示例：

```text
data/raw/tqcenter/stock_daily/ingest_date=2026-12-18/batch_id=20261218T021500Z_01/stock_daily.csv.gz
data/raw/akshare/delisted/ingest_date=2026-12-18/batch_id=20261218T030000Z_01/delisted_sh.csv
data/raw/cninfo/announcements/ingest_date=2026-12-18/batch_id=20261218T040000Z_01/notice_123456.pdf
```

约束：

- source 使用稳定小写标识：`tqcenter`、`akshare`、`cninfo`、`exchange` 等。
- dataset 使用统一数据集名；同一数据集不同接口通过 manifest 的 source_endpoint 区分。
- ingest_date 使用采集任务启动所在的 UTC 日期；精确时间写入 manifest。
- batch_id 全局唯一且可读，建议 UTC 时间戳加短序号/随机标识；不可用证券代码作为批次 ID。
- RAW 文件名尽量保留来源原文件名；若来源无文件名，使用稳定数据集名加批次序号。
- 不覆盖已有 RAW 文件；重新采集生成新 batch_id。
- 原始 PDF/JSON/CSV 等按来源原样保存；压缩方式只在 manifest 中声明，不改变来源内容语义。

### 3.2 NORMALIZED 标准化数据

建议格式：

```text
data/normalized/{domain}/{dataset}/schema_version={schema_version}/{partition_key}={partition_value}/part-{batch_id}-{sequence}.parquet
```

推荐分区：

| 数据集 | 推荐分区 | 文件排序建议 |
|---|---|---|
| security_master | 通常不分区 | security_code |
| security_lifecycle | effective_year 或不分区 | security_code, effective_date |
| trade_calendar | exchange | exchange, trade_date |
| stock_daily | year, exchange | security_code, trade_date |
| index_daily | year | instrument_code, trade_date |
| sector_daily | year, classification_system | sector_code, trade_date |
| corporate_actions | ex_year（无 ex_date 时按 announcement_year） | security_code, ex_date, event_id |
| security_events | effective_year（无生效日时 announcement_year） | security_code, effective_date, event_id |
| trading_status_events | effective_year | security_code, effective_date |
| financial_statements | report_year, statement_type | security_code, report_period, announcement_date |
| industry_members | classification_system, classification_version | industry_code, valid_from, member_code |
| shareholder_events | announcement_year | security_code, announcement_date, event_id |

说明：

- 年分区使用四位自然年，例如 `year=2026`；日期字段仍是 Parquet DATE，不转成字符串分区列后丢失原字段。
- 分区键应低基数且能显著减少扫描；不要按 security_code 分区。
- 单文件大小以约 128–512 MiB 为优化目标，不是强制门槛；小数据集允许一个或少量文件。
- 分区内按业务主键排序/聚簇，便于过滤和压缩；Parquet 不保证物理排序语义，读取方仍应按需排序。
- 小批次增量写入可先形成独立 part 文件，定期 compact；compact 必须保持业务键唯一并更新 manifest。
- 分区字段应避免同时出现在路径和 Parquet 数据列造成重复字段冲突；实际写入实现需明确 Hive partition columns 的读取策略。

### 3.3 DERIVED 派生数据

建议格式：

```text
data/derived/{product}/{dataset}/data_version={data_version}/{partition_key}={partition_value}/part-{run_id}-{sequence}.{format}
```

示例：

```text
data/derived/adjusted/daily/schema_version=1.0.0/adjustment_mode=dynamic/year=2026/part-run20261218_01-000.parquet
data/derived/factors/alpha158/schema_version=1.0.0/year=2026/part-run20261218_02-000.parquet
data/derived/qlib/csv/data_version=v1/instrument=all/features.csv
data/derived/qlib/bin/data_version=v1/calendars/day.txt
```

DERIVED 必须在 manifest 记录输入数据集及版本、计算参数、代码 commit、运行 ID、输出 schema_version 和质量报告。改变因子公式、复权规则或输入版本时生成新 data_version，不覆盖旧结果。

## 4. 命名规则

| 对象 | 规则 | 示例 |
|---|---|---|
| 目录/数据集 | 小写 snake_case | `stock_daily` |
| 分区键 | 小写 snake_case | `report_year=2026` |
| 分区值 | 受控值；日期/年份格式固定 | `exchange=SH` |
| Parquet 文件 | `part-{batch_or_run_id}-{sequence}.parquet` | `part-20261218T021500Z_01-000.parquet` |
| Manifest | `{dataset}.{batch_id}.manifest.json` | `stock_daily.20261218T021500Z_01.manifest.json` |
| 质量报告 | `{dataset}.{data_version}.quality.json` | `stock_daily.v1.quality.json` |
| 配置文件 | 数据集或来源名 + 格式 | `tqcenter.yaml` |

禁止在文件名中使用空格、中文、临时描述（如 final/new/latest2）或不稳定的本地绝对路径。版本和批次信息通过目录、manifest 和 catalog 管理。

## 5. Manifest 与版本目录

每个采集批次/标准化批次至少有一份 JSON manifest，保存在：

```text
metadata/manifests/{dataset}/{data_version}/{batch_id}.manifest.json
```

至少包含：

- dataset_name、schema_version、data_version、layer；
- source、source_endpoint、source_batch_id；
- batch_id、run_id、collected_at、ingested_at、generated_at；
- input_files（路径、SHA-256、字节数）；
- output_files（相对路径、SHA-256、字节数、row_count）；
- coverage_start、coverage_end、markets、partition_values；
- transform_version / Git commit、parameters；
- quality_report、status。

Manifest 中的文件路径一律使用相对于仓库/数据根目录的 POSIX 风格路径（`/`），不得写入机器相关的绝对路径。文件写入完成后计算 SHA-256；manifest 不可在文件内容改变后保持旧 checksum。

`data_version` 表示可复现的数据快照版本；`batch_id` 表示一次采集/处理批次。增量批次可归属于同一个逻辑数据版本，但每个批次都必须可独立追踪。数据发布/切换由 catalog 记录，不依赖名为 latest 的可变目录。

## 6. DuckDB Catalog 和质量报告

- Catalog 固定位置：`metadata/catalog.duckdb`。
- Catalog 记录 dataset、schema_version、data_version、分区/文件位置、行数、覆盖范围、来源、批次、质量状态和输入输出血缘。
- DuckDB 直接查询 Parquet；Catalog 只存元数据和索引信息，不复制完整行情事实。
- 质量报告路径：`metadata/quality_reports/{dataset}/{data_version}/{batch_id}.quality.json`。
- 不同数据集严禁共用一个质量报告文件名；报告必须包含 dataset_name、schema_version、data_version、batch_id。
- 旧 `data/st/quality_report.json` 保留为历史档案，不再作为新框架默认报告输出位置。

## 7. 增量写入、合并与回滚

1. 每次采集先写 RAW 新批次，不覆盖旧批次。
2. 标准化任务从明确的 RAW batch 输入生成独立 NORMALIZED part 文件。
3. 通过业务主键检查重复和冲突；冲突未解决时该批次不得发布为有效版本。
4. 只有校验成功后才登记 catalog 的可用版本/分区。
5. Compact 读取同一目标分区的有效文件，去重并校验后写入新文件；校验通过后再更新 catalog 引用。不得先删除旧文件。
6. 回滚通过 catalog 将有效版本指回先前已验收版本；物理文件在保留策略允许范围内不立即删除。
7. 任何重建都必须能从 manifest 指定的 RAW 输入和 transform_version 复现。

## 8. 旧数据兼容

- 现有 `data/st/` 中的 CSV、CSV.GZ、manifest 和 quality report 均作为历史资产保留。
- A1.3 不移动、不重命名、不覆盖这些文件。
- 后续迁移时先建立旧路径到新数据集的映射，再以新批次写入 NORMALIZED；迁移结果单独生成质量报告。
- 旧 manifest 与新通用 manifest 格式不同，不能直接假设兼容。

## 9. 机器可读目录契约与程序接口\n\n目录清单的唯一机器可读来源为 `configs/storage-layout.yaml`。程序通过 `load_layout_config()` 读取；`initialize_layout(root, dry_run=True)` 仅报告将创建的目录，不写入磁盘；默认执行创建时保持幂等。\n\n`validate_layout(root)` 检查必需目录是否缺失，并识别路径组件为普通文件或符号链接的冲突。为保护旧数据，不把不在标准清单中的目录判定为错误；特别是 `data/st/` 继续作为历史资产保留。该模块不验证 Parquet 分区内容或 manifest/catalog 一致性，这些属于 A1.6/A1.8。\n\n## 10. A1.3 验收清单

- [x] 定义 RAW/NORMALIZED/DERIVED 目标目录。
- [x] 定义 RAW 批次路径与不可覆盖规则。
- [x] 定义各核心数据集分区建议。
- [x] 定义 Parquet 文件、manifest、质量报告命名。
- [x] 定义增量写入、compact、版本发布和回滚原则。
- [x] 明确旧 data/st 资产不迁移、不覆盖。
- [x] 标准目录结构初始化和必需目录缺失检查由 `ashare_data.storage.layout` 实现并通过专项测试。
- [x] 目录清单以 `configs/storage-layout.yaml` 作为唯一机器可读来源。\n- [x] dry-run、路径安全、文件冲突和符号链接检查由专项测试覆盖。\n- [ ] A1.6/A1.8 验证 manifest/catalog/quality report 契约。

本任务提供 `initialize_layout(root)` 创建标准目录，以及 `validate_layout(root)` 检查必需目录。初始化是幂等的，不删除未知目录、不移动或覆盖旧 `data/st/` 资产。该函数只负责目录骨架，不写入 Parquet 或创建 manifest/catalog 记录。


## 概念板块数据目录

- `data/raw/akshare` / `data/raw/tqcenter` 保存概念列表与成员原始响应。
- `data/normalized/concept_master` 保存概念主数据快照。
- `data/normalized/concept_member_snapshots` 保存选定概念的成分快照。
- 概念历史有效区间和 snapshot-only 观测区间按 Schema Registry 分别管理；不得把快照观测区间放入业务有效区间数据集。


- `data/normalized/events/security_event_announcements`：CNINFO 公告元数据候选；与 `security_events` 业务事件事实分开存储。


### CNINFO 公告 PDF 证据目录

- RAW PDF：`data/raw/cninfo/announcement_documents/{announcement_id}/raw/announcement.pdf`
- DERIVED 文本：`data/derived/events/announcement_text/{announcement_id}/announcement.txt`
- 提取报告：`metadata/document_extraction_reports/{announcement_id}/extraction-report.json`

PDF 是原始来源证据；文本是可复现的派生内容；报告记录来源 URL、PDF SHA-256/大小、页数、文本 SHA-256 和 OCR-required 状态。提取结果不自动构成业务事件。
