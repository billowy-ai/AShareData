# AShareData 整体数据建设计划

> 目标：建设面向 A 股量化研究的本地、可追溯、可复现数据资产，为 AShare 的 NautilusTrader 日频回测、Qlib 因子研究和模拟交易提供统一数据服务。
>
> 本文是目标规划，不代表相关模块已经实现或数据已经验收。开发分支：`future`；稳定分支：`main`。

## 1. 总体原则

1. 原始数据、标准化数据、派生数据分层管理。
2. 标准化数据以 Parquet + ZSTD 为权威文件格式；DuckDB 负责查询和元数据管理；Polars + PyArrow 负责批量处理。
3. 当前不引入 ClickHouse。保留后续基准测试入口，只有核心任务有显著收益时再考虑增加。
4. TQCenter 为主要行情来源，AKShare 为可配置补充来源；巨潮资讯和交易所公告用于事件证据和核验。**不使用 Tushare**。
5. 所有来源记录来源标识、采集时间、原始记录或文件引用、数据版本。
6. 历史数据必须保留有效时间和可用时间；财务数据、事件数据支持 PIT 查询，避免未来函数。
7. 先小样本验证，再有界采集，最后全量采集；不得仅凭接口成功或简单 passed 标记宣称全市场完整。
8. AShare 通过稳定的 Python 数据接口消费数据，不直接依赖 AShareData 的内部目录结构。

## 2. 数据范围与优先级

| 编号 | 数据域 | 主要内容 | 优先级 |
|---|---|---|---|
| D01 | 证券主数据与生命周期 | 证券代码、名称、市场、类型、上市、退市、名称变更 | P0 |
| D02 | 交易日历与交易状态 | 沪深北交易日、停牌、复牌、临时停牌 | P0 |
| D03 | 历史行情 | 股票日线、指数日线、行业/板块日线、成交量额 | P0 |
| D04 | 公司行为 | 现金分红、送股、转增、配股、拆并股及复权因子 | P0 |
| D05 | ST 与风险事件 | ST、*ST、撤销、类型变化、退市风险、退市事件 | P1 |
| D06 | 财务数据 | 三大报表、财务指标、业绩预告/快报、更正记录 | P1 |
| D07 | 指数与行业板块 | 指数主表、行业分类、行业指数、历史成分 | P1 |
| D08 | 股东与资金行为 | 增减持计划/执行、股东人数、前十大股东、质押、解禁、大宗交易 | P2 |
| D09 | 衍生研究数据 | 复权行情、Alpha158/191、财务/股东/行业/风险因子、Qlib 数据 | P2 |

### D01 证券主数据与生命周期

建议数据集：`security_master`、`security_lifecycle`、`security_name_history`。

关键字段包括证券代码（保留交易所后缀）、名称、交易所、证券类型、上市日期、最后交易日、终止上市日、摘牌日、退市原因、来源和采集时间。最后交易日、终止上市日、摘牌日不可混用；退市原因无可靠来源时留空。覆盖沪深北，明确排除或单独标识指数等非股票标的。

### D02 交易日历与交易状态

建议数据集：`trade_calendar`、`trading_status_events`。记录市场交易日历、全天停牌、复牌、日内临时停牌及规则变更。不能仅凭某日没有行情记录就推断停牌。

### D03 历史行情

建议数据集：`stock_daily`、`index_daily`、`sector_daily`。基础行情采用未复权 OHLCV、成交额及可获得的换手率等字段。统一价格精度、数量和金额单位，特别校验通达信返回金额单位与引擎单位之间的转换。涨跌停价格应结合当时有效证券类别、ST 状态和交易规则计算或校验。

### D04 公司行为与复权

采集现金分红、送股、转增、配股、拆股/并股等事件。记录公告日、股权登记日、除权除息日、派息日、比例和价格等字段。以未复权行情和公司行为自行计算复权因子，生成前复权、后复权和动态复权派生数据；保留公告修订和计算版本。复权结果不得覆盖原始行情。

### D05 ST 与风险事件

统一事件数据集建议为 `security_events`，字段包括 `event_id`、`security_code`、`event_type`、`event_subtype`、`announcement_date`、`effective_date`、`end_date`、`reason`、`source`、`source_url`、`raw_payload`。

覆盖 ST/*ST 实施、撤销、类型变更、停复牌、退市风险警示及退市相关事件。每日 ST 状态快照不是主要采集目标；已有快照作为历史档案保留。BaoStock 的 isST 只能作为辅助证据，不能区分 ST 与 *ST；公告日不等于生效日。优先验证 TQCenter 历史能力，AKShare 补充，巨潮资讯和交易所公告作为历史事件证据。

### D06 财务数据

建议数据集：`financial_income`、`financial_balance`、`financial_cashflow`、`financial_indicators`、`financial_forecasts`、`financial_revisions`。

必须区分报告期、公告日期、可用日期和修订版本。历史回测只能使用当时已经公开的数据。保存首次披露和更正记录，不以最新报表值回填历史时点。

### D07 指数、行业与板块

建议数据集：`index_master`、`index_daily`、`index_constituents_history`、`industry_master`、`industry_daily`、`industry_members`、`sector_master`、`sector_daily`、`sector_constituents_history`。

明确分类标准和版本（如申万、中信、证监会、通达信）。行业轮动第一阶段可只用行业指数历史行情，不要求先完成历史成分股；后续再补行业/指数历史调入调出记录。当前成分不得冒充历史成分。

### D08 股东与资金行为

分别记录公告、计划、进展和实际执行。建议数据集：`shareholding_announcements`、`shareholding_plans`、`shareholding_events`、`shareholder_snapshots`、`share_pledges`、`share_unlocks`、`block_trades`。

计划数量不能当作实际成交；被动持股比例变化不能直接认定为主动买卖。优先验证 TQCenter F10 和 AKShare 的结构化接口，巨潮资讯/交易所公告用于补漏和证据核验。公告 PDF 按需保存，不批量下载所有公告。

### D09 衍生研究数据

从上游标准化数据派生复权行情、Alpha158/191、财务因子、股东行为因子、行业轮动因子、风险因子和 Qlib CSV/BIN。每个派生数据集记录输入数据版本、代码版本、参数、生成时间和质量结果，确保可重建。

## 3. 数据源策略

| 数据域 | 优先来源 | 补充/核验 |
|---|---|---|
| 证券基础、生命周期 | TQCenter | AKShare、BaoStock；交易所核验 |
| 交易日历、行情 | TQCenter | AKShare；交易所核验 |
| 公司行为 | TQCenter / AKShare（按字段实测） | 巨潮资讯、交易所公告 |
| ST、停复牌和风险事件 | TQCenter（历史能力待验证） | AKShare、巨潮资讯、交易所公告 |
| 财务数据 | AKShare / TQCenter（逐字段验证） | 巨潮资讯、交易所公告 |
| 指数与行业行情 | TQCenter | AKShare、指数编制机构 |
| 历史指数/行业成分 | TQCenter（待验证） | AKShare、编制机构 |
| 股东增减持、质押、解禁 | TQCenter F10（待验证） | AKShare、巨潮资讯、交易所公告 |

接口能力、历史覆盖和字段语义必须实测后登记，不能根据接口名称推断能力。建立 `data_source_registry`，记录来源、数据域、接口名、主备属性、覆盖区间、最后验证时间、可靠性和状态。来源冲突要审计，不得静默覆盖。

## 4. 存储与目录规范

目标目录结构：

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

RAW 保存来源原貌（CSV、JSON/JSONL、必要的公告 PDF 等）；NORMALIZED 以 Parquet + ZSTD 为权威标准化数据；DERIVED 保存可重建派生数据。CSV 仅作原始采集、交换和人工查看格式，不长期维护 CSV 与 Parquet 两套标准化副本。

DuckDB 直接查询 Parquet，并管理数据目录、采集状态、版本和质量统计，不复制整套行情。Polars + PyArrow 用于批量转换和计算。Qlib BIN 是专用派生格式。文件分区按年份、市场或数据域设计，避免每只股票/每日一个小文件；128–512MB 可作为大数据文件的目标范围，不对小数据集强制凑大。分区和排序策略由基准测试决定。

## 5. 开发阶段与依赖

### A. 数据基础设施
- 目录、Schema、数据字典和主键规范。
- Parquet/ZSTD、DuckDB、Polars、PyArrow。
- 数据源注册、manifest、版本和血缘。
- 统一采集、标准化、校验框架。
- 小样本与有界采集机制。

### B. 基础证券与行情
- 证券主数据、上市退市和名称历史。
- 交易日历、停复牌基础数据。
- 未复权股票日线、重要指数日线。
- 单位、精度、代码和日期规范。

### C. 公司行为与风险事件
- 分红送转配股。
- 自行计算复权因子。
- ST/*ST、撤销、停复牌和退市事件。
- 关键事件原始证据和交叉核验。

### D. 财务与市场结构
- 三大报表、财务指标、PIT 和修订。
- 重要指数、行业分类和行业指数。
- 历史指数/行业成分及生效时间。

### E. 股东与资金行为
- 增减持计划、进展和实际执行。
- 股东人数、前十大股东、质押、解禁、大宗交易。

### F. 量化衍生与性能
- 前/后/动态复权。
- Alpha158/191 和特色因子。
- Qlib CSV/BIN。
- 行业轮动数据集。
- DuckDB、Polars、ClickHouse 基准测试。

依赖关系：A → 证券主数据/交易日历 → 未复权行情；行情与公司行为汇合生成复权；财务、事件、行业、股东数据再进入 PIT 因子和 Qlib/回测。D、E 的部分采集可并行，但必须先统一 Schema 和质量标准。

## 6. 质量验收标准

每个数据域都要有覆盖率、完整性、唯一性、正确性、连续性、时间正确性、来源追溯和可重建性报告。验收不能只看脚本退出码或简单的 `passed: true`。

- 行情：统计证券数、日期范围、缺失和重复；与交易日历比对；抽样跨源核价、核量、核金额；检查上市首日、停牌、除权和退市区间。
- 公司行为：抽样核公告日、登记日、除权日，独立重算复权因子。
- ST/退市：抽样 ST、*ST、撤销和退市事件，核对公告日与生效日，验证历史状态重建。
- 财务：核对报告期、公告时间、更正版本，执行历史时点查询以检查未来数据泄漏。
- 指数/行业成分：抽样调入调出和生效日，验证历史成分而非仅当前成分。
- 股东行为：计划、进展、完成、取消分开统计，实际数量与公告核对。

## 7. 与 AShare 的衔接

AShareData 是数据资产和生产层；AShare 通过稳定的 Python API 消费，不直接耦合目录布局。继续沿用 AShare 已确定的未复权基础行情、公司行为自行复权、TQCenter 主源与 AKShare 可配置补充源、Qlib 数据导出方向。不要为数据仓库建设重写 NautilusTrader 引擎。D3 等既有数据链路需以真实输入包和端到端结果重新验收，不能把代码框架存在等同于真实数据闭环完成。

## 8. ClickHouse 决策

当前不把 ClickHouse 作为必需依赖。用同一份真实 Parquet 数据和同一台机器比较 DuckDB 直读 Parquet、Polars LazyFrame、ClickHouse 导入后查询。测试全市场多年扫描、股票子集查询、横截面排名、20 因子批量计算、多年聚合、增量导入、并发查询、冷/热缓存、峰值内存和磁盘占用。只有核心工作负载持续获得明显收益且值得承担运维成本时才引入；Parquet 仍是权威数据层。

## 9. 执行纪律与当前起点

1. 开发在 `future` 分支进行，`main` 保持稳定；不要随意创建 batch/临时分支。
2. GitHub Actions 优先手动或按明确范围触发，避免 PR 与 push 重复运行；未经确认不触发耗时全量采集。
3. 每个数据域按“接口盘点 → 小样本验证 → Schema 定稿 → 有界采集 → 质量验收 → 全量采集”推进。
4. 先核验仓库当前文件、已有数据和脚本，避免覆盖历史档案。
5. 现有证券生命周期采集实现仍需核验 BaoStock status 字段映射、证券类型过滤、北交所覆盖、AKShare 接口可用性和跨源冲突；当前 validator 不能证明全市场覆盖。现有 workflow 手动触发，但 checkout 目标需改为受控分支策略后才适合在 future 开发验证。
6. 首轮开发从 A 阶段基建和现有 D01 生命周期脚本审计开始；完成后再推进 D02/D03，不先启动全量采集。

## 10. 交付物

- 数据架构、数据字典、数据源目录、采集计划和质量标准文档。
- 各数据域 Schema、采集器、标准化器、校验器和测试。
- 原始数据、标准化 Parquet、manifest、质量报告。
- 复权、因子、Qlib 数据及其版本元数据。
- 数据覆盖与性能基准报告。
- AShare Python 数据接口契约及端到端验证报告。
