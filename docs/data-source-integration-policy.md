# 数据源接入与 GitHub 测试边界

## 统一原则

所有数据源、所有数据域遵循同一边界：GitHub 仓库用于实现适配器、标准化、质量规则、存储发布逻辑和自动化测试；GitHub Actions 只允许受限的接口接入验证，不承担全市场或全历史数据采集。完整数据下载由用户在本地环境执行。

## GitHub Actions 允许范围

- 单只证券，或明确限定的小样本实体集合。
- 有日期范围的历史行情/事件 live smoke 必须显式传入开始、结束日期，最多 10 个自然日；不带日期范围、按单证券返回历史的接口（如 CNINFO 历史分红）仍须限制为少量证券。
- 每次请求必须验证返回证券代码与请求一致，校验日期边界、重复数据、单位和复权方式；如需行数保护，应由 smoke 调用方显式配置，不能将 CI 样本上限写入通用 adapter/collector。
- 输出写入 runner 临时目录；不提交数据、不上传全量数据 artifact。
- 普通单元测试和 schema/quality 测试使用 mock，不访问外部数据源。
- live smoke 仅验证该接口和该样本，不代表数据源完整覆盖或长期可用。

## 本地全量采集

- 本地运行时才允许按用户配置的证券范围和历史区间采集。
- 本地采集应保留 RAW 响应、NORMALIZED Parquet、manifest、质量报告和 DuckDB catalog。
- 全量任务必须有断点续传、限速、重试、失败隔离和覆盖率审计；不得把 GitHub Actions 当作长期采集服务器。

## 数据源特殊约束

- TQCenter 是 Windows 桌面程序：仓库只实现可注入的接口映射层与 mock 测试；GitHub Actions 不启动或连接 TQCenter。
- BaoStock、AKShare 等 Python 库可在 Actions 中运行单标的或明确的小样本 smoke；无日期参数的单证券历史接口也不得扩展为全市场调用。
- 数据源接口、字段单位和复权参数必须显式声明；不允许通过猜测自动推断单位。
- AKShare 与 efinance 可能共享 Eastmoney 上游，不视为独立数据源交叉验证。


## 通用采集器与 smoke 限制的边界

单证券 fetch 函数只表示供应商接口的单次调用粒度，不代表 collector 只能处理单证券。通用 collector 应允许上层传入多个证券并逐证券 fan-out；不得在通用 adapter 中写入“最多 10 天”“最多 N 行”等 CI 约束。GitHub Actions 的样本规模应由 workflow/script/request 参数显式控制。本地任务可按证券池、完整历史日期范围和分段策略执行。


## 多数据源的存储语义：多源证据、单一业务事实

不得按来源建立多份可供下游消费的 NORMALIZED 业务数据集。RAW 可按 source 分区保留每次来源观测；NORMALIZED 必须跨源归并为单一事实集。行情等适合单一权威源的数据域可只配置一个主来源；公司行为等需要交叉确认的数据域则以字段补全、冲突检测和可信度评估为目标。来源数量不能增加业务事件数量。任何冲突必须隔离并可追溯，不能简单 union 后重复写入，也不能把不同来源的同一数值求和。


### Corporate-action publication contract

All entry points, including the legacy single-source API, must route through the same reconciled publisher. Each provider batch is written to RAW under its source identity. A single canonical reconciliation then merges complementary values, quarantines conflicting/ambiguous events, and publishes at most one NORMALIZED snapshot with all source RAW manifests (and the previous snapshot) as lineage parents. The latest manifest is the current logical dataset; older manifests are immutable history. A source-specific call is a one-source reconciliation run, not permission to create a parallel source-specific NORMALIZED dataset.

## Local production entry point

Run `python scripts/collect_corporate_actions.py` with an explicit security list and date window. By default it collects AKShare and BaoStock observations together before reconciliation. On Windows, TQCenter can be added by supplying an injected callable with `--tqcenter-callable module.path:attribute`; the script never starts the desktop client itself. The command writes RAW Parquet, the current canonical NORMALIZED snapshot, conflict quarantine Parquet, manifests, quality reports and the DuckDB catalog beneath the selected local paths. It does not impose a CI-sized security or row cap; callers should batch large universes deliberately.
- 复权因子发布只能从当前 canonical corporate_actions 快照读取事件；前收盘价必须来自除权日前最近交易日的 stock_daily 数据，不能使用自然日前一日或猜测值。若本地行情 Parquet 缺失对应前收，因子发布失败并报告缺失证券/日期。

## Manual live integration validation

The Manual multi-source corporate-action E2E smoke workflow is manually dispatched with one security and a single calendar-year date window. It invokes AKShare and BaoStock together through the production local CLI and writes only to the ephemeral runner directory. It is an interface/reconciliation smoke, not a historical completeness run. TQCenter is excluded from Linux CI and must be verified through the injected Windows client wrapper.

### 本地执行示例

在仓库根目录、已安装 requirements 且设置 PYTHONPATH=src 后执行：

```bash
python scripts/collect_corporate_actions.py \
  --security-codes 600000.SH,000001.SZ \
  --start-date 2025-01-01 \
  --end-date 2025-12-31 \
  --sources akshare,baostock
```

若本地已有对应 stock_daily Parquet，并希望同步生成复权因子，追加 `--publish-adjustment-factors`。Windows TQCenter 需额外传入 `--sources akshare,baostock,tqcenter --tqcenter-callable your_module:your_wrapper`。


## TQCenter CI and acceptance policy (2026-12-18)

TQCenter is validated as a data-flow adapter in this repository; Windows desktop execution is not a development or CI prerequisite.

- Use injected deterministic mock/fixture callables to exercise provider-shaped rows. Do not launch, install, or connect to the Windows desktop application in GitHub Actions.
- The required test path is adapter/collector -> source-scoped RAW -> canonical multi-source reconciliation -> quarantine for conflicts or unsupported types -> one source-neutral NORMALIZED Parquet snapshot -> manifests, DuckDB catalog and complete source lineage.
- Test supported Type=1 normalization and unsupported Type preservation in RAW, plus date validation, ratio/unit mapping, duplicate handling, conflict isolation and idempotent re-runs.
- A native Windows smoke may be added later when convenient, but it is optional and must not block development, CI, or acceptance.
- The TQCenter callable injection remains a production integration seam; the mock fixture proves the application data path, not the availability of a particular installed desktop client.
