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


## 11. 逐步开发规划与状态跟踪

本节是本项目的执行看板。每个任务必须有明确状态、交付物和验收条件；完成代码但未通过验收时，不得标记为“已完成”。

### 11.1 状态定义

| 状态 | 含义 |
|---|---|
| 未开始 | 尚未开展实现 |
| 进行中 | 正在实现或验证 |
| 阻塞 | 存在明确依赖、接口或环境问题，暂时无法推进 |
| 待验收 | 实现已提交，等待测试或数据质量验收 |
| 已完成 | 代码、测试、数据质量和文档均达到验收条件 |
| 暂缓 | 已明确决定延后，不属于当前迭代 |

状态更新要求：
- 每次开始一个任务，将其状态改为“进行中”。
- 实现完成后改为“待验收”，记录提交、测试命令和测试结果。
- 只有验收通过才改为“已完成”，并记录验收证据。
- 发生问题时改为“阻塞”，写明原因、影响和解除条件。
- 每次开发批次结束，更新本节，不只在聊天中报告进度。
- 不得将规划完成、代码存在、CI 通过或少量样本通过混为一谈；应分别记录代码状态和数据验收状态。

### 11.2 当前总体状态

| 项目 | 状态 | 说明 |
|---|---|---|
| 总体数据建设计划 | 已完成 | 本文已写入 future 分支；状态看板随批次持续回写 |
| A 阶段数据基础设施 | 已完成 | A1.1–A1.9 全部完成；Schema 1.19.0、Source 1.6.0、Quality rules 与 path-filtered CI 已生效 |
| B 阶段基础证券与行情 | 进行中 | B1.1–B1.8 代码链路完成；2026-12-27 Windows 有界实测证券、日历、股票与指数日线通过，指数单位与 F10 分页已修复；全市场/全历史覆盖与 PIT 仍未验收 |
| C 阶段公司行为与风险事件 | 进行中 | D04/D05 多源规范化、冲突隔离、CNINFO 公告与 PDF 证据链路已实现；分红、除权、公告日期有界实测通过，ST 历史字典与风险公告覆盖待验 |
| D 阶段财务与市场结构 | 进行中 | D06 三源 PIT 财务、D07 指数/行业/板块与 F10 采集、D07.3 对账已实现；BaoStock 六类季度财务、TQCenter 统计与 F10 指数成分有界实测通过；字段单位、历史分类版本与 F10 调整日期边界待验 |
| E 阶段股东与资金行为 | 进行中 | D08 股东快照/户数/解禁/大宗/中登质押链路已实现；股东人数与中登 2,241 条样本实测通过；中登统计日期不可当作公告可用时间，计划/进展/完成覆盖待验 |
| F 阶段量化衍生与性能 | 进行中 | D09 CSV/BIN、可迁移发布包（1.2.0）、覆盖审计随包、`source_lineage` 绑定与部分产物 fail-closed 恢复完成；Windows 官方 Qlib 有界端到端通过（3 证券×5 日），全市场/全历史与 QFQ 来源验收待做 |
| 全量数据质量验收 | 未开始 | 真实数据按 RT-001–RT-114 逐项回写；当前为「离线全绿 + 有界样本实测」，未证明全市场/全历史完整性 |

> 状态口径：A–F 阶段列的是工程实现与阶段性验收状态；「进行中」表示代码链路与有界样本已通过，但真实数据覆盖、PIT 可用性或字段口径仍有未决项。真实数据逐项状态以 [docs/real-data-validation-plan.md](real-data-validation-plan.md) 与 [docs/windows-live-validation.md](windows-live-validation.md) 为准。

### 11.3 逐步开发任务表

#### A 阶段：数据基础设施

| 任务 ID | 开发步骤 | 主要交付物 | 验收条件 | 状态 |
|---|---|---|---|---|
| A1.1 | 审计仓库现有目录、数据、脚本和工作流 | `docs/repository-audit.md` | 已检查 Git tree、主要脚本/文档/数据清单和 Actions；形成资产、风险及后续建议 | 已完成 |
| A1.2 | 定义并实现统一 Schema Registry 与 Arrow 契约校验 | `docs/data-schema.md`、`configs/schemas/registry.yaml`、`src/ashare_data/schema/registry.py` | YAML 唯一键解析、数据集/字段/主键/枚举校验、Arrow 映射及表契约测试通过专项 Actions | 已完成 |
| A1.3 | 建立并实现 RAW / NORMALIZED / DERIVED 目录布局契约 | `docs/storage-layout.md`、`configs/storage-layout.yaml`、`src/ashare_data/storage/layout.py` | 配置驱动目录初始化、dry-run、缺失/冲突/符号链接检查、旧 data/st 保留测试通过专项 Actions | 已完成 |
| A1.4 | 接入 Parquet + ZSTD、PyArrow、Polars | `src/ashare_data/storage/parquet.py`、单元测试、存储说明 | Linux GitHub Actions 9 项测试通过；Windows 硬链接兼容性暂不纳入本阶段验收 | 已完成 |
| A1.5 | 接入 DuckDB 并实现 Parquet 查询 | `src/ashare_data/storage/duckdb.py`、单元测试、查询说明 | 单文件/多文件及 Hive 分区 Parquet 查询通过 GitHub Actions；参数绑定和 Arrow 结果转换通过测试 | 已完成 |
| A1.6 | 建立数据源登记、manifest、版本和血缘 | source registry、Manifest API、DuckDB metadata catalog、lineage | 来源可登记；Manifest 可校验和追溯文件；版本及父子血缘可查询；专项测试通过 | 已完成 |
| A1.7 | 建立统一 Python 采集执行框架 | Collector 契约、注册表、CollectionEngine、JSONL RAW 归档、Manifest/Catalog 自动登记、结构化日志 | 有界请求、证券/日期范围检查、有限重试、run_id 幂等、失败不覆盖、专项 Actions 测试通过；真实来源适配器按 B/C/D/E 数据域逐步验收 | 已完成 |
| A1.8 | 建立数据质量规则和测试框架 | QualityValidator、quality rules、JSON 质量报告 | 覆盖 Schema、主键唯一性、空值、枚举、数值范围、日期范围、OHLC 关系；专项 Actions 通过 | 已完成（schema 1.19.0 已扩展指数调整/估值规则） |
| A1.9 | 建立轻量 CI 与手动数据任务策略 | CI 策略文档、专项测试工作流、手动采集安全门 | path-filtered 专项测试、最小依赖、无 PR/push 重复触发；手动采集需显式确认并只写 future；相关专项回归通过 | 已完成 |

#### B 阶段：基础证券与行情

| 任务 ID | 开发步骤 | 主要交付物 | 验收条件 | 状态 |
|---|---|---|---|---|
| B1.1 | 盘点 TQCenter、AKShare、BaoStock 及官方来源接口能力 | `docs/source-capability-matrix.md` | 记录候选接口、数据域、字段方向、市场范围、历史覆盖依赖、权限和已知限制；明确待实测项 | 已完成（2026-12-27 已补 Windows 实测与 F10 来源登记） |
| B1.2 | 修复并验证证券主数据采集 | security_master | 离线映射、Parquet/Manifest/Catalog 链路已实现；BaoStock 单证券 E2E 通过；AKShare 上游接口与沪深北/退市覆盖仍待验收 | 进行中：TQCenter 当前 A 股目录 5,589 条实测通过；全市场历史覆盖待验 |
| B1.3 | 建设上市/退市生命周期和名称历史 | lifecycle、name_history | 生命周期事件、名称/代码历史的基础模型和 PIT 逻辑已实现；来源历史覆盖和退市样本证据仍待核验 | 进行中：BaoStock 两只退市样本 + AKShare 沪深名单 163/214 条隔离发布 538 条事件，保留 6 项日期冲突；北交所退市与历史名称待验 |
| B1.4 | 建设沪深北交易日历 | trade_calendar | BaoStock + AKShare 新浪日历有界样本通过；历史覆盖及沪深北官方核验仍待完成 | 进行中：三源 Windows 有界样本成功；历史覆盖待验 |
| B1.5 | 盘点并实现停牌/复牌数据 | trading_status_events | 事件标准化和区间/PIT 状态基础逻辑已实现；真实历史来源与覆盖仍待验收 | 进行中：证据门禁已固化；真实历史连续性待验 |
| B1.6 | 建设股票未复权日线采集和标准化 | stock_daily Parquet | 三源适配器、RAW/NORMALIZED、Parquet/Manifest/Catalog、跨源对账已实现；BaoStock 有界真实样本通过；AKShare 在线日线暂缓；TQCenter 使用注入 fixture | 进行中：Windows 三源有界样本通过（含退市前 3 条）；东方财富限流/502 需冷却；全市场历史覆盖待验 |
| B1.7 | 建设重要指数日线 | index_daily Parquet | 指数清单、历史覆盖和样本值核验 | 进行中：四指数五日 20 条与 BaoStock 比对通过，原生成交量手/成交额万元单位已修正；全历史覆盖待验 |
| B1.8 | 完成基础行情覆盖与质量验收 | 覆盖报告、质量报告 | 已补跨源数值冲突与来源覆盖缺口识别；全市场证券/日期覆盖、交易日历缺口和真实样本质量报告仍待完成 | 进行中：有界样本质量检查通过；全市场覆盖与日历缺口报告待做 |

#### C 阶段：公司行为与风险事件

| 任务 ID | 开发步骤 | 主要交付物 | 验收条件 | 状态 |
|---|---|---|---|---|
| C1.1 | 盘点公司行为接口和字段语义 | 公司行为来源矩阵 | 分红、送转、配股等接口覆盖经样本验证 | 进行中：三源分红/除权记录有界实测返回；字段单位与公告可用时间待逐字段核验 |
| C1.2 | 建设公司行为标准化数据 | corporate_actions | 公告日、登记日、除权日等字段语义明确 | 进行中：多源规范化与冲突隔离链路已实现；真实实施状态与全历史待验 |
| C1.3 | 实现复权因子计算 | adjustment factors | 使用独立样本核对计算公式和除权日处理 | 进行中：计算与修订身份追踪已实现；独立样本核对待做 |
| C1.4 | 生成前复权、后复权、动态复权数据 | adjusted datasets | 结果可重建，未复权行情不被覆盖 | 进行中：生成链路已实现；真实公司行为样本与重算验收待做 |
| C1.5 | 盘点 TQCenter/AKShare 的 ST 与停复牌历史能力 | 事件接口验证报告 | 明确可获取范围、起始日期和缺口 | 进行中：巨潮空公告按零条处理、PDF 下载与文本提取成功；所测风险类别未返回公告 |
| C1.6 | 建设 ST/*ST 实施、撤销和类型变更事件 | security_events | 样本公告日、生效日、类型与来源核对 | 进行中：事件模型与证据绑定已实现；当前 ST 板块快照 199 条不能回填历史 |
| C1.7 | 建设退市风险及退市事件 | security_events | 生命周期日期与风险事件日期不混淆 | 进行中：上交所暂停上市日期不当作退市日期；风险事件真实覆盖待验 |
| C1.8 | 完成公司行为和风险事件验收 | 专项质量报告 | 历史事件可重建，关键样本有证据链 | 未开始 |

#### D 阶段：财务与市场结构

| 任务 ID | 开发步骤 | 主要交付物 | 验收条件 | 状态 |
|---|---|---|---|---|
| D1.1 | 盘点财务数据源及字段覆盖 | 财务来源矩阵 | 三大报表、指标、预告和快报逐字段验证 | 进行中：BaoStock 六类季度财务与 TQCenter 指定报告期实测通过；字段单位与合并口径待核 |
| D1.2 | 建设三大财务报表标准化数据 | income/balance/cashflow | 单位、报告期、证券代码和主键校验通过 | 进行中：标准化与 PIT 发布链路已实现；真实报表逐字段核验待做 |
| D1.3 | 建设财务指标、预告和快报 | financial indicators/forecasts | 指标口径、公告时间和来源可追溯 | 进行中：GP3/GP16 与市场 SC 样本成功；GP15/GP29 未返回区间序列，所测板块统计无有效序列 |
| D1.4 | 建设财务更正和 PIT 查询 | revisions、PIT views | 历史时点查询不读取未来公告或后续更正 | 进行中：PIT 逻辑已实现；公告日可用时间与未来数据泄漏待真实样本验收 |
| D1.5 | 建设重要指数主表和历史成分 | index_master、index_constituent_snapshots、对账与覆盖率报告 | 快照来源对账、跨日期变化报告、时间语义和历史样本核验；不得由快照推断生效区间 | 进行中：F10 沪深300 当前 300/调整 98、上证50 当前 50/调整 28、中证500 当前 500（调整分页重复被拒）；历史有效区间与完整性待验 |
| D1.6 | 建设行业分类、行业指数行情 | industry_master、industry_daily | 分类标准/版本明确，指数历史覆盖可查 | 进行中：BaoStock 按证券和日期查询行业成功（600000.SH 2010/2025）；历史分类版本待验 |
| D1.7 | 建设行业历史成分 | industry_members | 调入调出及生效时间有样本证据 | 进行中：快照归一化与 PIT 模型已实现；真实历史生效区间证据待验 |
| D1.8 | 建设通达信概念/板块及历史成分（可得范围内） | sector datasets | 明确区分行业、概念、风格和自定义板块 | 进行中：TQCenter 普通目录 587/扩展 374、ST 199、云计算 204、600000.SH 所属 30 条实测；成分接口无 date 参数，历史成员待验 |
| D1.9 | 完成财务和市场结构数据验收 | 专项质量报告 | PIT、覆盖率、时间语义和历史成分验证通过 | 未开始 |

#### E 阶段：股东与资金行为

| 任务 ID | 开发步骤 | 主要交付物 | 验收条件 | 状态 |
|---|---|---|---|---|
| E1.1 | 盘点 TQCenter F10、AKShare、公告接口 | 股东数据源矩阵 | 每类数据接口、历史范围和字段经样本实测 | 进行中：股东人数与中登 2,241 条样本实测通过；东方财富部分请求限流/502 |
| E1.2 | 建设股东增减持公告和计划 | announcements、plans | 计划与实际交易明确区分 | 进行中：计划公告规范化链路已实现；真实覆盖待验 |
| E1.3 | 建设增减持进展和实际执行事件 | shareholding_events | 方向、数量、价格、日期和股东身份可核验 | 进行中：事件关联与状态重建链路已实现；真实进展/完成样本待验 |
| E1.4 | 建设股东人数和前十大股东快照 | shareholder_snapshots | 报告期、公告日期和持股口径明确 | 进行中：AKShare 股东人数接口实测成功；报告期/披露日口径待核 |
| E1.5 | 建设股权质押数据 | share_pledges | 质押、解除质押、变更记录可追溯 | 进行中：中登导出表头兼容、920 映射与 2,241 条解析通过；统计日期非公告可用时间，明细/解除事件待验 |
| E1.6 | 建设限售解禁数据 | share_unlocks | 解禁日期、数量、占比有样本核验 | 进行中：RAW 链路已实现；真实样本与单位待验 |
| E1.7 | 建设大宗交易数据 | block_trades | 日期、价格、数量和金额单位核验 | 进行中：RAW 链路已实现；真实样本与单位待验 |
| E1.8 | 完成股东行为数据验收 | 专项质量报告 | 计划/进展/完成状态区分，公告证据可追溯 | 未开始 |

#### F 阶段：量化衍生与性能

| 任务 ID | 开发步骤 | 主要交付物 | 验收条件 | 状态 |
|---|---|---|---|---|
| F1.1 | 建立复权行情版本和增量重算机制 | adjusted pipeline | 公司行为修订后可定位并重算受影响区间 | 未开始：依赖公司行为真实历史验收 |
| F1.2 | 建设 Alpha158 数据导出与校验 | Alpha158 dataset | 与参考实现抽样对齐，处理缺失和停牌规则明确 | 未开始 |
| F1.3 | 评估并建设 Alpha191 | Alpha191 dataset | 公式、依赖字段和结果有测试 | 未开始 |
| F1.4 | 建设财务、股东、行业和风险因子 | factor datasets | PIT、去极值、标准化和缺失规则明确 | 未开始：依赖上游 PIT 验收 |
| F1.5 | 建设行业轮动研究数据集 | industry rotation dataset | 可基于行业指数独立复现轮动指标 | 未开始 |
| F1.6 | 建设 Qlib CSV 导出 | Qlib CSV | 字段、频率、复权口径和证券范围核验 | 进行中：CSV 导出、阶段产物哈希绑定已实现；Windows 真实数据导出待验 |
| F1.7 | 建设 Qlib BIN 转换与读取验证 | Qlib BIN | 本地 Qlib 可读取，关键数值与源数据一致 | 进行中：BIN 转换、DataProvider 读回、可迁移发布包 1.2.0、覆盖审计随包与 `source_lineage` 绑定完成；Windows 官方 Qlib 有界端到端通过（3 证券×5 日、21 个 feature BIN、15×7 字段读回全对齐），全市场与 QFQ 待验 |
| F1.8 | 建立 DuckDB / Polars / ClickHouse 基准测试 | benchmark report | 同机、同数据、冷/热缓存和资源指标可复现 | 未开始 |
| F1.9 | 建立 AShare Python 数据接口契约和 E2E | API contract、E2E report | AShare 可读取行情、事件、公司行为和 PIT 数据 | 未开始 |


#### D07.3 指数成分快照跨源对账与覆盖率分析（2026-12-19）

- **代码状态**：已完成；统一批次 CI（Run #2）通过。仅执行代码编译与自动化测试，未触发真实数据采集。
- 新增 `index_constituent_reconciliation.py`：按 `(index_code, snapshot_date)` 对齐来源快照，输出来源缺失、成分数量、并集/交集、来源间成员差异和覆盖率明细。
- 同一来源存在多个日期快照时，计算成员新增、剔除、变化比例，并按可配置阈值标记大幅变化；该标记是审查提示，不自动判定数据错误。
- 权重只在来源明确声明相同、非 `provider_native` 单位时跨源比较。当前各适配器仍保留来源原生权重，不进行跨源权重数值比较或单位猜测。
- `source_update_date` 作为来源更新信息单独展示，不作为成分生效日期；`snapshot_date` 也不推断为有效日期，不生成历史有效区间。
- 新增 `scripts/reconcile_index_constituent_snapshots.py`，支持多份标准化 Parquet 输入、JSON 报告输出及可选 DERIVED Manifest/DuckDB 血缘登记。
- 补齐 Schema Registry 中 `index_constituent_snapshots` 数据集定义及快照日期/权重质量规则；此前采集发布脚本引用该数据集但 Registry 缺少定义，已在本阶段修复。
- 补充沪深北证券代码归一化：裸代码 4/8 开头归入 BJ，并增加测试。
- 新增离线测试覆盖匹配、成员差异、来源日期覆盖缺口、跨快照增删、异常变化阈值、权重单位隔离、重复/空数据及更新日期语义。
- **仍未完成的真实数据验收**：BaoStock 仅支持当前适配器明确列出的指数；AKShare 仍为当前快照接口，不能回填历史；TQCenter 需 Windows 原生环境实测。当前覆盖率只描述输入 Parquet 实际包含的来源/指数/日期，不代表全市场或全历史完整。

### 11.4 每次开发后的状态记录模板

每个任务完成一个开发批次后，更新对应任务行，并在下方追加记录：

| 日期 | 任务 ID | 本次变更 | Commit | 测试/验收证据 | 结果与遗留问题 |
|---|---|---|---|---|---|
| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |

记录规则：
- 日期使用实际执行日期。
- Commit 填实际提交 SHA；未提交时写“未提交”。
- 测试证据填写实际运行的命令、测试名称或报告路径，不得写计划执行的测试。
- 如果只完成部分子项，保持任务未完成并拆分后续任务，不得提前勾选。
- 涉及 GitHub Actions 时，记录 workflow 名称、运行链接和结果；未触发则写“未触发”。
- 每次状态更新应与代码变更在同一开发分支提交，避免文档状态落后于代码。

### 11.5 当前首个执行批次

首批只执行 A1.1（仓库基线审计），不启动全市场采集，不触发耗时 workflow。审计完成后，根据现有实现调整 A1.2–A1.9 的任务拆分，再开始基础设施开发。


### 11.6 A1.1 实际执行记录（2026-12-18）

- **任务**：A1.1 仓库基线审计
- **状态**：已完成
- **审计报告**：[`docs/repository-audit.md`](repository-audit.md)
- **Commit**：`9f2dcf7f31ae8f0b4ef69b2b9f758650a396343f`
- **检查范围**：future 分支 Git tree、采集脚本、校验脚本、D3 输入脚本、工作流、依赖、数据 manifest/quality report、既有路线图、分支及近期 Actions 运行。
- **主要发现**：
  1. 仓库已有 ST 日状态归档（50,761 行、10 只证券）、BaoStock 证券基础资料（manifest 记录 5,568 条）、退市原始资料和初版生命周期采集器。
  2. 尚无 Parquet、DuckDB、Polars、PyArrow 数据底座、统一 Schema/registry/manifest 框架和自动化测试套件。
  3. lifecycle validator 与旧 daily ST 数据共用 quality_report 路径，存在报告覆盖和 D3 误读风险。
  4. 当前采集 workflow checkout/push 到 main，与 future 开发分支策略不匹配；修正前不得从 future 触发。
  5. AKShare 退市原始资料尚未与主表标准化融合；BaoStock 字段映射、交易所覆盖和生命周期日期语义需后续实证核验。
- **测试证据**：本任务为只读仓库审计；未运行 Python 测试、未访问外部数据源、未触发 GitHub Actions、未改动历史数据。
- **下一步**：A1.2 统一数据 Schema、命名、主键、日期/时区及金额/数量单位规范。


### 11.7 A1.2 实际执行记录（2026-12-18）

- **任务**：统一数据 Schema、数据字典和字段命名规范
- **状态**：待验收
- **交付物**：`docs/data-schema.md`、`configs/schemas/registry.yaml`。采用仓库已有 registry 作为唯一机器可读契约，避免重复维护两份 schema registry。
- **内容**：统一 RAW/NORMALIZED/DERIVED 语义、snake_case、SH/SZ/BJ 证券代码、交易所和证券类型、日期/时间戳/PIT 语义、价格/数量/金额/比例单位、主键去重与版本修订；覆盖证券主表、生命周期、交易日历、行情、公司行为、风险事件、财务、行业成分和股东事件。
- **未执行**：未运行 YAML parser、Arrow Schema 映射或契约测试；未迁移旧 CSV、未采集数据、未触发 Actions。
- **后续验收**：A1.4/A1.8 实现 YAML 解析、Arrow 类型映射和自动化契约测试。

### 11.8 A1.3 实际执行记录（2026-12-18）

- **任务**：目录、分区和文件命名规范
- **状态**：待验收
- **交付物**：`docs/storage-layout.md`。
- **内容**：定义 RAW/NORMALIZED/DERIVED 目录树、采集批次路径、Parquet 文件命名、核心数据集分区建议、manifest/quality report 路径、增量写入、compact、版本发布和回滚规则。
- **关键约束**：禁止按单只证券分区；现有 `data/st/` 历史归档不移动、不覆盖；RAW 批次不可覆盖；标准化数据校验通过后才发布。
- **未执行**：未创建物理数据目录、未迁移历史 CSV、未写入 Parquet、未实现目录自动检查、未触发 Actions。


### 11.9 A1.4 实际执行记录（2026-12-18）

- **状态**：阻塞（实现已提交，运行验收受环境阻塞）。
- **代码**：`src/ashare_data/storage/parquet.py`，提供 PyArrow Table/RecordBatch 写入、读取、Polars LazyFrame 扫描、Arrow Schema 校验和 Parquet 元数据读取。
- **写入策略**：默认 ZSTD；默认不覆盖已存在文件；临时文件写完后原子发布；仅显式 `overwrite=True` 才替换目标。
- **测试**：新增 `tests/unit/test_parquet_storage.py`，覆盖读写往返、默认禁止覆盖、显式覆盖、Schema 不匹配和 Polars Lazy scan。
- **依赖**：`requirements.txt` 增加 PyArrow、Polars；新增 `requirements-dev.txt` 引入 pytest。
- **说明**：`docs/parquet-storage.md` 记录 API 和 Windows/Linux 测试命令。
- **验证状态**：本轮尝试在执行环境安装 PyArrow/Polars，但环境无法解析外网域名，pip 下载失败；当前运行环境也未预装这两个依赖，pytest 用例无法启动。GitHub 仓库无法从该执行容器 clone（同样 DNS 失败）。因此没有实际执行 Parquet 测试，A1.4 状态调整为阻塞，不宣称测试通过。
- **解除条件**：在具备 PyArrow/Polars 依赖的 Windows 本机或可访问包源的 CI 环境执行 `python -m pip install -r requirements-dev.txt` 和 `PYTHONPATH=src python -m pytest tests/unit/test_parquet_storage.py -q`；全部通过后更新为待验收，再完成代码审查后标记已完成。
- **未执行**：未运行采集、未改动历史数据、未触发 GitHub Actions。

### 11.10 A1.4 验证尝试记录（2026-12-18）

- **用户授权**：用户同意对 A1.4 进行验证，并要求验证完成后同步修改任务状态。
- **执行尝试**：
  1. 检查当前运行环境：pytest 已安装；PyArrow、Polars 未安装。
  2. 尝试通过 pip 安装 PyArrow 和 Polars：失败，执行环境 DNS 无法解析包源域名。
  3. 尝试浅克隆 GitHub `future` 分支到测试容器：失败，容器无法解析 github.com。
  4. 检查仓库 workflow：当前唯一 workflow 是生命周期数据采集，使用 `workflow_dispatch`，checkout `main` 并运行数据采集后写回 `main`；它不是代码测试 workflow，因此本次不调用，避免触发无关采集并污染稳定分支。
- **结果**：未执行 A1.4 pytest；没有测试通过/失败的测试断言结果。A1.4 由“进行中”调整为“阻塞”，阻塞原因是执行环境缺少依赖且网络不可达。
- **解除方式**：在用户本机或可安装依赖的 CI runner 执行文档中的安装和 pytest 命令；获得真实测试结果后再更新状态。
- **工作流**：本次没有触发 GitHub Actions。


### 11.11 A1.4 静态代码复核与修订（2026-12-18）

- **任务**：A1.4 Parquet 存储模块静态复核
- **状态**：阻塞；尚未执行依赖环境中的自动化测试。
- **复核发现与修订**：
  1. `read_parquet(columns=[])` 原先因真假值判断被错误转换为读取全部列；已改为仅在 `columns is None` 时读取全部列，显式空序列按 PyArrow 行为处理。
  2. 补充 RecordBatch 输入、非法输入、指定列和空列选择测试；测试用例从 5 项扩展为 9 项。
  3. 明确 no-overwrite 发布依赖目标文件系统支持硬链接；不支持时明确失败，不采用存在竞态的非原子降级。
  4. 同步存储说明和路线图状态，修正 11.9 与总体任务表的状态冲突。
- **本次提交**：
  - 代码：`c239e4cc999be351ae261e0584b8e2640e380889`
  - 测试：`096d7069d4557407971f929152d68fd66e88eb15`
  - 文档：`6d04a2f6d3ed4086bb408f8b53e82281e22e417b`
  - 路线图：本次更新提交后补录实际 SHA。
- **测试证据**：未运行。当前执行环境仍缺 PyArrow/Polars，且无法访问外部包源；新增测试仅完成静态检查，不能记录为通过。
- **解除条件**：在可安装依赖的 Windows/Linux 环境执行文档命令，确认 9 项测试全部通过；若空列选择测试与当前 PyArrow 版本行为不一致，按实际 API 行为修订契约和测试后重跑。
- **工作流**：未触发 GitHub Actions。


### 11.12 A1.4 验收结论与 A1.5 开发记录（2026-12-18）

#### A1.4 Parquet 存储

- **最终状态**：已完成（本阶段验收范围为 Linux GitHub-hosted runner）。
- **测试证据**：GitHub Actions run [50118148258](https://github.com/billowy-ai/AShareData/actions/runs/50118148258)，9 项单元测试全部通过（9 passed）。
- **平台范围**：按用户决定，不增加 Windows runner。Windows 本机硬链接发布兼容性暂不验证，保留为已知限制；不以非原子降级替代硬链接。
- **后续工作**：Schema Registry YAML 解析、Arrow 类型映射与契约校验纳入 A1.8，不阻塞 A1.5。

#### A1.5 DuckDB Catalog（首轮实现）

- **状态**：已完成；修复后 GitHub Actions 专项测试 6/6 通过。
- **代码**：`src/ashare_data/storage/duckdb.py`，新增 `DuckDBCatalog`，支持文件/内存数据库、Parquet 文件或文件列表注册为 SQL View、Hive 分区、按列名合并、参数化查询、Arrow Table 返回和上下文管理。
- **依赖**：`requirements.txt` 增加 `duckdb>=1.2.0`。
- **测试**：`tests/unit/test_duckdb_catalog.py`，覆盖 Parquet 查询、多 Hive 分区文件、参数绑定、非法 View 名称、空路径和关闭后的访问。
- **文档**：`docs/duckdb-catalog.md`。
- **CI**：新增 `.github/workflows/test-duckdb-catalog.yml`，只运行 DuckDB 专项测试并上传 JUnit XML；Parquet workflow 触发范围已收窄，避免未来 DuckDB 代码改动重复运行 Parquet 测试。
- **边界**：Parquet 仍是权威数据文件；DuckDB 只查询 Parquet，不复制行情。数据源登记、manifest、版本与 lineage 留给 A1.6。
- **验收证据**：修复后的 GitHub Actions run [50119537360](https://github.com/billowy-ai/AShareData/actions/runs/50119537360)，`6 passed, 3 warnings in 0.86s`。测试运行时 DuckDB 版本为 2.0.1。


### 11.13 A1.5 首轮 CI 问题与兼容性修复（2026-12-18）

- **首轮 Actions**：[run 50119373554](https://github.com/billowy-ai/AShareData/actions/runs/50119373554)。
- **结果**：3 项通过、3 项失败。失败均发生在 SQL 查询结果转换阶段，原因是 runner 安装 DuckDB 2.0.1 后，`DuckDBPyConnection` 不再提供旧代码调用的 `fetch_arrow_table()` 方法。
- **修复**：`DuckDBCatalog.query()` 优先调用新接口 `to_arrow_table()`，并回退兼容旧接口 `fetch_arrow_table()`。
- **当前状态**：修复已提交，等待下一轮 A1.5 专项 Actions 验证；未标记完成。


### 11.14 A1.5 DuckDB Catalog 验收完成（2026-12-18）

- **最终状态**：已完成。
- **修复提交**：`de980ca005eb04efd99881cfa164b4738b7a3753`，兼容 DuckDB 2.x 的 `to_arrow_table()` 与旧版本 `fetch_arrow_table()`。
- **GitHub Actions**：[A1.5 DuckDB catalog tests #50119537360](https://github.com/billowy-ai/AShareData/actions/runs/50119537360)。
- **结果**：6 项测试全部通过，`6 passed, 3 warnings in 0.86s`；运行环境 Python 3.11.18、DuckDB 2.0.1、PyArrow 26.0.1、Polars 2.2.0。
- **覆盖范围**：单文件 Parquet 查询、多文件 Hive 分区查询、参数绑定、非法 View 名称、空路径拒绝、关闭连接后的访问保护。
- **限制**：尚未进行真实全市场数据查询、并发压力和性能基准；这些不属于 A1.5 单元测试范围，性能基准留到 F1.8。
- **下一步**：A1.6 数据源登记、manifest、数据版本和 lineage。


### 11.15 A1.2 / A1.3 自动化契约补齐（2026-12-18）

#### A1.2 Schema Registry

- **状态**：已完成。
- **实现**：重复 YAML key 检测；Registry 根节点、数据集名称/layer、字段名称/类型/nullability、枚举、主键存在性/唯一性/非空约束校验；Arrow Schema 映射保留逻辑类型、单位、枚举和 Registry 版本元数据；表校验覆盖字段、类型、非空和枚举值。
- **类型约定**：`decimal` 映射为 decimal128(38,10)；`decimal_or_float64` 的 Arrow canonical type 为 float64；`decimal_or_int64` 的 canonical type 为 int64。源数据转换前仍须按数据集约定处理，不表示允许同一 Parquet 列混合物理类型。
- **测试**：覆盖 Registry 正常解析、核心数据集、类型/单位元数据、非法枚举、重复 YAML key、非法主键/类型、空值和未知数据集。
- **验收**：GitHub Actions [run 50121295103](https://github.com/billowy-ai/AShareData/actions/runs/50121295103) 全部通过，`25 passed in 0.90s`。

#### A1.3 Storage Layout

- **状态**：已完成。
- **实现**：新增 `configs/storage-layout.yaml` 作为目录契约唯一机器可读来源；支持配置加载、dry-run、幂等创建、缺失目录报告、文件/目录冲突和符号链接拒绝。
- **兼容性**：不扫描并拒绝无关目录；旧 `data/st/` 保留，不迁移、不覆盖；不在本任务中检查数据分区文件或 manifest/catalog 一致性，后者归 A1.6/A1.8。
- **测试**：覆盖配置读取、dry-run 无写入、创建、幂等、旧 ST 文件保留、路径穿越、重复路径、文件冲突和符号链接。
- **验收**：GitHub Actions run [50121649170](https://github.com/billowy-ai/AShareData/actions/runs/50121649170) 全部通过；25 项测试通过（25 passed）。


- **最终提交**：`b8095a221235a749a4f90d70e1c3ed427abd869c`（路径校验修复）；前序实现提交 `528267f1df8de7c47d0aa121ca49c67ed1f9c5a2`。
- **专项工作流**：`A1.2-A1.3 schema and layout tests`；最终通过运行 [50121295103](https://github.com/billowy-ai/AShareData/actions/runs/50121295103)，25/25 测试通过。
- **回归检查**：存储包导出调整曾导致 DuckDB 专项测试失败，已修复；后续 DuckDB Actions [run 50121111326](https://github.com/billowy-ai/AShareData/actions/runs/50121111326) 成功。
- **平台范围**：Linux GitHub-hosted runner，Python 3.11.18、PyYAML 6.0.5、PyArrow 26.0.1；Windows 本地路径/符号链接行为未纳入本轮验证。


### 11.16 A1.6 数据源登记、Manifest 与血缘（2026-12-18）

- **任务状态**：已完成；代码、文档和专项 GitHub Actions 验收均通过。
- **新增来源配置**：configs/sources/registry.yaml，登记 TQCenter、AKShare、BaoStock、巨潮资讯及沪深北交易所。configured/unverified 状态不代表接口已实测；不登记 Tushare。
- **来源 Registry**：src/ashare_data/metadata/source_registry.py，校验来源 ID、类型、状态、优先级、数据域、重复 ID 和重复 YAML key。
- **Manifest**：src/ashare_data/metadata/manifest.py，提供文件 SHA-256、大小/行数/Schema fingerprint、数据集版本、来源、UTC 采集时间、代码和 Schema 版本、日期范围、父 Manifest、参数及质量状态；Manifest ID 使用规范化 payload SHA-256；文件路径限制为根目录内相对路径；数据集名和来源 ID 执行安全标识符校验；序列化读回会校验内容哈希。
- **DuckDB Catalog**：src/ashare_data/metadata/catalog.py，新增 data_sources、datasets、manifests、manifest_files、manifest_lineage 元数据表；支持来源登记、Manifest 事务登记、文件记录、父版本约束和血缘查询。行情文件仍由 Parquet 保存，DuckDB 不复制行情数据。
- **测试**：新增 tests/unit/test_metadata_registry.py、tests/unit/test_dataset_manifest.py、tests/unit/test_metadata_catalog.py。
- **文档**：docs/metadata-catalog.md。
- **专项工作流**：.github/workflows/test-metadata-catalog.yml，只执行 A1.6 三个测试文件；不把路线图文件加入触发路径，不运行全量 CI 或数据采集。
- **测试证据**：GitHub Actions 最终验收 [run 50123631374](https://github.com/billowy-ai/AShareData/actions/runs/50123631374) 成功，21 passed in 0.26s。测试环境 Python 3.11.18、DuckDB 2.0.1、PyArrow 26.0.1、PyYAML 6.0.5。首轮测试发现并修复了 Manifest 根目录测试夹具错误及 DuckDB UPSERT 时间表达式兼容问题；后续增加数据集名路径穿越防护和非法标识符测试，最终 21 项全部通过。
- **限制**：Windows 硬链接行为不在本轮验证；Manifest 与 Schema Registry 的实际 Parquet 契约联动、采集器自动登记和质量规则集成分别留给 A1.8、A1.7。来源配置的 configured/unverified 仅表示登记状态，不代表 TQCenter、AKShare 或公告接口已经完成数据覆盖验证。


### 11.17 A1.7 统一采集执行框架（2026-12-18）

- **任务状态**：已完成（框架层验收）；真实数据源适配器不包含在本次完成范围内。
- **Collector 契约**：`src/ashare_data/collection/protocol.py` 提供 `BaseCollector`、`CollectionRequest` 和 `CollectorRegistry`，按 source_id + dataset_name 唯一注册。
- **执行引擎**：`src/ashare_data/collection/engine.py` 提供 `CollectionEngine`，负责来源配置校验、请求范围约束、运行目录隔离、RAW JSONL 原始归档、有限重试、Manifest 生成和 DuckDB Catalog 登记。
- **幂等与安全**：run_id 作为幂等键并绑定请求指纹；同一请求重复运行复用已有结果；不同请求不得复用 run_id；请求描述与 RAW 文件原子发布；孤立 RAW 文件拒绝自动接管；采集记录超出请求证券/日期范围时拒绝发布。
- **可观测性**：记录 collection_started、collection_retry、collection_reused、collection_completed、collection_failed 结构化日志事件。
- **数据格式**：RAW 使用 JSONL，保留源字段；日期/时间使用 ISO 8601，Decimal 使用字符串；原始数据不直接写入 NORMALIZED Parquet。
- **测试**：`tests/unit/test_collection_engine.py` 使用 FakeCollector，覆盖原始归档、Manifest/Catalog 登记、幂等、请求冲突、有限重试、错误不重试、证券/日期边界、孤立文件拒绝、日志和请求类型校验。
- **专项工作流**：`.github/workflows/test-collection-framework.yml` 只安装 pytest、DuckDB、PyYAML 并运行 A1.7 专项测试，不安装全部采集运行时依赖、不调用外部数据源。
- **验收证据**：GitHub Actions [run 50125305154](https://github.com/billowy-ai/AShareData/actions/runs/50125305154) 成功，`11 passed in 0.67s`。
- **文档**：`docs/collection-framework.md`。
- **明确未完成**：TQCenter/AKShare/巨潮资讯/交易所真实 Collector、速率限制、并发任务队列、断点续采、PDF 原件归档和 NORMALIZED 标准化转换。真实来源能力必须在对应数据域通过小样本和有界采集验收，不能以 FakeCollector 测试替代。


### 11.18 A1.8 数据质量规则与校验框架（开发中，2026-12-18）

- **任务状态**：已完成（质量框架单元验收）；全市场和跨数据域质量验收仍需后续执行。
- **实现**：`src/ashare_data/quality/validator.py` 提供 Arrow Table / Parquet 校验、逐项 QualityCheck 和 QualityReport；报告写入采用临时文件和硬链接原子发布，禁止不同内容覆盖同一 dataset/run_id。
- **规则配置**：新增 `configs/quality/rules.yaml`，目前为 stock_daily、index_daily、trade_calendar、security_master 配置非空、日期、数值范围和 OHLC 规则。
- **Schema 集成**：复用唯一 `configs/schemas/registry.yaml`，不重复定义字段、类型、主键和枚举。
- **检查范围**：Schema/Arrow 类型/非空/枚举、主键唯一性、非空数据集、数值上下界、指定日期范围、OHLC 高低价及开收盘价关系；错误物理类型不会使质量校验器意外崩溃。
- **测试**：新增 `tests/unit/test_quality_validator.py`，覆盖正常行情、主键重复、数值异常、OHLC 错误、日期越界、空数据集、Parquet 读取、报告不可覆盖和物理类型错误。
- **目录**：`configs/storage-layout.yaml` 增加 `configs/quality`。
- **文档/CI**：`docs/quality-validation.md`；新增 `.github/workflows/test-quality-validator.yml`，只安装 pytest、PyArrow、PyYAML 并运行 A1.8 专项测试。
- **验收证据**：GitHub Actions [run 50125916489](https://github.com/billowy-ai/AShareData/actions/runs/50125916489) 成功，`8 passed in 0.81s`。
- **未完成范围**：跨交易日历缺失检测、跨源行情偏差、覆盖率基线、公司行为/复权一致性、PIT 泄漏、事件证据完整性，以及全市场真实数据质量验收。


### 11.19 A1.8 数据质量规则与校验框架验收（2026-12-18）

- **任务状态**：已完成（框架和单元测试验收，不代表真实数据质量验收）。
- **实现**：`src/ashare_data/quality/validator.py` 提供 Arrow Table / Parquet 数据质量校验、逐项检查结果、完整违规计数和有界样本；质量报告 JSON 采用不可覆盖的原子发布。
- **Schema 契约**：复用 `configs/schemas/registry.yaml`，检查字段、Arrow 类型、非空约束、枚举和主键唯一性。
- **业务规则**：`configs/quality/rules.yaml` 初始覆盖 stock_daily、index_daily、trade_calendar、security_master；行情检查非负范围、日期请求区间和 OHLC 关系。
- **测试**：`tests/unit/test_quality_validator.py` 共 8 项，覆盖通过样本、重复主键、数值异常、OHLC 关系、日期越界、空数据集、Parquet 读取、报告不可覆盖及错误物理类型。
- **专项 Actions**：[run 50125916489](https://github.com/billowy-ai/AShareData/actions/runs/50125916489)，成功，`8 passed in 0.81s`。
- **工作流**：`.github/workflows/test-quality-validator.yml` 只安装 pytest、PyArrow、PyYAML 并执行专项测试；未运行全量 CI、未采集真实数据。
- **文档**：`docs/quality-validation.md`；目录契约已加入 `configs/quality`。
- **未完成范围**：真实全市场数据验收、跨交易日历缺失检测、跨源偏差、历史覆盖率基线、公司行为/复权一致性、PIT 泄漏和事件证据完整性。上述内容在对应数据域有真实数据后逐步补齐。


### 11.20 A1.9 CI 与手动数据任务策略（开发中，2026-12-18）

- **任务状态**：已完成；策略文档、专项工作流优化和手动采集安全门已提交，相关专项回归通过。
- **CI 策略**：新增 `docs/ci-and-data-task-policy.md`，明确 future 开发分支、main 稳定分支、专项 path filters、只读测试权限、最小依赖、文档变更不触发测试和不配置 PR + push 双重触发。
- **专项依赖优化**：A1.2/A1.3、A1.4、A1.5、A1.6 工作流改为只安装各自测试所需依赖；A1.7/A1.8 已采用最小依赖。
- **文档触发优化**：专项测试 workflow 不再监听 docs 文件路径；单纯文档和路线图更新不触发测试。
- **生命周期采集工作流安全修订**：`.github/workflows/collect-st-data.yml` 仍为手动触发；新增默认 false 的 `confirm_collection` 输入；运行时 checkout future 并只向 future 推送，不再从该分支版本写 main；增加 staged diff 检查。
- **数据采集边界**：本次没有触发任何数据采集。旧生命周期脚本仍直接写入 `data/st/`，尚未迁移到 A1.7 CollectionEngine。
- **验收**：专项回归结果如下，全部成功：A1.2/A1.3 [run 50126607118](https://github.com/billowy-ai/AShareData/actions/runs/50126607118)，25 passed；A1.4 [run 50126655943](https://github.com/billowy-ai/AShareData/actions/runs/50126655943)，10 passed；A1.5 [run 50126607320](https://github.com/billowy-ai/AShareData/actions/runs/50126607320)，6 passed；A1.6 [run 50126263308](https://github.com/billowy-ai/AShareData/actions/runs/50126263308)，21 passed；A1.7 [run 50126287993](https://github.com/billowy-ai/AShareData/actions/runs/50126287993)，11 passed；A1.8 [run 50126303319](https://github.com/billowy-ai/AShareData/actions/runs/50126303319)，8 passed。


### 11.21 A1.9 CI 与手动数据任务策略验收（2026-12-18）

- **任务状态**：已完成。
- **策略文档**：`docs/ci-and-data-task-policy.md`，明确 future/main 分支约定、path-filtered 专项测试、无 PR + push 双触发、文档不触发代码测试、最小依赖、只读权限和手动全量任务原则。
- **专项工作流**：A1.2–A1.8 测试 workflow 已统一采用仅 future push + workflow_dispatch；去除 docs 路径触发；根据模块安装最小测试依赖。
- **回归中发现的问题**：依赖精简后，A1.2/A1.4/A1.5 首轮发现 `storage/__init__.py` eager import 导致非目标后端依赖被强制加载；已改为惰性导出，按需加载 DuckDB、Parquet 或目录模块。修复后对应专项测试全部通过。
- **惰性依赖修复**：将 `src/ashare_data/storage/__init__.py` 改为惰性导出，避免仅导入目录/Parquet/DuckDB 单个子模块时强制安装所有存储后端；修复后 A1.2/A1.3、A1.4、A1.5 专项回归通过。
- **最终专项回归**：
  - A1.2/A1.3：run [50126607118](https://github.com/billowy-ai/AShareData/actions/runs/50126607118)，25 passed。
  - A1.4：run [50126655943](https://github.com/billowy-ai/AShareData/actions/runs/50126655943)，10 passed。
  - A1.5：run [50126607320](https://github.com/billowy-ai/AShareData/actions/runs/50126607320)，6 passed。
  - A1.6：run [50126263308](https://github.com/billowy-ai/AShareData/actions/runs/50126263308)，21 passed。
  - A1.7：run [50126287993](https://github.com/billowy-ai/AShareData/actions/runs/50126287993)，11 passed。
  - A1.8：run [50126303319](https://github.com/billowy-ai/AShareData/actions/runs/50126303319)，8 passed。
- **手动采集安全门**：`.github/workflows/collect-st-data.yml` 版本新增默认 false 的显式确认输入；运行时 checkout/push future；增加 staged diff 检查。本轮未运行采集任务。
- **重要操作提示**：手动运行生命周期采集 workflow 时，必须在 GitHub Actions 页面选择 `future` 分支并勾选 `confirm_collection`；不要从 main 分支运行旧版本。
- **边界**：CI 策略验收不等于真实数据采集验收；旧生命周期脚本尚未迁移到 A1.7 CollectorEngine，真实来源适配和数据覆盖仍在 B/C/D/E 阶段完成。


### 11.22 B1.1 数据源接口能力盘点（2026-12-18）

- **任务状态**：已完成（公开文档能力盘点）；实际接口连通性、字段和历史覆盖实测留给 B1.2 及各数据域有界验证。
- **文档**：`docs/source-capability-matrix.md`。
- **来源范围**：TQCenter、AKShare、BaoStock、巨潮资讯、上交所、深交所、北交所。
- **TQCenter 已盘点接口**：`get_market_data`、`get_stock_info`、`get_stock_list`、`get_trading_dates`、`get_sector_list`、`get_stock_list_in_sector`、`get_relation`、`get_divid_factors`、`get_financial_data`、`get_zdt_data`、`get_gb_info`、`get_exday_data`。
- **AKShare 已盘点候选接口**：当前股票历史行情接口 `stock_zh_a_hist_em`、证券列表/快照、退市资料、分红、三大报表、股东人数/增减持/质押/解禁和行业板块接口。
- **关键发现**：
  1. TQCenter 本地模式历史覆盖依赖 Windows 客户端盘后已下载数据；分钟线受 Level2 限制。
  2. TQCenter 文档的成交量单位表述存在“手”和“最小交易单位（股票为股）”差异；成交额明确为万元，必须在 B1.2/B1.6 用样本确认后转换为 CNY。
  3. TQCenter `get_trading_dates` 文档注明市场参数暂固定 SH，不能直接假设已覆盖 SZ/BJ。
  4. TQCenter `get_stock_list_in_sector` 不支持系统“全部A股/沪深A股”板块，不能把它当成全市场证券清单。
  5. AKShare 1.20.41–1.20.54 有大量接口重命名，旧 `stock_zh_a_hist` 更名为 `stock_zh_a_hist_em`；适配器必须检查当前安装版本和接口名。
  6. BaoStock 只作为交叉核验来源，不以其证券列表或退市记录单独证明全市场完整。
- **参考依据**：通达信官方 TQ 文档和版本更新说明；AKShare 官方仓库及接口迁移说明；BaoStock Python API 文档。链接均记录在能力矩阵文档中。
- **未执行**：未调用任何真实数据接口，未采集数据，未将来源 Registry 状态改为 validated，未触发采集 workflow。
- **下一步**：B1.2 先做沪深北证券列表有界样本；比较 TQCenter 与 AKShare 的证券代码、名称、上市状态及退市覆盖，再决定主表字段映射。

### B1.2 证券主数据适配（2026-12-18）

- 状态：进行中。已提交离线代码映射与单元测试，尚未完成真实来源验收。
- `src/ashare_data/security_master.py`：显式交易所代码校验、日期转换、统一主表字段、AKShare 有界内存样本映射及 TQCenter 离线记录映射。未知日期与状态保留空值/unknown。
- `tests/unit/test_security_master.py` 和专项 workflow：仅离线测试，不调用外部数据源。Actions 结果待确认。
- 边界：GitHub 只运行代码测试，不执行批量采集；TQCenter 不连接客户端。AKShare 仅在接口支持请求端限制时才允许少量样本验证；全量列表接口不在 CI 调用。
- 待完成：核对真实来源字段、接入 CollectorEngine 和 Parquet/Manifest/质量校验、验证沪深北及退市样本。当前映射函数不代表真实接口已验证，也不代表全市场覆盖。

### B1.2 离线链路扩展

- 新增可注入单证券读取函数的有界 Collector（1–10 个代码），校验返回证券范围；未连接任何真实来源。
- 新增标准化 Arrow、Schema/质量校验及 Parquet 发布辅助函数和离线测试。尚未实现标准化产物的 Manifest/血缘登记。
- 专项工作流已配置；查询时尚无对应运行记录，测试结果待确认。真实 AKShare 单证券接口与 TQCenter Windows 返回字段仍待验证；不执行全量采集。B1.2 保持进行中。


### B 阶段实际进度补充（2026-12-18）

- **日历**：BaoStock 与 AKShare 新浪交易日历的有界真实样本已通过；这验证的是该时间窗内接口与字段，不等于全历史覆盖完成。
- **股票日线**：BaoStock、AKShare、TQCenter 的 RAW/标准化适配器已实现；单位统一为股与 CNY，基础数据明确未复权。BaoStock 有界真实样本返回 8 行并通过质量检查；AKShare 东方财富 Push2 日线接口触发限流后暂停在线重试；TQCenter 继续用注入式 fixture 验证，不在 Linux CI 启动 Windows 客户端。
- **跨源审计**：除 matched、mismatch、single_source 外，新增 coverage_gap，用于识别本次多源输入中某个证券/交易日缺少来源观测的情况。冲突与缺口均不能静默标记为通过。
- **下一项数据域**：B1.7 重要指数日线；在股票日线覆盖验收继续完善的同时，开始独立的指数主数据与日线适配器，不把股票接口的验证结果外推到指数接口。


### B1.7 指数日线适配器首轮实现（2026-12-18）

- 新增 `src/ashare_data/collection/index_daily.py`：BaoStock、AKShare、TQCenter 注入式指数日线 Collector；标准化结果映射到 `index_daily` Schema。
- BaoStock 使用单指数 `query_history_k_data_plus` 并明确 `adjustflag=3`；AKShare 使用 `index_zh_a_hist` 的日线、不复权、有界日期参数；TQCenter 通过 callable 和字段/单位映射接入。
- 新增 fixture 测试覆盖指数代码、OHLC、成交量/成交额单位、BaoStock 登出、来源代码校验和 AKShare 参数。
- 当前仅完成 adapter/normalizer 首轮实现，尚未接入本地 Parquet/Manifest/Catalog CLI，也未进行真实指数接口验证；B1.7 保持进行中。


### B1.7 指数日线 RAW → NORMALIZED 发布流水线（2026-12-18）

- 新增 `RawIndexDailyCollector`，保留 BaoStock、AKShare、TQCenter 原始字段，并增加统一 `index_code` 与 `trade_date` 信封字段；BaoStock 原始 `code` 会校验请求身份。
- 新增本地完整采集入口 `scripts/collect_index_daily.py`：按来源、指数代码和日期区间采集，写入 RAW JSONL 与 RAW Manifest，再标准化为 `index_daily` Parquet，登记 NORMALIZED Manifest、质量报告和 DuckDB Catalog。
- 采集入口不设置全市场/历史硬限制；`--max-rows` 是可选的本次标准化结果安全上限。GitHub CI 只运行 fixture E2E，不运行全量指数下载。
- 新增 `configs/indexes/cn_important.yaml` 首批宽基清单：上证综指、深证成指、沪深300、中证500、中证1000、创业板指、上证50、科创50。清单包含规范代码、市场、名称、类别、优先级及 BaoStock/AKShare 原始代码。
- 指数日线质量规则启用 OHLC 一致性校验；数据源注册表明确登记 index 数据域。
- 新增离线 E2E 测试，验证 RAW 保留、标准化、Parquet、Manifest、DuckDB Catalog 和多指数采集范围。
- 当前状态：代码已提交，等待专项 CI；真实来源样本验证尚未执行。AKShare 在线指数采集需先确认当前版本接口与单位，再执行极小范围手动验证；TQCenter 仍需 Windows 客户端环境实测。


### B1.7 指数日线多源对账（2026-12-18）

- 新增 `reconcile_index_daily_sources`，按 `(index_code, trade_date)` 对齐 BaoStock、AKShare、TQCenter 标准化数据。
- 比较 OHLC、成交量、成交额；状态包括 `matched`、`mismatch`、`single_source`、`coverage_gap`。冲突不自动择优，缺失来源会明确列出。
- 新增 `scripts/reconcile_index_daily.py`，支持多份标准化 Parquet 对账、JSON 报告及可选 DERIVED Manifest / DuckDB Catalog 血缘登记。
- DERIVED 质量状态在 mismatch 或 coverage_gap 时均为 failed；脚本也会以非零退出码提示需要人工审查。
- 同步修复股票日线对账 DERIVED Manifest 的质量状态判定：coverage_gap 不能再被错误登记为 passed。
- 新增对账离线测试，覆盖匹配、缺口、冲突叠加缺口、重复记录和单源状态。


### B1.7 指数日线有界真实样本验证入口（2026-12-18）

- 新增 `scripts/smoke_index_daily.py`：仅支持一个指数、最多 10 个自然日，执行 BaoStock 指数日线读取、Schema/质量检查、临时 Parquet、Manifest 与 DuckDB Catalog 发布验证。
- 专项 CI 增加上证综指 `000001.SH` 有界样本验证；不将样本写入仓库，也不执行全量指数采集。
- AKShare 指数在线验证暂不自动触发，需在确认接口字段和成交量口径后手动执行；TQCenter 仍需 Windows 本地客户端验证。


### B1.7 指数主数据标准化发布（2026-12-18）

- 新增 `index_master` NORMALIZED Schema，包含统一指数代码、名称、CN 市场、交易所、类别、优先级、各来源原始代码映射和注册表版本。
- 新增 `scripts/publish_index_master.py`，将受版本控制的 `configs/indexes/cn_important.yaml` 发布为 Parquet，并登记 Manifest、质量报告和 DuckDB Catalog。
- 指数日线采集入口支持从注册表选择指数：默认 P0，支持 P1、ALL 或显式 `--index-codes`；注册表版本和名称映射写入采集 Manifest 参数。
- 主数据清单与行情采集解耦；新增指数不需要修改采集器，只需更新并验证注册表。

- 指数日线完整流水线支持 `run_id` 级幂等：同一请求重复执行复用 RAW 和 NORMALIZED Manifest，不重复访问来源；若请求参数不同或已发布文件哈希不一致则拒绝复用。

- `index_master` 发布也支持同一 `run_id` 幂等复用，并校验注册表版本、质量状态和已发布文件哈希。

- 注册表版本与文件 SHA-256 同时写入指数主表和指数日线 Manifest 参数；即使配置内容变化但忘记递增版本，也会触发幂等请求冲突保护。


### B1.7 AKShare 指数接口文档复核修正（2026-12-18）

- 对照 AKShare 官方文档与更新日志确认：自 1.20.44 起，`index_zh_a_hist` 已改名为 `index_zh_hist_em`；新接口参数为 symbol/period/start_date/end_date，不传 `adjust`。
- 新接口成交量单位为手，成交额单位为元；适配器按 `lot` 与 `CNY` 规范化，并保留旧接口名回退兼容。
- BaoStock 官方 API 文档确认 `query_history_k_data_plus` 支持指数代码的日线请求，指数不支持分钟线；成交量单位股、成交额单位人民币元，`adjustflag=3` 为不复权。
- 已修正 AKShare 适配器及 fixture 测试，避免把旧接口名称和不存在的参数带入最新版本调用。

- Windows 实测原生 TQCenter 指数日线成交量为手、成交额为万元。CLI 使用该默认值，自定义 callable 必须显式指定单位。

- 指数日线 RAW/NORMALIZED Manifest 现在记录实际数据源 API 标识及成交量、成交额原始单位，便于复现单位转换；AKShare 记录运行时解析到的新旧接口名，TQCenter 记录注入 callable。

- `index_master` 载入阶段校验代码格式、交易所后缀、名称/类别/优先级和来源代码映射，避免配置错误进入正式主数据表。

- `index_daily` Schema 将 OHLC、成交量、成交额设为非空必填，标准成交量单位为股、成交额为 CNY；AKShare 手数按 100 股转换，BaoStock 直接使用股，TQCenter 原生指数按手转换，自定义接口按显式配置转换。

- `run_id` 幂等复用同时核对来源、父 RAW Manifest、数据源单位/API、注册表 SHA-256 和代码版本；任何关键输入变化都要求使用新 run_id，防止旧产物被误复用。

- TQCenter 指数采集已提供原生 Windows 客户端路径：默认直接调用 `tq.get_market_data` 并解析 DataFrame；自定义 callable 仅作为覆盖入口。指数分钟线不采集，避免将官方说明中“成交额的 1/100”误作真实成交量。


#### B1.7 本地指数采集命令

默认按注册表采集 P0 指数（6 个），不需要在命令行手工列出代码：

```bash
python scripts/collect_index_daily.py --source tqcenter \
  --start-date 2005-01-01 --end-date 2026-12-18 \
  --run-id tqcenter-index-p0-20261218 \
  --tqcenter-volume-unit lot --tqcenter-turnover-unit 10k_CNY
```

原生指数接口实测成交量为手、成交额为万元。不同客户端版本或自定义接口应重新核对单位。也可用 `--priority P1` 或 `--priority ALL`，或者用 `--index-codes` 显式指定指数。BaoStock/AKShare 使用相同的日期、run_id 参数，例如：

```bash
python scripts/collect_index_daily.py --source baostock \
  --start-date 2005-01-01 --end-date 2026-12-18 \
  --run-id baostock-index-p0-20261218

python scripts/collect_index_daily.py --source akshare \
  --start-date 2005-01-01 --end-date 2026-12-18 \
  --run-id akshare-index-p0-20261218
```

`--max-rows` 只用于有界样本，不设时允许本地完整历史采集。重复执行同一 run_id 会校验输入指纹并复用已发布产物；修改日期、来源、单位、代码版本或指数注册表后必须使用新的 run_id。

- 新增 `index_daily`/`index_master` Schema 并将指数行情必需字段设为非空后，Schema Registry 版本升至 1.5.0；质量规则版本升至 1.1.0，质量报告 JSON 现在明确记录规则版本。


### D07 指数历史成分数据源复核（2026-12-18）

- TQCenter 文档提供 `get_index_stocks(index_symbol, date)` 和 `get_index_weight(index_symbol, date)`，可按日期查询历史成分/权重，列为历史快照主候选，待 Windows 实测覆盖范围。
- BaoStock 的 `query_hs300_stocks(date)`、`query_sz50_stocks(date)`、`query_zz500_stocks(date)` 支持历史日期快照，按每周更新日提供数据，但仅覆盖三个指数。
- AKShare `index_stock_cons_csindex(symbol)` / `index_stock_cons_weight_csindex(symbol)` 当前接口无日期参数，返回最新快照，只作当前成分补充，不能用作历史成分。
- 后续统一保存来源快照和 `source_update_date`，不将请求日期直接当作生效日；历史区间需基于核实后的实际更新日期构建。

- 指数多源对账拒绝所有来源均为空的输入，避免空报告被误判为无冲突通过。


### B1.7 指数数据采集阶段验收状态（2026-12-18）

| 子项 | 实现状态 | 验证状态 |
|---|---|---|
| 三源指数日线适配 | BaoStock、AKShare、TQCenter 已实现 | 首轮 fixture CI 通过；AKShare 最新接口和 TQ 原生路径后续改动待复测 |
| 指数主数据 | 8 个重要指数配置、Schema、Parquet/Manifest/Catalog 发布脚本 | 新增测试待 CI |
| 指数日线 RAW/NORMALIZED | RAW JSONL、Parquet、Manifest、DuckDB Catalog | 首轮 E2E CI 通过；幂等、注册表指纹和 TQ 原生路径待复测 |
| 多源对账 | matched/mismatch/single_source/coverage_gap、DERIVED 血缘 | 首轮对账 CI 通过；全空输入拒绝待复测 |
| 有界真实样本 | BaoStock 单指数、最多 10 个自然日 smoke 脚本已加入专项 workflow | 尚未执行成功；后续 workflow job 未分配 runner |
| TQCenter Windows 实测 | 原生 `tq.get_market_data` 路径已实现 | 待本地 Windows 客户端验证 |
| AKShare 指数在线实测 | 已切换最新 `index_zh_hist_em`，保留旧名兼容 | 待手动有界验证，不在 CI 自动重试 |
| 历史指数成分 | TQCenter、BaoStock、AKShare 适配器与快照 Schema 已实现 | RAW/NORMALIZED 发布及离线对账代码已实现；CI 待验收，TQCenter Windows 原生实测和历史覆盖仍待完成 |

**CI 说明：** 初版指数 RAW→Parquet 流水线 run [50308888153](https://github.com/billowy-ai/AShareData/actions/runs/50308888153) 通过；初版指数多源对账 run [50309200360](https://github.com/billowy-ai/AShareData/actions/runs/50309200360) 通过。之后新增 smoke、主数据发布、幂等和最新来源适配的工作流运行出现 job 无 runner 分配（`runner_id=0`、无执行 steps），属于 GitHub Actions runner 启动问题，不能据此判断代码测试失败，也不能宣称后续改动已通过 CI。

本阶段没有执行全市场或全历史数据下载，也没有把 fixture 结果当成真实来源验收。


### D07.1 指数成分快照首轮实现（2026-12-18）

- **任务状态**：快照规范化与来源适配首轮完成；RAW/Parquet/Manifest/Catalog 发布流水线尚未接入。
- 新增 `src/ashare_data/collection/index_constituents.py`，提供统一快照规范化器、来源 Collector 和三类来源适配入口。
- 数据集 `index_constituent_snapshots` 已登记 Schema Registry 1.6.0：主键为 `(index_code, snapshot_date, security_code, source)`；字段包含请求快照日期、来源实际更新日期、成分代码/名称、权重、权重单位、来源和采集时间。
- 日期语义严格分离：BaoStock 的 `updateDate` 写入 `source_update_date`；TQCenter 若未提供经核实的实际更新日期则为空；AKShare 当前快照接口没有历史日期参数，不能将查询日期写成历史生效日期。
- BaoStock 适配器只允许官方支持的沪深300、上证50、中证500历史快照；其他指数明确报不支持，不回退伪造历史数据。
- AKShare 适配器定位为当前快照补充；TQCenter 使用注入 callable，Linux fixture 可以验证数据契约，无需 Windows 客户端。
- 权重数值保留来源原始口径，`weight_unit=provider_native`，在确认各来源权重是否百分数/比例前不擅自换算。
- 单元测试覆盖代码映射、更新日期语义、空/重复快照拒绝、权重校验、BaoStock 支持范围和 TQCenter fixture。
- **Windows 暂不可用的处理**：没有执行或宣称 TQCenter 真实验证；原生客户端连接与真实字段/单位核验继续挂起，不阻断离线开发。
- **下一步**：接入统一 CollectionEngine RAW 归档，再实现 NORMALIZED Parquet + Manifest + DuckDB 发布；随后增加快照跨源对账和历史成分覆盖率报告。不要从快照直接生成有效区间，除非来源更新日期语义已验证。


#### D07.2 指数成分快照接入 RAW 与标准化发布

- `IndexConstituentSnapshotCollector` 已实现 `BaseCollector` 契约；请求通过 `security_codes` 传入指数代码，`parameters.snapshot_date` 作为唯一快照日期。
- CollectionEngine 增加该数据集的范围语义：按原始记录的 `index_code` 校验请求范围，按 `snapshot_date` 校验日期；不会将成分证券代码与请求指数代码混淆。
- 新增 `scripts/collect_index_constituent_snapshots.py`：执行 RAW JSONL + RAW Manifest + DuckDB Catalog，再按来源字段映射生成 NORMALIZED Parquet、质量报告、Manifest 和 RAW 父血缘。
- 支持 BaoStock、AKShare 当前快照，以及注入 callable 的 TQCenter。TQCenter CLI 必须显式提供 `--tqcenter-callable module:function`；在 Windows 客户端可用前不假设默认连接方式。
- 采集按指定快照日期和显式指数列表执行，不自动扫描全指数/全历史。相同 run_id 的 RAW 结果复用；NORMALIZED 发布校验来源、代码版本、父 RAW Manifest 和已发布文件哈希。
- CI 增加 CLI 编译与帮助检查、离线 fixture 测试；不会在 CI 调用 TQCenter，也不会触发全市场成分采集。
- D07.3 已补充跨源快照对账、来源/指数/日期覆盖统计、跨快照成分新增剔除及异常变化标记；Windows 环境下 TQCenter 原生接口实测仍待执行。

- AKShare 的成分接口没有历史日期参数；采集入口现强制 `snapshot_date` 等于 Asia/Shanghai 当日日期，防止把当前快照伪装成历史成分。

## 真实数据验证台账

所有数据域真实来源测试统一维护于 [docs/real-data-validation-plan.md](real-data-validation-plan.md)，当前登记 RT-001 至 RT-114。该台账区分 L1 接口可用性、L2 数据正确性、L3 历史覆盖率、L4 业务一致性；代码/fixture/普通 CI 通过不得替代真实数据验收。新增或执行真实测试时，必须更新对应 RT 项及证据，不得在不同文档维护相互矛盾的状态。

2026-12-27 的 Windows 本机 48 项有界实测结果、修复与覆盖边界见 [docs/windows-live-validation.md](windows-live-validation.md)；北交所退市、历史行业成分、F10 调整日期边界的独立证据见 [docs/windows-independent-evidence.md](windows-independent-evidence.md)，Windows 官方 Qlib CSV→BIN 端到端见 [docs/windows-qlib-live-validation.md](windows-qlib-live-validation.md)。对应 RT 项状态已回写至总台账两节「2026-12-27 … 回写」。新增证据含部分有界 L3/L4 交叉核验，但 L3 全市场/全历史覆盖与 L4 完整 PIT/业务一致性仍按 RT 编号逐项验收。
