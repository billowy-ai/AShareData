# AShareData 整体数据建设规划

> 状态：规划基线（不是完成状态报告）
>
> 适用仓库：`billowy-ai/AShareData`
>
> 关联项目：`billowy-ai/AShare`
>
> 技术基线：Parquet + ZSTD、DuckDB、Polars、PyArrow；Qlib BIN 作为专用派生格式。

## 1. 建设目标与边界

建设面向 A 股量化研究的本地数据资产体系，支持：

- NautilusTrader 日频回测与模拟交易。
- Qlib、Alpha158 / Alpha191 因子研究。
- 财务质量、股东行为、ST 风险、行业轮动等策略研究。
- 历史时点（Point-in-Time，PIT）查询，避免未来函数和幸存者偏差。
- 数据版本追溯、质量审计和派生数据重建。

职责边界：

- **AShareData**：数据采集、原始留存、标准化、存储、质量校验、版本管理和派生数据导出。
- **AShare**：通过统一 Python 数据接口消费数据；不直接依赖 AShareData 的物理目录结构，不重复建设采集器。
- **数据权威层**：标准化 Parquet 是长期标准化数据的权威存储。DuckDB 管理元数据并查询 Parquet，不再复制一份完整行情库。
- **计算层**：Polars / PyArrow 负责批处理和列式数据转换；DuckDB 负责 SQL 分析查询。
- **ClickHouse**：当前不是必需依赖。保留基准测试入口，只有真实工作负载证明有明显收益后再考虑引入。

## 2. 数据范围与优先级

优先级定义：

- **P0**：基础回测和数据链路必需。
- **P1**：核心策略研究需要，基础数据稳定后尽快建设。
- **P2**：增强研究能力，按实际策略需求推进。

| 编号 | 数据域 | 主要内容 | 优先级 |
|---|---|---|---|
| D01 | 证券基础与生命周期 | 证券主数据、市场、证券类型、上市和退市生命周期、更名及代码变更 | P0 |
| D02 | 交易日历与交易状态 | 沪深北交易日历、节假日、停牌、复牌、临时停牌 | P0 |
| D03 | 历史行情 | 股票日线、指数日线、行业/板块日线、成交量额、涨跌停信息 | P0 |
| D04 | 公司行为 | 现金分红、送股、转增、配股、拆股、并股及复权因子计算 | P0 |
| D05 | ST 与风险事件 | ST、*ST、实施、撤销、类型变化、退市风险等历史事件 | P1 |
| D06 | 财务数据 | 三大报表、财务指标、业绩预告、业绩快报、修订记录及 PIT | P1 |
| D07 | 指数、行业与板块 | 指数主数据、行业分类、指数/行业行情、历史成分变化 | P1 |
| D08 | 股东与资金行为 | 增减持计划和实际执行、股东人数、前十大股东、质押、解禁、大宗交易 | P2 |
| D09 | 衍生研究数据 | 复权行情、因子、Qlib 数据、行业轮动及风险指标 | P2 |

### D01：证券基础信息与生命周期（P0）

数据内容：

- 沪市、深市、北交所证券基础信息。
- 证券代码、名称、交易所、证券类型、上市状态。
- IPO 日期、上市日期。
- 最后交易日、终止上市日、摘牌日。
- 更名、代码变更、证券类型变化及其历史有效期。
- 退市原因及证据来源（来源未明确时留空，不推断）。

建议数据集：

- `security_master`
- `security_lifecycle`
- `security_name_history`

关键约束：

- 不把最后交易日、终止上市日和摘牌日合并成一个含义不清的 `delist_date`。
- 历史名称和证券状态不能被当前值覆盖。
- 证券主数据应覆盖已退市证券，避免幸存者偏差。

### D02：交易日历与交易状态（P0）

数据内容：

- 沪深北交易日历和节假日。
- 全天停牌、复牌及停牌区间。
- 日内临时停牌（在来源确实提供时采集）。
- 特殊交易安排及交易规则变化。

建议数据集：

- `trade_calendar`
- `trading_status_events`

关键约束：

- 交易日历是独立基础数据。
- 停复牌优先用事件和有效区间表达。
- 不能仅凭某只股票某天没有行情记录，就断定其停牌。

### D03：历史行情（P0）

数据内容：

- 全市场股票未复权日线 OHLCV。
- 成交额、换手率等来源可验证的辅助字段。
- 重要指数历史日线。
- 行业指数、板块指数历史日线。
- 涨跌停价格和状态（需结合历史证券类别、ST 状态及当时交易规则）。

建议数据集：

- `stock_daily`
- `index_daily`
- `sector_daily`

关键约束：

- 未复权行情是基础行情事实。
- 价格精度、成交量和成交额单位必须显式定义。
- 统一内部单位；若数据源以万元返回，按字段 Schema 转换为引擎约定单位，保留原始值和原始单位以便审计。
- 不将数据源前复权/后复权结果作为原始行情。
- 对上市首日、停牌、退市前、涨跌停等边界样本专项校验。

### D04：公司行为与复权（P0）

数据内容：

- 现金分红。
- 送股、转增股本。
- 配股。
- 拆股、并股及其他影响股本或价格的公司行为。

建议数据集：

- `corporate_actions`
- `adjustment_factors`（派生数据）

关键字段包括证券代码、行为类型、公告日期、股权登记日、除权除息日、派息日、送转比例、现金分红、配股比例、配股价格、来源和原始记录标识。

建设流程：

1. 采集并保留公司行为原始记录。
2. 标准化事件类型、比例、金额和日期。
3. 处理公告修订、重复记录和多来源冲突。
4. 基于公司行为自行计算复权因子。
5. 生成前复权、后复权和动态复权派生数据。
6. 使用独立样本与来源行情交叉核验。
7. 将复权结果与回测、Qlib 导出对齐。

公告日期与除权除息日期必须分别保存，不能在公告发布前向策略暴露尚未知晓的公司行为。

### D05：ST、*ST 与风险事件（P1）

核心方向：以历史事件记录为主，不再把每日 ST 状态快照作为主要采集目标。

事件类型至少包括：

- ST 实施、*ST 实施。
- 撤销 ST、撤销 *ST。
- ST 与 *ST 类型变化。
- 其他风险警示及撤销。
- 退市风险相关事件。
- 与风险状态相关的暂停、恢复交易事件（按实际事件口径拆分）。

建议统一数据集：`security_events`。

建议字段：

```text
event_id
security_code
event_type
event_subtype
announcement_date
effective_date
end_date
reason
source
source_url
raw_payload
collected_at
```

关键约束：

- 公告日期不等于生效日期。
- 当前 ST 名单不能代表历史 ST 名单。
- BaoStock 的 `isST` 仅可作为辅助证据，不能区分 ST 与 *ST，也不能视为完整事件库。
- 已有每日状态快照可保留为历史档案，不继续重复建设为主数据集。

### D06：财务数据（P1）

数据内容：

- 利润表、资产负债表、现金流量表。
- 财务指标，如 ROE、ROA、毛利率、资产负债率、EPS 等。
- 业绩预告、业绩快报。
- 财报更正、修订和版本历史。

建议数据集：

- `financial_income`
- `financial_balance`
- `financial_cashflow`
- `financial_indicators`
- `financial_forecasts`
- `financial_revisions`

PIT 关键字段：

```text
security_code
report_period
announcement_date
effective_available_date
revision_number
source
source_record_id
```

关键约束：

- 报告期不等于可用日期。
- 保留首次披露及后续更正，不覆盖历史版本。
- 历史回测必须按当时已公告且可用的数据查询。
- 明确币种、金额单位、每股单位、合并口径和报表口径。

### D07：指数、行业与板块（P1）

数据内容：

- 重要市场指数及历史日线。
- 指数历史成分股和调入调出记录。
- 行业分类：申万、中信、证监会、通达信等。
- 行业指数及历史日线。
- 行业历史成分。
- 概念板块、风格板块及历史成分（按数据源能力和策略需求逐步扩展）。

建议数据集：

- `index_master`
- `index_daily`
- `index_constituents_history`
- `industry_master`
- `industry_daily`
- `industry_members`
- `sector_master`
- `sector_daily`
- `sector_constituents_history`

关键约束：

- 第一阶段可先使用行业指数开展行业轮动，不要求历史成分股先全部齐备。
- 必须记录分类标准及其版本。
- 成分变化需要生效日期和可追溯来源。
- 当前成分不能回填成历史成分。

### D08：股东与资金行为（P2）

数据内容：

- 股东、董监高增持和减持。
- 增减持计划、进展、完成、取消和未实施。
- 股东人数、前十大股东及持股变化。
- 股权质押和解除质押。
- 限售解禁。
- 大宗交易。

建议数据集：

- `shareholding_announcements`
- `shareholding_plans`
- `shareholding_events`
- `shareholder_snapshots`
- `share_pledges`
- `share_unlocks`
- `block_trades`

关键约束：

- 公告、计划、进展和实际交易分层存储。
- 不将计划数量当作实际成交数量。
- 区分主动交易和被动持股比例变化。
- 保存公告日期、计划期间、实际发生日期、股东身份和来源证据。

### D09：衍生研究数据（P2）

由标准化数据计算生成，不作为原始采集事实：

- 前复权、后复权、动态复权行情。
- Alpha158、Alpha191。
- 财务因子、股东行为因子、行业轮动因子、风险因子。
- Qlib CSV / BIN 数据集。
- 行业轮动和研究用派生指标。

每份派生数据必须记录输入数据版本、计算代码版本、参数、生成时间和质量检查结果，确保可以重建。

## 3. 数据源策略

不为所有数据强行指定一个万能来源。按数据类别建立主来源、补充来源和官方核验来源，并通过小样本实测确认接口覆盖。

| 数据类别 | 优先验证来源 | 补充来源 | 核验来源 |
|---|---|---|---|
| 证券基础与生命周期 | TQCenter | AKShare、BaoStock | 沪深北交易所 |
| 交易日历 | TQCenter | AKShare | 交易所 |
| 股票日线 | TQCenter | AKShare | 交易所或独立行情源 |
| 公司行为 | TQCenter、AKShare | 公告结构化提取 | 巨潮资讯、交易所公告 |
| ST 与风险事件 | TQCenter（能力待验证） | AKShare、BaoStock 辅助字段 | 巨潮资讯、交易所公告 |
| 停复牌 | TQCenter（历史能力待验证） | AKShare | 交易所公告 |
| 财务数据 | AKShare / TQCenter（按字段实测） | 公告结构化提取 | 巨潮资讯、交易所公告 |
| 指数与行业行情 | TQCenter | AKShare | 指数编制机构 |
| 历史指数/行业成分 | TQCenter（能力待验证） | AKShare（按接口实测） | 指数编制机构 |
| 股东增减持 | TQCenter F10（接口待验证） | AKShare | 巨潮资讯、交易所公告 |
| 质押、解禁、大宗交易 | TQCenter / AKShare（按字段实测） | 公告结构化提取 | 巨潮资讯、交易所公告 |

数据源原则：

1. TQCenter 是主要行情数据源，但不能未经验证就认定其具备所有历史事件接口。
2. AKShare 作为可配置的第二数据源和补充来源。
3. BaoStock 仅用于适合的基础信息或辅助核验，不将其有限字段扩大解释为完整事件数据。
4. 巨潮资讯和交易所公告作为事件证据与补漏渠道。优先获取公告列表和结构化字段，仅在必要时下载、解析 PDF。
5. **不使用 Tushare，不将其纳入备选方案。**
6. 接口名、参数、历史覆盖范围、限流和稳定性必须以当前文档及真实小样本测试为准。

建议建立 `data_source_registry`，记录：

```text
source_id
source_name
data_category
interface_name
is_primary
coverage_start
coverage_end
last_verified_at
reliability
status
notes
```

标准化记录还应保留 `source`、`source_record_id`、`collected_at`、`raw_file` 和 `data_version`。多来源冲突需要审计，不得简单以最后采集值静默覆盖。

## 4. 存储和计算架构

### 4.1 分层

1. **RAW**：保留原始接口响应、CSV、JSON / JSONL、必要公告 PDF。
2. **NORMALIZED**：统一 Schema 后的 Parquet + ZSTD，作为标准化数据权威层。
3. **METADATA**：DuckDB 管理数据目录、文件清单、采集状态、版本和质量报告。
4. **DERIVED**：复权行情、因子、Qlib BIN、行业轮动等可重建产物。
5. **COMPUTE**：DuckDB、Polars、PyArrow 提供查询与计算能力。
6. **API**：AShare 通过统一 Python 数据接口消费数据。

### 4.2 推荐目录结构

以下为目标结构，需结合仓库现状逐步迁移，不要求一次性移动所有已有文件：

```text
AShareData/
├── configs/
│   ├── sources/
│   ├── schemas/
│   └── collection/
├── data/
│   ├── raw/
│   │   ├── tqcenter/
│   │   ├── akshare/
│   │   ├── cninfo/
│   │   └── exchange/
│   ├── normalized/
│   │   ├── reference/
│   │   │   ├── security/
│   │   │   └── calendar/
│   │   ├── market/
│   │   │   ├── stock_daily/
│   │   │   ├── index_daily/
│   │   │   └── sector_daily/
│   │   ├── corporate_actions/
│   │   ├── events/
│   │   │   ├── security_events/
│   │   │   └── trading_status/
│   │   ├── financial/
│   │   ├── shareholders/
│   │   └── industry/
│   └── derived/
│       ├── adjusted/
│       ├── factors/
│       ├── qlib/
│       └── research/
├── metadata/
│   ├── catalog.duckdb
│   ├── manifests/
│   └── quality_reports/
├── scripts/
│   ├── collectors/
│   ├── normalizers/
│   ├── validators/
│   └── exporters/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── data_quality/
└── docs/
```

### 4.3 存储规范

- 标准化数据使用 Parquet + ZSTD。
- CSV 仅用于原始采集、交换和人工查看，不长期维护 CSV 与 Parquet 两份标准化副本。
- DuckDB 查询 Parquet 并管理元数据，不复制整套行情。
- Polars 用于批量转换和因子计算，PyArrow 用于 Parquet Schema / IO。
- Qlib BIN 作为 Qlib 专用派生格式。
- 分区应避免产生大量小文件；初始目标文件大小约 128～512MB，按实际数据量调整。
- 不按每只股票、每天拆成独立文件。

建议初始分区：

| 数据 | 初始分区维度 |
|---|---|
| 股票日线 | 年份 / 市场 |
| 指数日线 | 年份 / 指数类别 |
| 行业日线 | 年份 / 分类标准 |
| 财报 | 报告年度 |
| 公司行为 | 生效年份 |
| 证券事件 | 事件年份 |
| 股东变动 | 公告年份 |
| 历史成分 | 生效年份 |

分区和排序方案必须用真实查询基准确定，不将建议分区视为不可调整的硬约束。

## 5. 实施阶段与依赖

### 阶段 A：数据基础设施

- [ ] 盘点现有仓库、数据文件、脚本和工作流。
- [ ] 确定 RAW / NORMALIZED / DERIVED 规范。
- [ ] 建立统一 Schema 和数据字典。
- [ ] 接入 Parquet + ZSTD。
- [ ] 接入 DuckDB 元数据管理和 Parquet 查询。
- [ ] 建立 Polars / PyArrow 数据处理基线。
- [ ] 建立数据源登记、文件 manifest、版本和质量报告。
- [ ] 建立统一采集、标准化、校验和增量更新框架。

### 阶段 B：基础证券与行情数据

- [ ] 证券主数据和历史生命周期。
- [ ] 完整交易日历。
- [ ] 全市场未复权日线。
- [ ] 重要指数历史日线。
- [ ] 历史停复牌事件。
- [ ] 代码、日期、价格精度和金额单位统一。

### 阶段 C：公司行为与风险事件

- [ ] 分红、送股、转增、配股等公司行为。
- [ ] 自行计算复权因子。
- [ ] ST / *ST 历史实施和撤销事件。
- [ ] 风险警示类型变更。
- [ ] 退市和其他风险事件。
- [ ] 关键事件公告日期、生效日期和证据核验。

### 阶段 D：财务与市场结构

- [ ] 三大财务报表。
- [ ] 财务指标及 PIT 查询。
- [ ] 业绩预告、业绩快报和修订记录。
- [ ] 重要指数和历史成分。
- [ ] 行业分类、行业指数历史行情。
- [ ] 行业和板块历史成分。

### 阶段 E：股东与资金行为

- [ ] 股东增持和减持。
- [ ] 增减持计划、进展、完成、取消和未实施状态。
- [ ] 股东人数和前十大股东。
- [ ] 股权质押和解除质押。
- [ ] 限售解禁。
- [ ] 大宗交易。

### 阶段 F：量化衍生数据与性能优化

- [ ] 前复权、后复权、动态复权。
- [ ] Alpha158 / Alpha191。
- [ ] 财务、股东、行业和风险因子。
- [ ] Qlib CSV / BIN。
- [ ] 行业轮动数据集。
- [ ] DuckDB / Polars / ClickHouse 基准测试。
- [ ] 数据版本、可重建性和最终一致性报告。

依赖关系：

```text
数据基础设施
    |
    v
证券主数据 + 交易日历
    |
    v
未复权行情 + 指数行情
    |
    +----> 公司行为 ----> 复权行情
    |
    +----> ST / 停复牌 / 退市事件
    |
    +----> 财务 PIT
    |
    +----> 行业分类与历史成分
    |
    +----> 股东行为
              |
              v
       因子研究 / Qlib / 回测
```

阶段 D、E 的部分采集可并行，但必须先统一 Schema、数据源登记和质量规范。

## 6. 数据质量与验收标准

“接口成功返回”不等于数据建设完成。每个数据集都必须有可重复的验收结果。

通用检查：

- 覆盖率：证券数量、日期范围、市场范围和缺失比例。
- 完整性：必需字段、空值和类型。
- 唯一性：主键重复、重复公告和重复事件。
- 正确性：价格、数量、金额、单位和业务约束。
- 连续性：结合交易日历识别异常缺口。
- 时间正确性：公告日期、生效日期、报告期和可用日期不能混淆。
- 来源追溯：记录来源、采集时间、原始记录或文件。
- 历史有效性：能还原指定历史时点的数据状态。
- 可重建性：派生数据可以由上游版本和代码重新生成。

专项验收：

1. **行情**：随机抽取多市场、多时期、多类型证券，与独立来源核对 OHLCV、成交额、单位和边界日期。
2. **公司行为**：抽取真实分红送转配股样本，核对公告日、登记日、除权日和复权因子。
3. **ST / 退市**：抽取 ST、*ST、撤销、类型变化和退市样本，核对公告日、生效日及历史状态重建。
4. **财务**：验证首次披露、更正公告和 PIT 查询，确保历史回测不读取未来数据。
5. **指数/行业成分**：抽查调入调出和生效时间，验证历史时点成分。
6. **股东行为**：核对计划、进展和实际执行，避免将计划量当作成交量或将被动变化当作主动交易。

每个数据集应输出机器可读质量报告，至少包括数据版本、采集范围、记录数、缺失率、重复数、异常数、来源分布和验收结论。

## 7. ClickHouse 性能评估计划

当前不把 ClickHouse 作为正式依赖。使用同一份真实 Parquet 数据，在相同机器、相同数据范围和等价查询下比较：

1. DuckDB 直接查询 Parquet。
2. Polars LazyFrame 查询 Parquet。
3. ClickHouse 导入 Parquet 后查询。

基准任务：

- T1：全市场多年日线扫描。
- T2：指定约 1000 只股票的历史行情查询。
- T3：全市场单日横截面筛选和排名。
- T4：约 20 个因子的批量计算。
- T5：多年行情聚合统计。
- T6：批量导入和增量更新。
- T7：并发查询、峰值内存和磁盘占用。

记录冷缓存、热缓存、执行时间、CPU、峰值内存、导入时间和磁盘占用。只有在核心工作负载中取得可重复的显著收益，且收益足以抵消运维成本时，才考虑引入 ClickHouse。即使引入，Parquet 仍作为标准化权威数据层。

## 8. 与 AShare 的集成约束

- AShare 通过 Python 数据 API 读取数据，不直接绑定 AShareData 物理目录。
- 统一数据接口应区分 PIT 历史查询和 CURRENT 最新查询。
- 行情以未复权数据为基础，公司行为和复权因子由数据层提供。
- 回测读取必须遵循交易日、停复牌、ST、涨跌停和历史证券生命周期约束。
- Qlib 导出应使用同一份标准化数据及可追溯的数据版本。
- 数据源、Schema 或单位发生变化时，应通过接口契约和集成测试验证下游兼容性，不随意改动 NautilusTrader 引擎。

## 9. 当前仓库基线与注意事项

目前仓库已有证券生命周期采集方向的文档和脚本，但它们不能证明全市场数据已完整或已通过真实数据验收。

已知历史文件/数据包括（数量和内容应在实施前重新盘点）：

- 历史 ST 日状态快照：保留为历史档案，不作为未来主采集目标。
- BaoStock 证券基础资料和退市资料。
- AKShare 交易所退市资料原始文件。
- 生命周期采集脚本和校验脚本。

已知限制：

- BaoStock 的 `isST` 不能区分 ST 与 *ST。
- 退市日期不等于退市原因。
- AKShare 个别接口曾出现连接重置或限流，必须小样本复测。
- TQCenter 对历史 ST、停复牌、F10 股东变动和历史板块成分的接口覆盖尚需实测。
- 巨潮资讯和交易所公告的 PDF 解析成本较高，优先结构化检索和选择性下载。
- 当前数据工作流 `collect-st-data.yml` 使用 `workflow_dispatch`，并显式 checkout `main`、推送到 `main`。在工作流分支策略修正前，不要从 `future` 分支手动触发并期待结果写回 `future`。
- 不要为了文档更新触发数据采集 workflow；数据采集仅在有界测试和明确确认后运行。

## 10. 开发与运行约束

- 先盘点现状，再修改；避免重复造轮子或覆盖已有数据。
- 先小样本验证，再有界采集，最后全量采集。
- 对失败接口记录错误、重试和覆盖情况，不以空结果冒充成功。
- 原始数据优先保留；标准化结果可重新生成；派生数据应可重建。
- 不因普通文档更新触发昂贵的数据采集。
- 避免 PR 和 push 重复触发相同全量 CI；文档变更应尽可能不触发数据任务。
- 新增数据源或字段时同步更新 Schema、数据字典、来源说明和测试。
- 每个阶段结束后形成覆盖报告、质量报告和未完成项，不以脚本存在作为完成依据。

## 11. 推荐执行顺序

1. 盘点 AShareData 当前仓库和数据资产，确认已有成果及风险。
2. 统一存储架构、Schema、元数据和质量框架。
3. 完成证券主数据、交易日历、未复权行情。
4. 完成公司行为和复权因子。
5. 完成 ST、停复牌、上市退市历史事件。
6. 完成财务 PIT、指数和行业数据。
7. 完成股东行为和资金数据。
8. 完成因子、Qlib 和行业轮动派生数据。
9. 执行全链路质量验收和性能基准测试。

本规划是目标和实施基线。每项任务的完成状态必须由仓库代码、真实数据、可重复测试和质量报告共同证明，不应将规划清单直接视为已完成状态。

 
### D01 implementation status (2026-12-18)

- [x] Security master single-symbol adapters: BaoStock live-validated; AKShare and efinance implemented but live-unverified; TQCenter mapping/offline contract only.
- [x] Separate lifecycle fact normalizer for listing, last-trade, delisting, termination and delist dates. No date is inferred from `list_status`.
- [x] Point-in-time security name history with half-open validity intervals.
- [x] Explicit old-code/successor-code history normalization.
- [x] Stable deterministic lifecycle event IDs and source provenance.
- [ ] Source-specific historical name/code-change endpoints and bounded live verification.
- [ ] Full lifecycle sample audit for listed, renamed, suspended, delisted and terminated securities.


### B1.4 / B1.5 implementation status (2026-12-18)

- [x] Trade-calendar normalization contract: explicit SH/SZ/BJ, bounded dates, duplicate rejection and strict open/closed values.
- [x] Trading-status event normalization and point-in-time suspend/resume reconstruction.
- [x] Unadjusted stock daily-bar normalization with explicit volume/turnover units and bounded date scope.
- [x] OHLC relationship checks and rejection of qfq/hfq data from the raw stock_daily layer.
- [ ] Provider-specific live calendar adapters and cross-exchange coverage verification.
- [ ] Provider-specific live daily-bar adapters and independent price/volume/turnover reconciliation.
- [ ] TQCenter Windows integration verification.
- [ ] Publication of calendar and daily-bar datasets through the shared quality/manifest/catalog pipeline.

GitHub Actions remains an integration-test environment only. Full-market and full-history collection is local-only; the legacy bulk-collection workflow has been removed.


## D04 company-action and adjustment-factor foundation (2026-12-18)

Implemented:
- `src/ashare_data/corporate_actions.py` normalizes explicit cash dividend, bonus, transfer and rights-issue facts, preserving announcement/record/ex/pay dates and revision identity.
- Calculates theoretical ex-right price and adjustment factor using the combined-action formula:
  `(previous_close - cash_dividend + rights_ratio * rights_price) / (1 + bonus_ratio + transfer_ratio + rights_ratio)`.
- Supports qfq, hfq and dynamic point-in-time price multipliers anchored to caller-specified dates.
- Added DERIVED `adjustment_factors` schema and tests for cash dividends, combined actions, revision requirements and adjustment anchors.

Not yet complete: source-specific corporate-action adapters, action revision reconciliation, price-sample reconciliation against an independent source, full Parquet/Manifest publication, and formal validation against exchange corporate-action examples. Do not treat the factor module as production-validated until those checks pass.


## D05 / D06 normalization foundations (2026-12-18)

- Added `security_events.py`: risk-warning event normalization with distinct announcement/effective dates, revision IDs, PIT event visibility and ST/*ST state reconstruction. No daily status snapshot is interpreted as a historical event.
- Added `financial.py`: long-form financial facts with report period, announcement date, timezone-aware `available_at`, revision identity and PIT as-of selection. Later restatements do not overwrite earlier versions.
- Added the `financial_facts` schema and focused tests for event transitions, effective-time gating, revisions and PIT queries.

Still open: provider-specific announcement/report adapters, official evidence reconciliation, source-field dictionaries, sample live checks, and Parquet/Manifest/DuckDB publication. No financial or risk-event source is marked validated based on these normalization tests.


## D07 / D08 normalization foundations (2026-12-18)

- Added point-in-time index constituent and industry membership normalizers, half-open validity intervals, overlap detection and as-of membership lookup. Index history is represented separately from current index composition.
- Added shareholder event normalization preserving plan/progress/completed/cancelled stages, direction, planned dates, announcement date, quantities, prices and holding ratios. Plan quantities are never treated as executed trades.
- Added index constituent history schema and extended shareholder event schema for PIT availability/revision metadata.
- Added focused unit tests for membership transitions, overlap rejection, classification versions and shareholder event stages.

Still open: provider adapters, history coverage audits, source evidence, and publication/manifest pipeline integration. A current constituent list or current shareholder snapshot is not historical membership evidence.


## Shared dataset publication pipeline (2026-12-18)

Added `src/ashare_data/dataset_pipeline.py` to remove the security-master-only publication bottleneck. It builds Arrow tables from normalized records using the registered schema, applies the common quality validator, enforces a configurable row cap, publishes immutable Parquet and quality evidence, creates a manifest, and registers it in DuckDB. It never collects data itself. Existing security-master publication remains backward-compatible; new domains should use the generic pipeline.

Added integration tests that publish a small trade-calendar sample into temporary storage and verify the manifest/catalog registration, plus row-cap and report-scope rejection.


## 有界日线接入阶段（2026-12-18）

- 新增 BaoStock 单标的历史日线接口，明确使用日频和不复权参数 adjustflag=3。
- 新增 AKShare 单标的历史日线接口，明确使用 adjust=""，日期范围显式传入。
- 两个适配器都强制单只证券、最多 10 个自然日，统一检查代码、日期、重复记录、OHLC 和行数上限。
- AKShare 成交量按手转换为股；BaoStock 成交量按股处理；成交额单位在适配器中显式声明。
- 增加注入式 TQCenter 日线适配器契约，GitHub Actions 不连接 Windows TQCenter。
- 新增临时目录端到端 smoke 脚本，将标准化日线发布为 Parquet，并注册质量报告、manifest 和 DuckDB catalog。
- 新增手动触发的日线 live smoke workflow，不随普通 push 自动运行。
- 当前代码实现和 mock 单元测试已加入；真实日线接口尚未验证。BaoStock 证券主数据 live 成功不代表其日线接口已验证。全历史采集仍由本地执行。


## 日线接入代码测试结果（2026-12-18）

- 实现提交：`6ff471957531f657eec5624d1d92e3006b72b582`。
- 核心测试工作流：[Run #28](https://github.com/billowy-ai/AShareData/actions/runs/50205008754) 已通过。
- 结果：**51 passed in 1.17s**，其中新增 3 项日线适配器 mock/契约测试。
- 该结果仅代表单元测试和 mock 验证。独立的日线真实接口 workflow 仅手动触发，尚未执行；因此 BaoStock 和 AKShare 日线接口都尚未标记为真实数据验证通过。
- 单位口径：BaoStock 历史日线成交量为股、成交额为元；AKShare 东方财富历史日线成交量为手、成交额为元。该口径不可直接套用到其他 AKShare 实时行情接口。


## 日线数据源调用层测试补强（2026-12-18）

- 日期范围校验现在只接受纯 `date`，拒绝 `datetime`，避免时区和时分秒造成交易日边界歧义。
- 在 collector 边界锁定各数据源单位：BaoStock = 股/元；AKShare 东方财富历史日线 = 手/元，不能被调用方静默覆盖。
- 新增 provider API 调用契约测试：BaoStock 登录、请求参数、登出、证券代码不匹配及异常时登出；AKShare 股票代码、日期、不复权参数及最大返回行数；TQCenter 注入式映射。
- 这些是确定性的 mock API 调用测试，不等同于真实网络接口验证。真实接口仍由单独的手动 smoke workflow 验证。


## 日线适配器与统一发布链路验证（2026-12-18）

- 提交 `2284788b` 增强纯交易日日期校验、锁定 BaoStock/AKShare 的固定单位口径，并增加真实 provider 调用形态的 mock 测试：BaoStock 登录/查询/登出、不复权参数、错误证券拦截；AKShare 单标的日期参数、不复权参数和最大返回行数；TQCenter 注入式接口。
- 核心测试 [#29](https://github.com/billowy-ai/AShareData/actions/runs/50206797063) 首次发现一个测试夹具冲突：通用 `10k_CNY` 换算测试错误使用了 AKShare source，而 AKShare 单位锁定规则正确拒绝该配置。修正后将该测试改用 TQCenter 注入源。
- 修正后的测试 [#30](https://github.com/billowy-ai/AShareData/actions/runs/50206904597) 通过：**57 passed in 1.27s**。
- 提交 `d50dd9c1` 新增 stock_daily 完整发布测试，覆盖标准化 -> Arrow/schema/quality 校验 -> Parquet -> Manifest -> DuckDB Catalog。
- 核心测试 [#31](https://github.com/billowy-ai/AShareData/actions/runs/50207004915) 通过：**58 passed in 1.87s**。
- BaoStock/AKShare 日线真实网络请求仍未执行。证券主数据单标的 live smoke 是另一个接口，不能代表日线验证通过。真实日线验证需单独运行手动触发的 daily-bars workflow。


## BaoStock 交易日历原始适配器（2026-12-18）

- 新增 `src/ashare_data/collection/calendar.py`，使用 BaoStock `query_trade_dates(start_date, end_date)`，只接受显式日期范围且最多 10 个自然日。
- 保留来源原始字段 `calendar_date` / `is_trading_day`，校验响应字段、日期边界、重复日期和 0/1 标志，并保证异常时登出。
- BaoStock 响应不包含 exchange 字段，因此适配器不伪造 SH/SZ/BJ 归属，也不直接写入当前按交易所分区的 `trade_calendar` schema。后续需结合交易所官方日历或明确的市场级 schema 决定标准化映射。
- 新增 mock API 契约测试，覆盖请求参数、来源字段保留、边界异常和登出。
- 当前仅完成适配器与离线 mock 测试；真实日历接口尚未执行。没有进行全历史或全市场采集。

## 三数据源同步接入：交易日历适配（2026-12-18）

本阶段 BaoStock、AKShare、TQCenter 同步提供同一数据域的适配器与契约测试：

- BaoStock：调用有界 `query_trade_dates(start_date, end_date)`，保留公共日历的开市/休市标志；该接口无交易所字段，不推断 SH/SZ/BJ。
- AKShare：不调用无日期参数、一次返回多年数据的 `tool_trade_date_hist_sina`。改用有明确日期范围的 `index_zh_a_hist`，仅将返回的指数交易日标记为已观察到的开市日；未返回日期保持未知，不能反推为休市日。指数代码显式可配置，默认上证综指 `000001`。
- TQCenter：通过注入式 `get_trading_dates` 适配器接入，限定文档当前支持的 SH 市场；CI 不启动 Windows 客户端。
- 三个适配器统一限制最多 10 个自然日，拒绝 datetime、越界、重复日期和错误数据源请求。
- 当前三源均具备适配器代码与 mock 契约测试；真实网络验证仅可能用于 BaoStock/AKShare 的小样本，TQCenter 需 Windows 环境验证。
- 数据语义仍不同：BaoStock 提供开/闭标志，AKShare/TQCenter 仅提供观察到的交易日。未完成统一语义映射前，不将三者强行合并为等价的交易所日历。


## D04 三源公司行为接口适配（2026-12-18）

- 新增 `collection/corporate_actions.py`，BaoStock、AKShare、TQCenter 三个来源同步进入 `corporate_actions_raw` 采集域，先保留源字段，不在采集层猜测单位或事件语义。
- BaoStock 使用单证券 `query_dividend_data(code, year, yearType)`。接口只能按年度查询，故明确为本地年度采集，不纳入 GitHub Actions 窄范围 live smoke。
- AKShare 使用 `stock_history_dividend_detail(symbol, indicator, date)`，必须提供已知除权日期；禁止调用无日期参数的全历史列表接口。返回详情保留原始 item/value 结构，待独立映射。
- TQCenter 使用注入式 `get_divid_factors(stock_code, start_time, end_time)`，限定单证券和最多 10 个自然日；CI 不启动 Windows 客户端。
- 新增三源 mock 契约测试，覆盖精确请求参数、代码范围、日期边界、重复事件、AKShare 不允许无界查询、BaoStock logout。
- 该阶段只完成 RAW 适配和 mock 测试，不代表 NORMALIZED corporate_actions、复权因子对账或真实接口验证已完成。

## B1.5 未复权日线正式采集入口（2026-12-18）

- 新增 `RawDailyBarsCollector`：BaoStock、AKShare 和注入式 TQCenter 适配器保留供应商原始字段，只增加统一证券代码与交易日期范围标识。
- 新增本地正式入口 `scripts/collect_daily_bars.py`：通过 CollectionEngine 先发布 RAW JSONL/Manifest，再进行单位转换和未复权行情标准化，发布 NORMALIZED Parquet/Manifest。
- NORMALIZED Manifest 的 parent_manifest_ids 指向本次 RAW Manifest；两层 Manifest 均登记到 DuckDB Catalog。
- 支持多证券和任意本地日期区间；正式采集没有 CI 的单证券/10 日限制。操作者可按数据源限制分批提交，`--max-rows` 是可选的输出安全阈值。
- TQCenter 使用 `module.path:attribute` 注入本地 fetch callable，并显式传入字段映射、成交量单位和成交额单位；CI 仅用 fixture，不启动 Windows 客户端。
- 专项 CI [Run 50288997485](https://github.com/billowy-ai/AShareData/actions/runs/50288997485) 通过：**38 passed in 1.98s**；本地 CLI 的语法编译和 `--help` 检查通过。
- 该里程碑验证了本地采集与 RAW → NORMALIZED 发布代码路径，不等于已完成全市场/全历史数据采集，也不等于 BaoStock、AKShare 日线真实接口逐行核验。真实样本验证仍需单独有界执行。



## D07.3 指数成分快照对账与覆盖率（2026-12-19）

- 新增跨源快照比较：按指数和完全相同的 snapshot_date 对齐成员，输出各来源成员数、并集/交集、成员差异和缺失来源。
- 新增来源覆盖明细：按来源、指数、快照日期统计成分数量、带权重数量和来源实际更新日期集合。
- 新增单来源多快照的成员变化分析，记录新增、剔除、变化比例及大幅变化提示；不推断成员有效日期。
- 权重单位尚未确认时保留 provider_native，不做跨源权重比较；只有明确相同的非原生单位才比较数值。
- 新增 CLI，可读入多个来源的 NORMALIZED Parquet，输出 JSON；可选写入 DERIVED 报告并登记父 Manifest 血缘。
- 补齐 index_constituent_snapshots Schema Registry 和 quality rules；修复原采集发布入口依赖该 schema 但 registry 未登记的问题。
- 补充裸北京证券代码 4/8 开头的 BJ 交易所映射测试。
- 新增 reconciliation 单元测试。当前实现等待统一批次 CI；未执行真实来源全量采集。
- 尚未完成：TQCenter Windows 原生验证；AKShare 当前快照不能提供历史回填；BaoStock 只覆盖适配器明确支持的指数。输入快照覆盖率不等于全市场历史覆盖率。


### D07.3 自动化验收结果（2026-12-19）

- 统一批次 CI：[Run #2](https://github.com/billowy-ai/AShareData/actions/runs/50337912603) **success**。
- `compileall src scripts` 通过；完整 `pytest tests` 通过。
- 本次 live provider smoke 按工作流默认策略跳过；没有访问实时数据源，没有全量/全历史采集。
- 本次 CI 证明代码与离线测试通过，不代表 TQCenter Windows 原生接口或历史成分数据覆盖已经验收。


## 真实数据验证台账

所有数据域真实来源测试统一维护于 [docs/real-data-validation-plan.md](real-data-validation-plan.md)，当前登记 RT-001 至 RT-114，并已回写 2026-12-27 Windows 本机有界实测结果（详见 [docs/windows-live-validation.md](windows-live-validation.md)）。该台账区分 L1 接口可用性、L2 数据正确性、L3 历史覆盖率、L4 业务一致性；代码/fixture/普通 CI 通过不得替代真实数据验收。新增或执行真实测试时，必须更新对应 RT 项及证据，不得在不同文档维护相互矛盾的状态。


## D1.6 industry taxonomy and daily-index foundation (2026-12-19)

Implemented:
- Added `industry_master` and `industry_daily` NORMALIZED schemas with composite keys that preserve classification system and version.
- Added strict industry taxonomy normalization: required identity/name, duplicate rejection, safe industry codes, explicit source and collection timestamp.
- Added industry daily normalization with bounded dates, duplicate-date rejection, OHLC consistency checks and explicit volume/turnover unit conversion.
- Added AKShare Eastmoney industry-board master and daily-history adapters. The current master is labeled `eastmoney_industry/provider_current`; it is not treated as a historical taxonomy revision.
- Added injected TQCenter master/daily adapter contracts. Native Windows client behavior and units remain unverified.
- Added schema/quality and mock API contract tests.
- Added `scripts/collect_industry_data.py` for bounded local master/daily collection, RAW JSONL + RAW Manifest, NORMALIZED Parquet, quality report, NORMALIZED Manifest and DuckDB lineage. Automatic retries are disabled for this provider path.

Important source boundary:
- BaoStock's per-security industry classification is not an industry index time series. This milestone does not fabricate industry index bars from stock bars or claim a complete BaoStock industry taxonomy feed.
- Current industry master snapshots do not establish historical `industry_members` validity intervals. Historical membership remains a separate PIT evidence task.

Still open:
- Add source-specific live sample evidence and improve operational guidance from local runs.
- Add a bounded BaoStock per-security industry mapping adapter if it adds useful independent coverage.
- Reconcile taxonomy names/codes against official classification standards and establish explicit version/effective-date evidence.
- Perform bounded AKShare live checks and TQCenter Windows native checks; update RT-083/RT-084 only when evidence is stored.
- Add industry history coverage and membership PIT reports after provider history capability is established.

See [industry data guide](industry-data.md). This is a code foundation milestone, not a real-data acceptance.


## D1.7 行业历史成分与 PIT 基础（2026-12-19）

已实现代码基础：
- 新增 `industry_member_snapshots` NORMALIZED Schema，主键隔离分类体系、分类版本、行业、证券、快照日期和来源。
- 重构 `industry_members` 为来源明确生效日期的有效区间表，采用左闭右开 `[valid_from, valid_to)`，复合主键包含分类体系/版本、行业、证券、生效起始日和来源。
- 新增 DERIVED `industry_membership_observations`，明确标记 `snapshot_only`，不将两次观测差异推断为精确生效日期。
- 新增 AKShare 当前行业成分快照适配器（`stock_board_industry_cons_em`）及 TQCenter 注入式采集器；采集要求显式快照日期、行业代码和最大行数。
- 新增有效区间标准化、快照观察记录归并、按分类体系/版本/行业/日期查询 PIT 的 helper；支持 knowledge cutoff，过滤当时尚不可用的信息。
- 重叠有效区间会明确报歧义，不静默选择来源。
- 新增 Schema/quality rules 和单元测试，覆盖版本隔离、快照不能冒充有效日期、PIT knowledge cutoff、重复和区间边界。
- 更新真实验收台账 RT-085/RT-086；真实数据状态仍为未验证。

未完成：
- 已新增 `scripts/collect_industry_members.py`，接入本地 RAW JSONL → NORMALIZED Parquet → Manifest → DuckDB Catalog 发布链路；仍需 CI 验收。
- 基于多个完整快照建立可靠的观测变化报告，并验证快照完整性与来源一致性。
- BaoStock 行业归属能力核实；TQCenter Windows 原生接口验证。
- 真实历史有效期证据、覆盖率和 PIT L3/L4 验收。

本阶段离线 CI 通过前不得标记 D1.7 完成。自动 CI 仅在本批代码与文档集中完成后更新一次 `.github/ci/batch-ready`。


## D1.8 概念板块数据模型与 PIT（离线开发完成；真实数据验收待执行）

- 新增独立 `concept_master`、`concept_member_snapshots`、`concept_members` 和 `concept_membership_observations` Schema；概念 taxonomy/version 与行业分类完全隔离。
- 新增概念主数据和成员快照归一化、沪深北证券代码规范化、来源明确有效区间、快照观测区间归并和 PIT knowledge cutoff 查询。
- 快照差异只标记 `snapshot_only`，不推断调入/调出业务生效日；PIT 仅返回来源明确的有效区间。
- AKShare 候选接口为 `stock_board_concept_name_em` 和 `stock_board_concept_cons_em`，当前只按当前列表/当前成分快照处理；TQCenter 使用有界注入式适配器，Windows 原生验证待完成；不声称 BaoStock 提供概念历史。
- 当前已加入离线单元测试；完整 RAW → Parquet / Manifest / DuckDB 发布入口及真实数据验证仍在开发中。


### D1.8 离线实现进展

- Schema Registry 升级至 1.8.0，新增四个概念数据集；quality rules 升级至 1.4.0。
- 新增 `ashare_data.collection.concepts`，覆盖概念主数据、成分快照、来源证据有效区间、snapshot-only 观测区间和 PIT knowledge cutoff。
- 新增 AKShare Eastmoney 当前概念列表/成分接口适配函数；概念成分仅请求指定概念。AKShare CLI 强制 snapshot_date 为 Asia/Shanghai 当日。
- 新增 TQCenter 注入式采集入口，显式字段映射；不在 Linux CI 启动原生客户端。
- 新增 `scripts/collect_concept_master.py` 与 `scripts/collect_concept_members.py`，分别接入概念主数据和成分快照的 RAW JSONL → NORMALIZED Parquet → Manifest → DuckDB Catalog。
- 新增概念归一化、快照差异、有效区间、PIT、AKShare 参数契约和 Arrow Schema 测试。
- 离线 CI 尚待本批次集中验收；RT-087–RT-090 真实数据状态均未通过。


### D1.8 集中回归验收结果（2026-12-19）

- 批次 CI：[Run #10](https://github.com/billowy-ai/AShareData/actions/runs/50349234428) **success**。
- Python 3.12 `compileall src scripts` 通过。
- 完整测试套件：**320 passed，0 failed，3 warnings**。
- 真实数据 Smoke 按默认策略跳过；未访问 AKShare/BaoStock 实时接口，未启动 TQCenter Windows 客户端，未执行全市场或全历史采集。
- 本次 CI 仅证明 D1.8 离线代码、Schema、质量规则、采集入口和回归测试通过。RT-087–RT-090 仍为未验证，必须在有界真实接口测试及历史证据覆盖后再更新。


## D1.9 全局数据健康度分析（首版离线实现）

- 新增 `ashare_data.health`，按完整性、准确性、及时性、一致性、可靠性、可追溯性六维分析 Catalog 元数据。
- 新增 `MetadataCatalog.health_inventory()`，只读取来源、最新 Manifest、文件登记数量和父 Manifest 数量；不扫描 Parquet 文件。
- 新增 `scripts/analyze_data_health.py`，输出机器可读 JSON 报告，支持 freshness 阈值和维度权重覆盖。
- 每个维度保留状态、分数与证据；未知维度不进入分数。报告同时输出可评估数据集数/比例，避免只看聚合分数。
- 来源 registry 的 configured/validated 不是运行成功率；新增 CollectionEngine 采集尝试历史，按滚动窗口计算真实来源成功/失败率，幂等复用不计入分母，样本不足时保持 warning/unknown。
- 未登记质量结果、数据日期、来源或 lineage 的情况不会被伪装为 pass；未来数据日期产生 warning。
- PIT 风险和 RT-001–RT-114 真实数据验收状态不由元数据评分推断，不会被自动升级。
- 当前仍需补充：数据域历史覆盖基准、独立多源准确性证据、PIT 专项检查器，以及行业/概念成分专项对账检查器；首版不计算跨数据集简单平均总分。
- 本阶段只做离线代码和 fixture 测试，不运行真实数据 Smoke。


### D1.9.2 采集运行历史与来源可靠性（离线实现完成）

- DuckDB Catalog 新增 `collection_attempts`，记录 CollectionEngine 管理的每次采集尝试：来源、数据集、run_id、开始/结束时间、耗时、状态、行数、Manifest、异常类型和截断后的错误摘要。
- CollectionEngine 在成功和异常退出时自动记录尝试；元数据写入失败只记录日志，不覆盖原始采集结果或异常。
- 幂等命中单独记为 `reused`，不进入成功率分母，避免重复调用虚增来源可靠性。
- 来源可靠性按可配置滚动窗口统计成功/失败；样本少于 5 次一律为 warning；达到 5 次后，成功率低于 95% 为 fail，至少 5 次且成功率不低于 99% 才为 pass。
- 健康度完整性增加 Manifest 声明文件数与 Catalog 实际登记文件数对账；报告增加维度覆盖率。
- 运行历史仅覆盖通过 CollectionEngine 执行的任务；未接入 CollectionEngine 的专用 CLI/外部运行仍不会被虚构为有历史记录。
- 集中回归 CI [Run #12](https://github.com/billowy-ai/AShareData/actions/runs/50351386686) 通过：Python 3.12 compileall 成功，完整测试 **327 passed、0 failed、3 warnings**；真实 Smoke skipped。
- 本阶段不触发真实数据请求；RT-001–RT-114 状态不变。


### D1.9 集中回归最终结果（2026-12-19）

- 首轮健康度基础回归 [Run #11](https://github.com/billowy-ai/AShareData/actions/runs/50350658918)：**324 passed，0 failed，3 warnings**。
- 运行历史与来源可靠性回归 [Run #12](https://github.com/billowy-ai/AShareData/actions/runs/50351386686)：**327 passed，0 failed，3 warnings**。
- 全局评分治理回归 [Run #13](https://github.com/billowy-ai/AShareData/actions/runs/50351705186)：**328 passed，0 failed，3 warnings**。
- 小样本可靠性保护回归 [Run #14](https://github.com/billowy-ai/AShareData/actions/runs/50352025904)：**329 passed，0 failed，3 warnings**。
- 所有批次 Python 3.12 compileall 均通过；真实数据 Smoke 均 skipped，没有请求 AKShare/BaoStock，没有启动 TQCenter Windows 客户端，没有全市场或全历史采集。
- D1.9 元数据健康度基础与 CollectionEngine 来源运行可靠性离线实现完成。真实数据健康验收仍未完成；RT-001–RT-114 状态不变。


### D1.9.3 覆盖率、多源对账与 PIT 风险检查（离线实现，待集中 CI）

- Catalog 新增显式覆盖率分母/观测、多源比较结果、PIT 审计发现三类证据表和写入 API。
- 覆盖率只依据显式注册的 universe/scope 分母与最近观测计算；缺分母或观测时为 unknown，不根据 manifest 行数猜测全市场覆盖率。
- 多源准确性对账记录来源组合、样本量、差异量、测量时间和证据；独立对账优先于单一来源 quality_status。
- 行业/概念成员对账作为独立 comparison_type 展示，不混用 taxonomy 或将 snapshot-only 当有效区间。
- 新增 `audit_pit_records`，检查 available_at 缺失/晚于 knowledge cutoff、snapshot-only 混入有效区间查询、无效有效期；可将结果持久化并纳入数据集阻断状态。
- CLI 支持输入有界 PIT JSON 样本，不扫描全量 Parquet，不请求真实数据源。
- 离线测试覆盖覆盖率阈值、多源差异、成员对账分类、PIT 风险和未知状态。
- RT-001–RT-114 不因离线审计工具或 fixture 自动升级。


### D1.9.3 准确性证据边界修正

- 单来源质量规则通过不再直接把准确性标记为 pass；准确性 pass 必须有独立来源对照证据。
- 健康报告 Schema 版本升级为 1.1.0，以容纳覆盖率、多源比较、PIT 风险和成员对账字段。


### D1.9.3 对账与 PIT 检查补强

- 覆盖率跨多个 scope 采用最差 scope 评分，避免简单平均掩盖缺口。
- 行业/概念成分快照对账仅比较 taxonomy、taxonomy_version、分类代码和 snapshot_date 完全一致的范围；单侧缺失的 scope 计为差异。
- PIT 审计增加同一分类体系/版本/行业或概念/证券的有效区间重叠检测。
- 单来源 quality pass 不再作为准确性 pass；必须有独立对照证据。


### D1.9.3 最终回归修复准备

- 覆盖率分值使用百分制阈值（99/95），并以最低 scope 覆盖率作为保守结果。
- 行业/概念成员对账增加仅单侧存在的 scope 差异统计。
- PIT 审计补充同一证券/分类范围有效区间重叠检查。
- 准确性只有独立来源样本量达到最低门槛且差异率满足阈值时才可 pass。


### D1.9 覆盖率、多源准确性、成员对账与 PIT 风险最终验收（2026-12-19）

- 最终集中回归 [Run #19](https://github.com/billowy-ai/AShareData/actions/runs/50354151969)：**339 passed，0 failed，3 warnings**。
- Python 3.12 `compileall src scripts` 通过。
- 覆盖率使用显式分母和观测；多 scope 采用最低覆盖率，不用平均数掩盖短板。
- 准确性必须有独立来源比较；单来源 quality pass 不会伪装成独立准确性通过。
- 行业/概念成分快照对账按 taxonomy、taxonomy_version、分类代码和 snapshot_date 严格匹配；单侧缺失 scope 计入差异。
- PIT 检查覆盖 available_at 缺失/晚于 knowledge cutoff、snapshot-only 混入、有效期无效及区间重叠；审计结果可持久化并参与数据集健康状态。
- 真实数据 Smoke skipped；未访问 AKShare/BaoStock 实时接口，未启动 TQCenter Windows 客户端，未执行全市场或全历史采集。
- D1.9 离线功能实现与回归完成。RT-001–RT-114 真实数据验收状态保持原值，不能以本次离线 CI 通过代替真实数据验收。


## D2：真实数据质量验收与健康度证据接入

- [x] D2.1：将 RT-001～RT-114 权威验收台账解析为机器可读报告；严格保留真实验收状态，不由离线 CI 自动升级。
- [x] D2.2：把采集运行证据（run_id、来源、数据集、状态、重试次数、行数、耗时、Manifest、数据日期）与健康度报告建立可审计关联；报告不暴露原始错误消息。
- [x] D2.3：为各数据域建立显式覆盖分母模板与证据导入 CLI；分母必须有独立来源依据，覆盖率没有可靠分母时保持 unknown。
- [x] D2.4：为有界真实 Smoke 建立证据包导入流程，自动关联 RT ID；证据仅追加，必须人工确认后才能变更状态。
- [x] D2.5：增加数据源/数据集/全局层次的验收摘要、阻断项和可复现报告测试；报告 Schema 升级至 1.2.0。
- [x] D2.6：批次 CI 离线回归与文档验收；Run #23 成功，364 passed、0 failed、3 warnings，真实 Smoke 按策略跳过。


### D2 阶段结项（2026-12-19）

D2.1～D2.6 全部完成。Data Health 1.2.0 已接入 RT 验收台账、采集运行明细、覆盖分母证据和有界真实测试证据引用。最终离线回归见 [Batch CI Run #23](https://github.com/billowy-ai/AShareData/actions/runs/50358304759)：364 passed、0 failed、3 warnings。RT-001～RT-114 状态保持原样；真实数据验证仍需独立执行。


## D3：有界真实数据验收执行器

- [x] D3.1：人工 Smoke 执行器首批开放 RT-007/008/017/018；Run #24：369 passed、0 failed、3 warnings。
- [x] D3.2：增加 RT-032/033 指数日线；单指数、最多 10 个日历日；Run #25：371 passed、0 failed、3 warnings。
- [x] D3.3：增加 RT-038/039 指数成分快照；只开放 CSI 50，严格 snapshot-only；Run #26：375 passed、0 failed、3 warnings。
- [x] D3.4：增加 RT-051/052 公司行为 RAW Smoke；单证券、单年度/单除权日、max_rows；Run #28：379 passed、0 failed、3 warnings。Run #27 曾暴露注入式 fetcher 兼容问题，已修复后通过。
- [ ] D3.5：ST/停复牌/退市事件 Smoke 暂缓。AKShare 当前 ST 名单只是状态快照，BaoStock isST 是日频辅助字段，退市名单不覆盖 ST 实施/撤销；待发现有公告/生效日期证据的可靠来源。
- [x] D3.6：L2 独立来源 reference、L3 覆盖分子/分母、L4 版本化业务检查证据门禁；Run #29：382 passed、0 failed、3 warnings。
- [ ] D3.7：TQCenter Windows 原生客户端 Smoke 工具与 RT-009/019/034/040/053 验收；Linux CI 不模拟真实通过。
- [x] D3.8：集中离线 CI 回归机制已覆盖 D3.1～D3.6；Live Smoke 全部按策略 skipped，没有自动触发真实请求。

D3 当前完成了执行器、证据保存和层级验收门禁；未完成项主要依赖真实来源能力和 Windows 客户端环境。任何离线 CI 通过都不代表 RT-001～RT-114 的真实数据验收状态通过。

## D3.7 Smoke 证据文件完整性校验（离线实现与回归完成）

真实 Smoke 执行器现在为每个证据包中的 RAW、NORMALIZED 和 report 文件生成 SHA-256、文件大小及绝对路径元数据。哈希在文件写入完成后计算，统一放在 evidence 引用对象的 `artifact_integrity` 字段中，随 D2 evidence importer 一起进入 Catalog。

- `evidence.json` 本身不纳入哈希，避免自引用。
- 该机制用于检测证据文件被意外修改、路径串包或复制损坏；它不是来源真实性签名，也不能证明数据源内容正确。
- 真实 L2-L4 仍需独立来源、覆盖分母和版本化业务检查证据；哈希不提升验收等级。
- 单元测试核对三个产物的 SHA-256 和字节数。
- 本批只修改代码与离线测试，不触发真实数据请求。

## D3.8 Smoke 证据包导入前完整性复核（离线实现与回归完成）

- `register_validation_evidence` 在写入 Catalog 前复核 RAW、NORMALIZED、report 三个文件的 SHA-256 和字节数。
- 证据文件缺失、摘要不匹配、长度不匹配、路径与 RAW/report 引用不一致、完整性结构不完整时拒绝导入。
- 可选 `base_dir` 路径边界保护，防止证据文件路径逃逸指定证据目录。
- 旧版无 `artifact_integrity` 的证据包保持兼容，但记录 `legacy_unverified`，不伪装成已验证。
- 完整性通过只证明文件与其声明摘要一致，不证明来源真实性或业务数据正确性。
- 新增正常导入、篡改、缺失、大小错误、路径错配和旧版兼容测试。
- 本批仅运行离线测试；真实数据 Smoke 不纳入自动 CI。


## D3.9 证据包导入路径边界与身份完整性（离线实现与回归完成）

- 哈希证据包导入现在必须显式提供 `evidence_base_dir`，不再允许调用方省略根目录而跳过路径边界检查。
- RAW、NORMALIZED、report 三个产物在解析真实文件前均执行 resolve 后的目录包含性检查，拒绝目录外文件及符号链接解析后的越界路径。
- 旧版无哈希证据包继续标记 `legacy_unverified`，不要求伪造文件根目录；新哈希包必须提供根目录。
- 重复导入仍由 Catalog 的证据唯一键保持幂等；导入不改变 RT 台账状态。
- 新增缺少根目录与目录逃逸测试。本阶段未执行实时数据采集。


### D3.9.1 导入调用方根目录接入与回归修正

- 哈希证据包的所有导入调用方必须传递实际证据包目录；Smoke Runner 测试使用本次 run 目录作为 `evidence_base_dir`。
- 篡改/缺失/大小/引用错配参数化测试显式传入 bundle 根目录，确保断言覆盖对应完整性检查，而不是被“根目录必填”前置校验提前拦截。
- 非哈希旧证据测试不传入不存在的目录变量，继续验证 `legacy_unverified` 兼容路径。
- Run #33 暴露上述调用方遗漏；修复后重新集中回归，Run #33 的失败结果不作为修复后代码的验收依据。


### D3.9.2 版本化证据 Manifest 与身份绑定（离线实现与回归完成）

- Smoke Runner 为每个新证据包生成 `manifest.json`，schema 版本为 `1.0.0`；清单记录 RT test_id、run_id、provider/API、branch、commit、tested_at、有界 scope，以及 RAW/NORMALIZED/report 的路径、SHA-256 和字节数。
- manifest 不对自身做哈希；其 SHA-256 由 evidence.json 的 `manifest_id` / `manifest_sha256` 引用，避免自引用。
- 导入器验证 manifest 路径位于 evidence_base_dir 内、文件存在、SHA-256 正确、manifest_id 一致，并逐字段核对 RT ID、run_id、来源/API、Git branch/commit、测试时间、scope 和 artifact 清单。
- 新版 Smoke 哈希证据包缺少 manifest、清单被篡改、身份字段错配或 artifact 声明不一致时拒绝导入；D3.7/D3.8 已生成的旧哈希证据仍校验原有 artifact 摘要，但 manifest 状态标记为 `legacy_unverified`，保持兼容。旧版无哈希证据同样显式标记 `legacy_unverified`。
- Data Health 报告 Schema 升级至 1.3.0，逐条展示 artifact/manifest verification status，并输出 verified、legacy_unverified、missing 计数；证据导入 CLI 默认以 evidence.json 所在目录作为证据包根目录，也支持显式 `--evidence-base-dir`；RT 台账状态不会因导入或报告自动升级。
- 该机制验证证据包内部完整性与身份关联，不代表数据源真实性或业务数据准确性；本阶段不执行真实数据采集。


### D3.9 集中回归结项（2026-12-19）

- 最终集中回归 [Run #36](https://github.com/billowy-ai/AShareData/actions/runs/50424318073)：**397 passed，0 failed，3 warnings**。
- Python 3.12 `compileall src scripts` 通过；完整 pytest 通过；证据导入 CLI 根目录解析测试通过。
- 新 Smoke 证据包生成版本化 manifest；导入前验证 SHA-256、包目录边界、RT/run/provider/API/Git commit/test_id/scope 与产物清单一致性。
- D3.7/D3.8 旧哈希证据继续校验既有 artifact 摘要，缺少 manifest 时单独标记 `legacy_unverified`，保持兼容。
- Data Health 1.3.0 展示每条证据的 artifact/manifest 状态及汇总计数；RT-001～RT-114 台账状态不自动升级。
- Live Smoke 两个步骤均 skipped；没有请求 AKShare/BaoStock 实时接口，没有启动 TQCenter Windows 客户端，没有执行全市场或全历史采集。
- D3.9 离线实现、导入入口、兼容性与回归全部完成。真实数据 L1-L4 验收仍按 RT 台账单独执行。


## D3.5.1 CNINFO 风险公告候选采集（离线实现与回归完成）

- 新增 `CNInfoEventAnnouncementCollector` 和有界 CNINFO 查询：单证券、单类别、最多 7 个日历日、单页、每页最多 30 条；固定两次 HTTP 请求（证券代码/orgId 映射 + 公告查询），无自动分页、无自动重试。
- 支持 CNINFO 的“风险提示”“特别处理和退市”“退市整理期”三个公告类别；保留 total_count、returned_count 和 truncated，发现上游总量超过单页时明确标记截断，不声称覆盖完整。
- 新增 NORMALIZED `security_event_announcements`：保存公告标题、公告日/精确公告时间、公告 ID、orgId、详情 URL、可选 PDF URL、查询类别和日期范围。
- 新增 `scripts/collect_security_event_announcements.py`，接入 RAW JSONL → NORMALIZED Parquet → Manifest → DuckDB Catalog，固定 `max_retries=0`。
- 空公告结果允许正常发布；若上游 total_count 大于零但实际返回空列表，拒绝发布不完整数据。
- **不从标题推断 ST/*ST 类型、生效日期或撤销日期**；公告候选与 `security_events` 业务事件分层。后续必须读取原始公告/PDF，提取并核对公告日期与明确生效日期后才能形成业务事件。
- 离线测试覆盖请求边界、单页/截断、代码匹配、重复公告、时间范围、URL 和不推断事件日期。真实数据尚未请求，RT-060～RT-072 状态保持未验证。


### D3.5.1 集中回归结项（2026-12-19）

- 最终集中回归 [Run #39](https://github.com/billowy-ai/AShareData/actions/runs/50425284194)：**405 passed，0 failed，3 warnings**。
- Python 3.12 `compileall src scripts` 通过；完整 pytest 通过；CNINFO adapter、CollectorEngine 接口、Schema 1.9.0、Quality Rules 1.5.0 与采集发布 CLI 均纳入离线回归。
- CNINFO Live Smoke 未执行；没有发起真实 CNINFO 请求，也没有批量下载公告/PDF。
- D3.5.1 只完成公告候选元数据接入。CNINFO 源能力仍标记 unverified；RT-060～RT-072 真实验收状态不变。
- 下一步 D3.5.2：受控下载单份原始 PDF，验证 SHA-256、文件大小与来源 URL；提取文本并标记 OCR-required；建立“明确日期证据”抽取与人工复核门禁，禁止从标题推断业务生效日期。


## D3.5.2 CNINFO 原始公告 PDF 下载与文本提取（离线实现与回归完成）

- 新增单份 CNINFO PDF 下载器：仅允许 `static.cninfo.com.cn` HTTPS，检查重定向最终主机；默认 20 MiB、15 秒、单请求、无重试。
- 下载后验证 Content-Length、PDF magic bytes、SHA-256、文件大小；原始 PDF 和报告不允许覆盖既有文件。
- 新增 pypdf 文本提取，默认最多 100 页和 2,000,000 字符；扫描版/无文本文件标记 `ocr_required`，不在 CI 自动 OCR。
- 新增 `scripts/extract_cninfo_announcement_pdf.py`，要求传入 announcement_id 与 security_code，将原始 PDF、UTF-8 文本和不包含全文的提取报告分别发布到 RAW/DERIVED/metadata 标准目录，并在报告中绑定公告身份。
- 不从公告标题或提取文本直接创建 `security_events`，有效日期仍需明确证据与人工复核。
- 离线测试覆盖域名限制、重定向、Content-Type、文件大小、PDF 文件头、SHA-256、页数/字符数上限、OCR-required 标记和不可覆盖规则；不发起真实 CNINFO 下载。


### D3.5.2 集中回归结项（2026-12-19）

- 最终集中回归 [Run #40](https://github.com/billowy-ai/AShareData/actions/runs/50425797817)：**414 passed，0 failed，3 warnings**。
- Python 3.12 `compileall src scripts` 通过；完整 pytest 通过；pypdf 依赖安装通过。
- PDF 下载器和文本提取器只做离线 mock 测试；Live Smoke skipped，没有请求 CNINFO，也没有下载真实公告 PDF。
- 输出分别落在 RAW PDF、DERIVED 文本和 metadata 报告目录；报告记录公告 ID/证券代码、来源 URL、PDF/文本哈希、字节数、页数和提取状态。
- 扫描件/无文本 PDF 标记 `ocr_required`；没有自动 OCR，也没有从公告文本直接生成业务事件。
- D3.5.2 离线实现与回归完成；下一步 D3.5.3 建立规则化事件类型/明确日期候选提取，并保留人工复核门禁。


## D3.5.3 CNINFO 事件类型与明确日期候选提取（离线实现与回归完成）

- 新增规则解析器，从公告标题提取风险警示实施/撤销/变更、停牌/复牌、进入退市整理期、终止上市等事件类型候选。
- 从 PDF 提取文本中识别明确年月日，保留命中原文、字符位置和上下文，并标注日期角色候选（风险警示、停牌、复牌、退市等）。
- 对“可能”“拟”“预计”“事先告知书”等条件/预告表述标记 `conditional`，不当作已生效事实。
- 新增 `scripts/classify_cninfo_announcement.py`，要求同时提供公告元数据、文本文件和提取报告；先复核 PDF/文本文件的 SHA-256、大小、公告身份与来源 URL，再输出 review-only JSON。
- 所有候选始终 `requires_manual_review=true`，并显式 `no_automatic_event_publish=true`；不生成可直接用于 PIT 的 `effective_date`，不写入 `security_events`，不改变 RT 台账。
- 测试覆盖多事件标题、停复牌组合、明确日期上下文、条件性表述、无关公告、非法日期和文本长度上限。


### D3.5.3 集中回归结项（2026-12-19）

- 最终集中回归 [Run #41](https://github.com/billowy-ai/AShareData/actions/runs/50426150766)：**419 passed，0 failed，3 warnings**。
- Python 3.12 `compileall src scripts` 与完整 pytest 通过。
- 标题规则候选覆盖风险警示实施/撤销/变更、停牌/复牌、退市整理期与终止上市；正文日期候选保留原文上下文与字符位置。
- “可能/拟/预计/事先告知”等措辞标记 conditional；所有候选均要求人工复核。
- Live Smoke skipped；没有请求 CNINFO，也没有下载真实 PDF。RT-060～RT-072 真实验收状态保持不变。


## D3.5.4 CNINFO 人工审核与事件晋升门禁（离线实现，待集中 CI）

- 新增稳定的 `date_evidence_id`，供人工审核精确引用日期证据。
- 新增审核契约：announcement_id/security_code/reviewer/reviewed_at 必须一致；每个 candidate_id 只能决策一次；decision 只能 approve/reject/defer。
- approve 必须引用与 event_type 对应的日期角色（风险警示、停牌、复牌、退市整理期、终止上市）；不能把公告日期当作生效日期。
- conditional 候选必须显式 `confirm_conditional_claim=true` 并填写审核说明；缺少 PDF/文本 SHA-256、原始公告 ID/URL、审核人或带时区审核时间时拒绝晋升；OCR-required 或截断文本不得批准。
- 批准结果调用既有 `normalize_security_events` 生成规范化事件 JSON；reject/defer 不生成事件。
- 输出包含 review_id、审核记录、文档 SHA-256 与 `published=false`；本阶段不写入 DuckDB/Parquet，不自动更新 RT 台账。
- 新增 `scripts/approve_cninfo_event_candidates.py`，作为人工审核后生成待导入事件文件的 CLI。


## TQCenter 主数据源升级（2026-12-19）

已将 TQCenter 本地模式提升为主要数据采集来源，AKShare 定位为补充/交叉验证，BaoStock 定位为适用数据域补充，交易所和巨潮资讯定位为官方证据。此调整不改变 RAW → NORMALIZED → DERIVED、Parquet、DuckDB Catalog、Manifest、lineage 和 Data Health 架构。

- 总体方案与 T0-T6 阶段：见 [TQCenter 升级方案](tqcenter-upgrade-plan.md)。
- 当前先执行 T0：盘点现有适配器、注册表、配置、Schema、脚本、测试和 CI；建立接口参数/字段/单位/权限/本地缓存/历史能力契约；形成数据集复用与新增清单。
- T1：证券主数据、交易日历、未复权股票/指数日线。
- T2：公司行为、历史股本、自有静态/动态复权。
- T3：财务与 PIT。
- T4：行业、概念和板块。
- T5：市场、个股、资金和涨跌停统计。
- T6：扩展证券类型和整体验收。

约束：指标和公式由 AShareData 自行计算；TQCenter ForwardFactor 非必需；回测执行使用未复权真实行情，公司行为通过组合账本处理；动态复权用于连续价格研究和历史 PIT 分析。退市历史事件等待后续确认，D3.5 PDF/OCR 深化继续暂停。TQCenter 原生 Windows 验证不以 Linux fixture 替代；GitHub Actions 不执行全市场或全历史采集。

当前状态：**方案和首轮 T0 代码盘点已记录；T1 已新增批量证券资料、native 股票日线和 native SH 日历入口；离线测试待集中 CI；未触发批次 CI，未进行 TQCenter Windows 原生验证或真实数据采集。****


首轮接口代码清单和 Schema 复用判断见 [TQCenter 本地模式接口与代码盘点](tqcenter-interface-inventory.md)。


### T2 股本接口 RAW 适配进展（2026-12-19）

- 已新增 TQCenter get_gb_info_by_date 与 get_gb_info 两种 RAW 适配入口，保留 Zgb/Ltgb 原始值，不做单位推断。
- 新增单证券、31 自然日以内的人工 Windows smoke 脚本；接口依赖本地下载对应证券日 K 线。
- 暂不新增 NORMALIZED 股本 Schema；等待实测确认单位、历史覆盖、可用时间和重复日值语义。


### T1 证券主数据批次发布进展（2026-12-19）

已新增 scripts/collect_security_master.py：显式输入代码列表或文件，固定每批最多 10 只，发布 RAW JSONL/Manifest 和 NORMALIZED Parquet/Manifest，并建立 parent lineage。相同 snapshot/run_id 重跑复用已有产物，不会重复调用或覆盖文件。真实 TQCenter Windows 客户端验证仍待执行。


### TQCenter 升级批次验证记录（2026-12-19）

最新集中 CI Run #48 成功：448 passed、0 failed、3 warnings。覆盖证券主数据分批 RAW→NORMALIZED lineage、重复运行幂等、TQCenter native 适配器 fixture、股本 RAW 校验和公司行为 Date 索引解析。TQCenter Windows 原生 smoke 未执行，因此 L1-L4 真实数据验收状态不变。


### T3 专业财务数据 RAW 适配进展（2026-12-19）

已新增 get_financial_data RAW adapter，支持显式 FN 字段列表、1..10 只证券、公告日期/报告期双时间字段。默认 PIT 研究使用 announce_time 过滤，同时保留 tag_time。专业财务数据包必须先在客户端本地下载。零值空值语义和字段单位暂不转换；因缺少公告具体时刻，暂不写入 available_at，也未新增 NORMALIZED Schema。


### TQCenter T3 批次验证记录（2026-12-19）

Batch CI Run #49 成功：456 passed、0 failed、3 warnings。专业财务 RAW adapter 和 T1 证券主数据分批发布代码通过离线回归。Live TQCenter smoke 未执行，真实数据验收状态不变。


### T4 TQCenter 行业/概念成分快照适配进展（2026-12-19）

已新增 get_stock_list_in_sector RAW adapter：显式 block_code、taxonomy、snapshot_date；调用方需先核验板块代码，固定 block_type=0/list_type=1。返回仅作为当前成员快照，不伪造历史有效区间。由于不支持代码可能回退到自选股，必须单 block 人工 smoke 核验；get_sector_list 详细参数契约仍待确认。


T4 进一步接入：collect_industry_members.py 与 collect_concept_members.py 已支持 native TQCenter get_stock_list_in_sector，分别映射到现有行业/概念当前成员快照流水线。每次最多 10 个经核验的 block_code，snapshot_date 限制为当天，不生成历史有效期。


### TQCenter T4 批次验证记录（2026-12-19）

Batch CI Run #50 成功：462 passed、0 failed、3 warnings。行业/概念 native 快照适配器与脚本、verified block allowlist、snapshot_only 语义通过离线测试。所有真实数据步骤均未在本次 run 验证。


### Windows TQCenter Evidence Collector

已新增 Windows 真实数据证据包生成器和三份有界采集配置：基础证券/日历/未复权日线、复权截止日期实验、公司行为/股本/财务。脚本本身离线测试待本批 CI 完成；当前没有任何 TQCenter 真实调用证据。


## D01 lifecycle implementation status

The lifecycle event pipeline is implemented as a source-evidence layer, separate
from daily security-master snapshots:

- TQCenter RAW security-master batches are reused by snapshot ID; J_start creates
  listing facts without another TQCenter request. IsQuitGP is not interpreted
  as a delisting date.
- BaoStock query_stock_basic RAW results are filtered to A-share stock rows
  (type=1 and supported SH/SZ A-share code ranges); ipoDate and outDate create
  listing and delisting facts. Status alone never creates a dated event.
- AKShare SSE/SZSE delisting-list responses are retained RAW. Explicit listing
  dates are normalized; the SZ termination date creates a delisting fact.
  The current SSE field 暂停上市日期 is not treated as termination date.
  B-share rows are excluded from normalized A-share events. BSE delisting
  history remains an identified coverage gap.
- NORMALIZED security_lifecycle_events is published as Parquet with a quality
  report, immutable manifest and lineage to every input RAW manifest.
- Source observations are retained independently. Conflicting dates are
  summarized in manifest parameters and are not silently reconciled.
- No daily security-master snapshot history is created.

Run the integrated pipeline after collecting the TQCenter A-share security
master:

    python scripts/collect_security_lifecycle.py --tqcenter-snapshot-id <existing-security-master-run-id> --run-id lifecycle-YYYYMMDD

The TQCenter input is reused from the existing local catalog and RAW files.
BaoStock and AKShare are collected into new RAW manifests. Live source coverage,
especially historical completeness and BSE delisting coverage, remains pending
local execution and reconciliation. Offline unit tests were added but have not
been executed in this development batch; no GitHub Actions workflow was run.


### D02 Loop 开发记录（2026-12-22，批次 1）

- 复核既有交易日历实现：三源 RAW 采集、TQCenter native SH 日期入口、市场级 CN Schema、NORMALIZED Parquet、Manifest/Catalog lineage 已存在，本批不重复建设。
- 明确来源职责：TQCenter 优先提供 SH 开市日期观测；BaoStock 提供显式开市/休市基准；AKShare 新浪日历补充开市日期。三者返回语义不等价。
- 新增逐来源覆盖审计，区分已观察开市、已观察闭市和未观察日期；缺失日期保持 unknown，绝不自动转换为休市。
- 覆盖报告已写入 trade_calendar Manifest 参数及 CLI 输出，包含请求区间、发布覆盖率、基准来源覆盖率、来源分布和缺失日期样例。
- 新增离线 fixture 测试；尚未执行测试或集中 CI。TQCenter 真实数据、BaoStock/AKShare 历史完整性仍待后续本地验收。
- D02 下一批：完善交易日历异常/连续性检查，并为已有 trading_status_events Schema 建设来源证据导入和标准化发布入口；真实停复牌数据源未确认前不伪造采集适配器。


### D02 Loop 批次 2（2026-12-22）
- 交易日历健康报告已加入：区分基准源覆盖缺口、未知日期及来源冲突；报告写入 Manifest 参数和 CLI 输出。
- 仍未完成个股停复牌事件的正式发布链路；D02 暂不标记完成。


### D02 Loop 批次 3（2026-12-22）
- 新增经审核停复牌证据 JSONL 的正式发布入口，复用统一数据集发布管线，并要求 RAW Manifest 血缘。
- 未新增未经验证的数据源适配器；真实停复牌数据覆盖仍为待验证项。


## D02 / D03 Loop 开发进度（2026-12-22）

### D02 交易日历与交易状态

- [x] 交易日历来源覆盖审计：显式统计每个来源的观察日、开闭市证据和未知日期。
- [x] 日历健康报告：区分基准源覆盖缺口、未知日期和来源冲突，写入 Manifest 参数。
- [x] 停复牌事件规范化和 PIT 状态重建（此前已有）。
- [x] 经审核停复牌事件 JSONL 发布入口：复用 Schema、Quality、Parquet、Manifest、Catalog，并强制 source_record_id 与 RAW Manifest 血缘。
- [ ] 真实停复牌事件来源适配与历史完整性验收；当前不宣称已覆盖 TQCenter / AKShare / 交易所公告的完整历史。

### D03 历史行情

- [x] 三源个股未复权日线 RAW / NORMALIZED 采集入口（此前已有）。
- [x] 跨源数值对账和来源覆盖缺口识别（此前已有）。
- [x] 新增按交易日历和证券有效区间计算个股日线预期覆盖率；未知/不完整日历不能标记为完整。
- [x] 新增 TQCenter > AKShare > BaoStock 的逐字段优先选择，保留字段来源与冲突明细。
- [x] 新增 stock_daily_preferred DERIVED Schema、质量规则和发布 CLI；每个输入必须绑定同来源且质量通过的 stock_daily Manifest。
- [ ] 全市场全历史采集、TQCenter Windows 原生接口/单位验证、AKShare 历史稳定性和跨源独立样本核验。
- [x] 指数和行业/板块日线统一优先层与交易日历覆盖审计代码；指数支持有效区间，行业按分类体系/版本/代码有效区间审计。\n- [ ] TQCenter 行业历史接口字段和单位的 Windows 本地验证；当前不虚构 BaoStock 行业指数日线能力。


### D04 Loop 衔接：复权因子优先消费统一行情（2026-12-22）

- 公司行为复权因子计算现在优先读取最新且质量通过的 stock_daily_preferred Manifest，而不是把不同来源的原始日线混在一起。
- 如果首选数据集在除权日前最近一个交易日的 close 存在未解决来源冲突，则拒绝计算该事件的复权因子；不会用优先级选择掩盖收盘价冲突。
- 若尚无 stock_daily_preferred 数据集，则保留原有严格策略：从各来源 stock_daily Parquet 读取前收盘价，发现不同来源冲突即拒绝。
- 新增前收盘价读取和冲突保护 fixture 测试；未执行测试或真实公司行为样本验收。


### D05 Loop 批次 1：风险事件公告审核发布链路（2026-12-22）

- 新增安全事件的审核发布 pipeline：输入事件必须引用已采集的 CNINFO 公告 source_record_id，并自动绑定公告日期、公告时间和公告链接。
- 不从公告标题自动推断 ST/*ST 或生效日期；event_type、event_subtype、effective_date、end_date 必须由审核后的 JSONL 明确提供。
- 新增 security_events 质量规则，并扩展事件规范化批次上限为正整数（不再限制 1000 条）。
- 事件发布要求一个或多个已登记且质量通过的 security_event_announcements Manifest 作为父节点，形成可审计血缘。
- 本批增加公告绑定与错配拒绝测试；未执行测试或真实公告覆盖验收。


D05 公告审核发布命令：

```bash
python scripts/publish_security_events.py \
  --input-jsonl approved-security-events.jsonl \
  --parent-manifest <cninfo-announcement-manifest-id> \
  --run-id reviewed-risk-events-2026
```

JSONL 只填写经审核的 event_type、event_subtype、effective_date、end_date、reason、revision_id，以及原公告的 security_code/source_record_id。公告日期、时间和链接由父 Manifest 自动绑定，避免人工录入不一致。标题不会被自动转换成 ST/*ST 状态。


### D06 Loop 批次 1：TQCenter 财务字段映射与 PIT 规范化（2026-12-22）

- TQCenter 专业财务接口已有 RAW 采集器；新增显式 FN 字段映射规范化，字段含义、报表类型、单位和币种由配置提供，不猜测 FN 编号语义。
- 公告时间只有日期粒度时，available_at 保守设为公告日 Asia/Shanghai 当日结束（23:59:59），转换为 UTC；避免把公告日内未知时刻的数据提前暴露给 PIT 查询。
- 原始数值 0 保持为 0；空值语义依官方文档仍需区分接口返回 0 与真正缺失，当前不将 0 自动转为 NULL。
- 新增 financial_facts 质量规则，并将事实规范化批次上限改为正整数，不再固定限制 5000 条。
- 本批先完成映射函数与离线测试；完整 RAW→NORMALIZED CLI 及多源财务对照进入下一批。TQCenter 专业数据需要客户端先下载数据包，实际覆盖仍待 Windows 验证。


TQCenter 财务事实本地采集命令：

```bash
python scripts/collect_tqcenter_financial_facts.py \
  --security-codes 600000.SH \
  --fields FN1,FN96 \
  --field-map configs/tqcenter/financial-field-map.yaml \
  --start-date 2010-01-01 --report-type announce_time \
  --run-id financial-facts-600000
```

字段映射文件必须显式给出 FN 编号对应的 metric_code、statement_type、unit 和 currency。官方接口按证券返回 DataFrame，要求先在本地通达信客户端准备专业财务数据包；公告日期仅有 YYYYMMDD，当前按公告日收盘后可用处理。见通达信官方接口说明：<Link url="https://help.tdx.com.cn/quant/docs/markdown/TdxQuant.md/mindoc-1h10m001ic888.html" title="get_financial_data 官方文档"/>。


### D08 Loop 批次 1：TQCenter 股票交易类行为数据 RAW 适配（2026-12-22）

- 新增 TQCenter get_gpjy_value RAW 适配器，按证券和 GP 字段读取历史股票交易类数据，保留每个日期、原始 Value 数组和原始返回结构。
- 适配器不把 GP 字段直接解释成股东计划、实际成交或股东身份；GP 编号到 metric_code / unit / 数值分量的解释必须由版本化 field map 显式提供。
- 新增 shareholder_activity_facts NORMALIZED Schema 与质量规则，供后续将 GP01 股东人数、GP04 大宗交易、GP05/GP26/GP35 增减持相关序列按字段字典转换为可追溯事实。
- 单次请求限定最多 10 只证券；日期范围、返回代码、字段和重复日期严格校验。
- 本批仅完成 RAW 适配与 mock 测试；TQCenter 本地客户端实际返回结构、字段覆盖及历史起始日期待 Windows 验证。


D08 AKShare 股东户数补充采集：

```bash
python scripts/collect_akshare_shareholder_counts.py \
  --security-codes 600000.SH,000001.SZ \
  --start-date 2017-03-31 --end-date 2026-12-31 \
  --run-id akshare-shareholder-counts-2026
```

该接口按单只证券返回股东户数历史详情；统计截止日作为 observation_date，公告日期作为 available_at 的 PIT 基准。它是东方财富/CNINFO 上游体系的数据，不应被误认为与同源数据完全独立的第三方核验。


### D09 Loop 批次 1：Qlib CSV 数据出口（2026-12-22）

- 新增 Qlib 兼容 CSV 导出器，输入必须是 quality-passed 的 stock_daily_preferred Manifest。
- 导出按证券分文件，字段包含 date/open/high/low/close/volume/money/factor，生成哈希和来源 Manifest 记录。
- raw 模式 factor=1；qfq 模式先计算未来事件 `1 / adjustment_factor` 连乘，再按首个导出交易日归一化为 1；OHLC 乘该 factor、volume 除该 factor、money 保持不变，符合 Qlib 的 adjusted/original factor 定义，并要求显式确认复权因子历史已完成覆盖验收。
- 默认拒绝存在跨源冲突的行情行；只有明确传入 allow-conflicts 才允许导出。
- 本批只负责 Qlib CSV 输入格式，不调用 Qlib dump_bin，也不生成 .bin；本地 Qlib 转换步骤按官方 dump_bin 文档执行。
- 本批尚未执行测试或导出；qfq 因子完整性未验证。


Qlib 导出前必须先生成完整覆盖报告。对账命令使用 preferred Parquet 作为覆盖输入，并提供交易日历、日历覆盖证据、证券生命周期区间以及完整停复牌事件数据。只有覆盖审计为 complete 才可导出，避免 Qlib 将未解释的数据缺口按 NaN 处理成停牌。


Qlib CSV 转换为官方 .bin 格式：

```bash
python scripts/convert_qlib_csv_to_bin.py \
  --qlib-root D:/src/qlib \
  --csv-dir D:/AShareData/exports/qlib-csv \
  --qlib-dir D:/AShareData/exports/qlib-bin
```

该包装器直接调用本地 Qlib 仓库的 scripts/dump_bin.py，不复制或维护 Qlib 的二进制格式实现。Qlib 官方要求 CSV 至少包含 open、high、low、close、volume、factor，factor 定义为复权价格/原始价格；参见 <Link url="https://github.com/microsoft/qlib/blob/main/docs/component/data.rst" title="Qlib Data Layer 文档"/>。


D09 当前 Qlib 导出完整操作顺序（所有文件需来自同一批次/同一时间范围）：

1. 准备 normalized trade_calendar Parquet、calendar coverage report、security lifecycle ranges JSON、完整 trading_status_events Parquet。
2. 用 stock_daily_preferred Parquet 运行 coverage audit：

```bash
python scripts/reconcile_daily_bars.py \
  --input preferred=data/derived/market/stock_daily_preferred/preferred-run.parquet \
  --calendar-parquet data/normalized/market/trade_calendar/calendar.parquet \
  --calendar-coverage-json data/reports/calendar-coverage.json \
  --security-ranges-json data/reports/security-ranges.json \
  --trading-status-parquet data/normalized/events/trading_status_events/status.parquet \
  --suspension-events-complete \
  --output data/reports/preferred-coverage.json
```

3. 只有报告状态为 complete 且 preferred missing_rows=0，才能导出：

```bash
python scripts/export_qlib_csv.py \
  --stock-daily-manifest <stock-daily-preferred-manifest-id> \
  --coverage-audit-json data/reports/preferred-coverage.json \
  --data-root data --catalog-path metadata/catalog.duckdb \
  --output-dir exports/qlib-csv-2026
```

4. 调用本机 Qlib 的 dump_bin.py 转换 CSV 为 .bin。Qlib 的价格/成交量复权由 factor 字段驱动；raw 模式 factor=1，qfq 模式必须额外指定完整且验收过的 adjustment_factors Manifest；因子方向按 `previous_close / theoretical_ex_price` 存储，导出时取倒数以得到 Qlib 的前复权价格/原始价格比率。


## 2026-12-22 Loop 顺序开发新增进度

### D04 公司行为与复权
- [x] 复权因子优先读取质量通过的 stock_daily_preferred。
- [x] 因子 Manifest 同时记录公司行为父节点和前收盘价行情父节点；preferred close 冲突时拒绝计算。
- [ ] 公司行为历史完整性、送转/现金分红/配股/拆并股等边界样本的本地验收。

### D05 风险事件
- [x] 人工审核事件绑定 CNINFO 公告 source_record_id，公告日期/时间/URL 从父 Manifest 读取。
- [ ] 增加更完整的交易所公告来源、ST/*ST 事件类型字典审计、历史状态重建和真实样本验收。

### D06 财务 PIT
- [x] TQCenter 专业财务 RAW → FN 显式映射 → financial_facts NORMALIZED 发布 CLI。
- [x] available_at 按公告日上海时区日终保守设置，避免公告日期内未知时刻造成前视。
- [x] 增加 BaoStock 六类季度报表接口和 AKShare/Sina 三大报表接口，统一进入 financial_facts；各来源独立 Manifest 和 field map。\n- [ ] TQCenter/BaoStock/AKShare 字段字典、单位、合并口径、公告日期和历史覆盖仍需真实数据验收；未完成验收前不自动跨源拼接或覆盖。

### D08 股东与股本行为
- [x] TQCenter GPJY RAW 适配器，原样保存 GP 字段值数组。
- [x] GPJY 到 shareholder_activity_facts 的显式 field-map 规范化与 Manifest 发布。
- [x] AKShare 股东户数历史详情 RAW 采集和 PIT 事实发布；统计截止日与公告日期分开保存。
- [x] shareholder_events 补齐 available_at、revision_id，支持日期和时间粒度 as-of 查询。
- [x] 增加 AKShare/Eastmoney 十大股东、十大流通股东、限售解禁、大宗交易 RAW 采集；增加 ChinaClear 周频质押比例快照 NORMALIZED 数据集。\n- [x] 增加人工审核股东事件的证据绑定和 PIT 发布入口。\n- [ ] TQCenter GP 字段真实语义/单位核验；股东增减持计划/实施/完成的自动化结构化事件与历史覆盖继续开发。

### D09 Qlib 数据出口
- [x] stock_daily_preferred 导出 Qlib CSV，factor 字段 raw=1、qfq=未来除权因子乘积。
- [x] 增加官方 Qlib dump_bin.py 包装器，不复制 Qlib 二进制格式实现。
- [x] 导出强制依赖完整日历、停复牌和证券生命周期覆盖审计；默认拒绝有跨源冲突的行情行。
- [ ] Windows 本地跑通 CSV → .bin，检查日历、instruments、features 和抽样数据；QFQ 仅在公司行为全历史验收后启用。


字段映射模板位于：

- `configs/tqcenter/financial-field-map.example.yaml`\n- `configs/baostock/financial-field-map.example.yaml`\n- `configs/akshare/financial-field-map.example.yaml`
- `configs/shareholders/gpjy-field-map.example.yaml`

两个文件都只是结构模板，不能未经核实直接作为生产字段字典。金融 FN 编号和 GPJY 多值数组的每个 component、单位、币种/倍率，都需要对照本地通达信专业数据说明确认。


BaoStock 财务补充采集命令示例：

```bash
python scripts/collect_baostock_financial_facts.py \
  --security-codes 600000.SH \
  --statement-method query_profit_data \
  --fields netProfit,epsTTM \
  --field-map configs/baostock/financial-field-map.example.yaml \
  --start-date 2010-01-01 --end-date 2026-12-31 \
  --run-id baostock-profit-600000
```

BaoStock 的 pubDate 作为公告可用日期，statDate 作为报告期；无 pubDate 的记录不进入 PIT 事实。BaoStock 字段名和单位仍通过独立 field map 明确配置，不与 TQCenter FN 编号混用。BSE 当前不支持此适配器，不能因此推断北交所历史财务覆盖。


D06 BaoStock 采集器目前覆盖 query_profit_data、query_balance_data、query_cash_flow_data、query_operation_data、query_growth_data、query_dupont_data 六类季度接口。每次按证券/年份/季度查询；statDate 是报告期，pubDate 是公告日期。没有 pubDate 的行不写入 PIT facts。不同接口字段语义和单位差异较大，必须按接口单独维护 field map，不能将 BaoStock 字段名与 TQCenter FN 编号混用。


AKShare/Sina 财务补充采集命令示例：

```bash
python scripts/collect_akshare_financial_facts.py \
  --security-codes 600000.SH \
  --statement income \
  --fields 归母净利润 \
  --field-map configs/akshare/financial-field-map.example.yaml \
  --start-date 2010-01-01 --end-date 2026-12-31 \
  --run-id akshare-income-600000
```

AKShare 的三大报表接口每只证券/报表一次获取历史报表；报表日期作为 report_period，公告日期作为 PIT 可用日期。来源为新浪财经接口，经 AKShare 封装；不能将其与 AKShare 自身东方财富财务指标接口视为同一口径，也不能与 BaoStock/TQCenter 的字段直接拼接。


D06 三源 financial_facts 采集入口：

- TQCenter 主源：`scripts/collect_tqcenter_financial_facts.py`，使用 FN 字段显式映射。
- BaoStock 补源：`scripts/collect_baostock_financial_facts.py`，支持利润、资产负债、现金流、营运、成长和杜邦季度接口。
- AKShare/Sina 补源：`scripts/collect_akshare_financial_facts.py`，支持资产负债表、利润表和现金流量表。
- 三源分别发布 `financial_facts` Manifest，source_id、父 RAW Manifest、公告可用时间和 field_map_version 都保留；暂不在采集时做无损失合并。


### D02 Loop 批次 2：停复牌事件发布入口（2026-12-22）

- 复用既有 `build_trading_status_event_table` / `publish_trading_status_event_dataset`，新增 `trading_status_pipeline.bind_trading_status_events_to_evidence` 与 CLI。
- 输入可以是人工审核后的 JSONL，或 CNINFO 事件审核包的 `normalized_events`；仅允许 trading_suspended/trading_resumed 映射为 suspended/resumed。
- 每条事件必须匹配父 Manifest 中完全一致的 source_id + security_code + source_record_id；公告日期/URL 若存在冲突即拒绝。
- 发布保留父 Manifest 血缘；Manifest 明确标记 source_coverage_claimed=false，不宣称已有完整停复牌采集能力。
- 不新增未经验证的停复牌供应商接口；数据证据可以来自本地导入的交易所/CNINFO 原始记录。


D02 停复牌事件发布：

```bash
python scripts/publish_trading_status_events.py \
  --input approved-trading-status-events.jsonl \
  --parent-dataset raw_trading_status_evidence_raw \
  --parent-manifest <raw-evidence-manifest-id> \
  --run-id reviewed-trading-status-2026
```

如果使用 CNINFO 审核包，可直接把其 `normalized_events` 作为输入；只会提升已审核的停牌/复牌类型，不会根据公告标题自动推断。


停复牌证据 RAW 导入命令（本地文件，不代表自动采集接口）：

```bash
python scripts/import_trading_status_evidence.py \
  --input-jsonl reviewed-source-evidence.jsonl \
  --source-id exchange_sse \
  --start-date 2020-01-01 --end-date 2026-12-31 \
  --run-id sse-trading-status-evidence-2026
```

JSONL 每行至少包含 `security_code`、`source_record_id`、`announcement_date`、`source_url`，并提供 `evidence_text`、`document_path` 或 `document_sha256`。停复牌 `effective_date` 必须由人工审核后写入 approved events，不由导入器从标题或正文自动推断。


### D08 Loop 批次 2：股东事件证据发布

- 增加 shareholder_event_evidence_raw 本地证据导入器。
- 增加 approved shareholder events 到父证据 Manifest 的精确绑定，校验 source/security_code/source_record_id、公告日期和来源 URL。
- 复用现有 shareholder_events PIT normalizer，发布时记录父 Manifest 血缘；不宣称自动覆盖股东增减持、质押、解禁或大宗交易。
- 使用流程：先导入原始公告/文档证据，再对人工审核后的 JSONL 进行发布。


股东事件证据导入与发布：

```bash
python scripts/import_shareholder_event_evidence.py \
  --input-jsonl shareholder-event-evidence.jsonl --source-id cninfo \
  --start-date 2020-01-01 --end-date 2026-12-31 --run-id holder-evidence-2026

python scripts/publish_shareholder_events.py \
  --input approved-shareholder-events.jsonl \
  --parent-dataset raw_shareholder_event_evidence_raw \
  --parent-manifest <raw-evidence-manifest-id> \
  --run-id shareholder-events-2026
```


### D03 / D07 Loop 补充：行业日线与指数/行业覆盖审计

- [x] 复用现有 AKShare Eastmoney 行业主数据和行业日线 RAW → NORMALIZED 管道。
- [x] 增加 TQCenter-first 的 `industry_daily_preferred` DERIVED 层，按字段选择并保留冲突。
- [x] 增加行业日线基于交易日历与 taxonomy/version/industry 有效区间的 coverage audit。
- [x] 增加指数日线基于交易日历与 index 有效区间的 coverage audit。
- [ ] TQCenter 行业历史接口字段和单位仍需 Windows 本地验证；BaoStock 没有被虚构为行业指数日线源。
- [ ] 行业历史范围必须由真实分类版本/有效期证据提供，不能把当前行业分类回填历史。


### D08 Loop 批次 3：AKShare 股东/解禁/大宗 RAW 采集

- 增加 AKShare/Eastmoney 原始采集：十大股东、十大流通股东、限售股解禁明细、大宗交易每日明细。
- 保留上游接口、原始字段、报告期、公告日/事件日、证券代码和确定性 source_record_id。
- 这些数据目前进入 RAW，不在未核验单位/公告时点前直接生成 PIT 事件或因子。
- 当前未发现可确认的 AKShare 股权质押明细接口，因此不伪造质押采集适配器；质押继续列为待确认来源。


AKShare 股东/解禁/大宗 RAW 采集示例：

```bash
python scripts/collect_akshare_shareholder_activity.py \
  --event-types free_top10_holders,restricted_release,block_trade \
  --report-dates 20250930,20251231 \
  --start-date 2026-01-01 --end-date 2026-12-31 \
  --max-total-rows 1000000 \
  --run-id akshare-holder-activity-2026
```

如需完整十大股东（非仅流通股东），可增加 `top10_holders`；默认按 6 类股东类型 × 4 类持股变动筛选拉取，建议先小范围验证再扩大历史日期，避免高频请求。


### D08 Loop 批次 4：中登每周股权质押快照

- 增加中国结算（ChinaClear）官方周频质押比例采集，覆盖全 A 股，历史起点 2018-03-09。
- 从 CN 交易日历自动取每个 ISO 周最后一个交易日，保留无数据周的 query_status。
- 明确把源字段的“万股”转换为股、质押百分比转换为 0–1 比例。
- ChinaClear 接口未提供可验证的公告发布时间，因此 `available_at=null`、`pit_usable=false`；不能直接当作当日收盘前已知因子。
- 需要 AKShare 提供 `stock_gpzy_pledge_ratio_chinaclear`（当前官方 AKShare main 标注 1.20.81 起提供）；旧版本地包会明确报缺少接口。


ChinaClear 质押快照采集示例：

```bash
python scripts/collect_chinaclear_pledge.py \
  --calendar-parquet data/normalized/market/trade_calendar/<calendar-run>.parquet \
  --start-date 2018-03-09 --end-date 2026-12-22 \
  --run-id chinaclear-pledge-2018-2026
```



## 2026-12-23 Loop 开发状态更新

本节覆盖此前 2026-12-22 规划状态表；代码实现、离线测试和真实数据验收分开记录。

| 数据域 | 当前代码状态 | 仍未完成的验收/工作 |
|---|---|---|
| D01 证券生命周期 | TQCenter/BaoStock/AKShare 事件提取与统一发布框架 | 北交所退市历史、历史名称/状态完整性和真实来源覆盖 |
| D02 交易日历/停复牌 | 多源日历对账、覆盖健康报告、证据绑定的停复牌事件发布 | 自动采集能力未确认；完整停复牌证据与历史连续性待验收 |
| D03 行情 | 三源股票/指数行情规范化、优选、冲突与覆盖审计；行业日线基础链路 | TQCenter Windows 实测、全市场历史覆盖、停牌/上市/退市边界样本 |
| D04 公司行为 | 多源规范化、冲突隔离、修订身份追踪、基于质量通过行情计算复权因子 | 真实分红/送转/配股/拆并股样本与全历史完整性 |
| D05 风险事件 | CNINFO 公告证据绑定、北京时间 PIT 可见性、同日状态歧义拒绝 | ST/*ST 历史类型字典、状态重建和真实公告覆盖 |
| D06 财务 | TQCenter/BaoStock/AKShare 独立来源的 financial_facts PIT 发布 | FN/各源字段字典、单位、币种、合并口径和历史修订的真实核验 |
| D07 指数/行业/板块 | 指数/行业行情与成分有效期、覆盖审计的基础实现 | 历史分类版本、成分变化和北交所/指数历史范围验收 |
| D08 股东行为 | 股东快照/户数/解禁/大宗/质押数据链路；证据绑定及显式 parent_event_id 生命周期重建 | GPJY 字段语义、计划/进展/完成/取消真实覆盖和事件关联质量 |
| D09 Qlib | CSV 导出、官方 dump_bin 包装器、输入 CSV 与输出 BIN 目录契约检查 | Windows 本机官方 Qlib CSV→BIN 端到端验证；QFQ 仍依赖公司行为历史验收 |

### 最近离线验证

- Batch CI Run [#51119677454](https://github.com/billowy-ai/AShareData/actions/runs/51119677454) 对提交 `ec3d3f8050517ac28c18b3ca7426c74394494e15`：compileall 和完整单元测试成功。
- 该 CI 的 BaoStock/AKShare live smoke 步骤为 skipped；没有真实来源调用。
- 随后增加了 shareholder lifecycle 对未知计划方向的解析容错（commit `056a8a4`），该后续提交尚待下一批 CI。
- 因此当前状态是“离线代码链路通过、真实数据验收未完成”，不能标记为所有数据域最终完成。


### D01 / D07 2026-12-23 补充

- D01 增加 `security_code_as_of`：只沿显式记录的 successor code 链解析，不从证券状态推断换码；历史名称和代码查询拒绝 datetime 冒充 date。
- D07 增加 `available_at` 与 `pit_usable`：指数成分有效区间有公告日或显式可见时间才可用于知识时点查询；仅有有效区间但缺少可见性证据的记录仍可用于 effective-date 查询，不进入 PIT-known 结果。
- `members_known_as_of` 对无时区、公告日前可见时间和未来信息进行拒绝/排除。
- Schema registry 当前版本为 1.16.0。


### D02 / D03 Loop 开发批次（2026-12-23）

- D02：停复牌事件发布 Manifest 增加机器可读的 `provider_coverage_claimed=false` 与人工审核证据模式标记，确保数据边界写入元数据而非仅输出到终端。
- D03：股票日线采集 CLI 新增 `--security-codes-file`，支持全市场证券清单按行或逗号输入、UTF-8 BOM、空行和行内注释；重复代码会被拒绝，防止重复请求及重复行情记录。
- 本批不改变 TQCenter 优先级、不调整单位假设、不将复权行情混入原始 stock_daily。真实 TQCenter Windows 采集仍待本地验证。


### D02 / D03 2026-12-23 补充验收口径

- D02：停复牌事件 Manifest 固化 `provider_coverage_claimed=false` 与人工审核证据模式；真实停复牌自动采集和历史完整性仍未通过验收。
- D03：股票日线采集支持证券清单文件输入；日线覆盖审计将具体缺失行情置于基准不确定告警之前报告，同时保留日历和停复牌基准状态。
- D03 的未复权 `stock_daily` 是事实层；TQCenter > AKShare > BaoStock 的逐字段选择仅生成 DERIVED preferred 数据，不修改源数据。
