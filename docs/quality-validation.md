# A1.8 数据质量规则与验收报告

## 目标

A1.8 提供可复用的数据质量校验器。Schema Registry 是字段/类型/主键/枚举契约的唯一来源；quality rules 只声明 Schema 无法表达的业务规则，例如数值范围、日期请求范围和 OHLC 关系，不重复维护字段定义。

## 当前规则

机器可读规则：`configs/quality/rules.yaml`

- `stock_daily`：非空、trade_date 请求区间、OHLCV/成交额非负、OHLC 高低价及开收盘价关系。
- `index_daily`：非空、trade_date 请求区间、行情数值非负。
- `trade_calendar`：非空、trade_date 请求区间。
- `security_master`：非空。
- 所有已登记 Schema 数据集默认检查字段/Arrow 类型/非空约束/枚举，以及主键唯一性。

## 校验项

| 检查 | 规则来源 | 说明 |
|---|---|---|
| Schema contract | Schema Registry | 字段、顺序、Arrow 物理类型、非空值和枚举 |
| non_empty | quality rules | 是否允许空数据集 |
| primary_key_unique | Schema Registry | 主键组合唯一 |
| range:<field> | quality rules | 数值最小值/最大值 |
| date_range | quality rules + 调用参数 | 日期字段在指定请求区间内 |
| ohlc_consistency | quality rules | high/low 与 open/close 的逻辑关系 |

校验报告同时记录每项通过状态、违规数量、说明和最多五条样本。违规样本只用于诊断，违规计数统计完整数据集。

## API

```python
from datetime import date
from ashare_data.quality import QualityValidator, write_quality_report

validator = QualityValidator(
    "configs/schemas/registry.yaml",
    "configs/quality/rules.yaml",
)
report = validator.validate_parquet(
    "stock_daily",
    "data/normalized/market/stock_daily/year=2026/part-000.parquet",
    run_id="stock-daily-2026-12-18",
    expected_start_date=date(2026, 12, 1),
    expected_end_date=date(2026, 12, 18),
)
path = write_quality_report(report, "metadata/quality_reports")
if not report.passed:
    raise RuntimeError(f"Data quality failed; see {path}")
```

## 报告存储

```text
metadata/quality_reports/
  stock_daily/
    <run_id>.json
```

报告按 dataset + run_id 保存；同一运行报告不允许被不同内容覆盖。报告记录 checked_at、row_count、总通过状态和逐项检查结果。

## 测试

```bash
PYTHONPATH=src python -m pytest tests/unit/test_quality_validator.py -q
```

测试覆盖有效数据、Schema 违约、主键重复、数值范围、OHLC 逻辑、请求日期范围、空数据集、Parquet 读取、报告不可覆盖和错误物理类型防御。

## 当前边界

- 本阶段实现 Arrow Table / Parquet 数据集质量校验；尚未执行全市场数据质量验收。
- 当前未实现跨交易日历缺失检测、跨源价格偏差、历史覆盖率基线、公司行为复权一致性、PIT 泄漏和事件证据完整性；这些需结合真实数据域分别增加规则。
- quality rules 目前只对 stock_daily、index_daily、trade_calendar、security_master 配置了额外业务规则；其他 Schema 数据集仍执行通用 Schema 和主键检查。
- A1.7 采集器目前生成 RAW JSONL；本校验器主要面向标准化 Arrow/Parquet 数据，RAW 质量规则另行扩展。
