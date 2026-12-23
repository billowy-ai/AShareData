# TQCenter 主数据源升级方案

> 状态：开发基线已建立；T0 代码盘点已完成首轮，T1 适配器开发进行中。
> 分支：`future`。不修改 `main`。
> 范围：仅 TQCenter 本地模式（Windows 通达信客户端）；不把 TQServer/tdxaidata 能力等同于本地模式。
> 数据原则：TQCenter 优先采集，AShareData 自有 Schema、时间语义、公司行为归并、复权计算、PIT 和质量体系保持权威。

## 1. 目标与边界

将 TQCenter 建设为 AShareData 的主要行情及扩展数据来源，AKShare 作为补充和独立交叉验证来源，BaoStock 作为适用数据域的补充/核验来源，交易所和巨潮资讯作为官方证据来源。

本次是现有架构上的数据源升级，不是底层重构。保留 RAW → NORMALIZED → DERIVED、Parquet + ZSTD、DuckDB Catalog、Manifest、lineage、Data Health、D1.6-D3.9 已完成基础设施及集中批次 CI 机制。

明确不做：
- 不使用 Tushare。
- 不把通达信公式/指标计算引擎纳入核心；指标和因子由 AShareData 自己计算。
- 不把供应商复权因子作为自有复权计算的必要输入。
- 本轮不推进退市历史事件方案；等待后续确认。
- D3.5 CNINFO PDF/OCR 深化继续暂停；先调查 TQCenter 能否覆盖相关信息。
- GitHub Actions 不做全市场、全历史采集；TQCenter 原生验证须在 Windows + 可用客户端环境进行。
- 不因文档存在接口就标记为真实可用；文档确认、离线适配、原生真实验证分开记录。

## 2. 数据源定位

| 来源 | 定位 | 规则 |
|---|---|---|
| TQCenter local | 主力数据来源 | 优先实现和验证；记录客户端版本、本地缓存/权限依赖、接口和字段映射版本 |
| AKShare | 补充与交叉验证 | 逐接口验证版本、字段、单位、历史覆盖及限流 |
| BaoStock | 补充/交叉验证 | 只在其实际覆盖的数据域使用，不扩大解释字段能力 |
| 交易所/巨潮资讯 | 官方证据 | 用于事件、财报及公司行为核验；公告候选不等于已确认业务事件 |

每个数据域单独定义主源、补充源和核验源。TQCenter 是优先级而非无条件真值；多源差异保留审计，不静默覆盖。

## 3. 数据域与接口候选地图

以下接口名来自当前仓库能力矩阵及前期官方文档调查。候选接口仍需按本地 TQCenter 文档、客户端版本和有界实测逐项确认；不能把接口候选表当成已实现或已验证清单。

| 数据域 | TQCenter 接口/候选 | 目标数据集/现有数据集 | 优先级 |
|---|---|---|---|
| 证券主数据 | `get_stock_list`、`get_stock_info`、`get_stock_info_batch` | `security_master`、证券属性快照（评估是否新增） | T1 |
| 股票/指数日线 | `get_market_data` | `stock_daily`、`index_daily` | T1 |
| 交易日历 | `get_trading_dates` | `trade_calendar` | T1 |
| 公司行为 | `get_divid_factors` | `corporate_actions_raw`、`corporate_actions` | T2 |
| 股本 | `get_gb_info`、`get_gb_info_by_date` | 历史股本数据集（先盘点现有 Schema，确认后再新增） | T2 |
| 财务 | `get_financial_data`、`get_financial_data_by_date` | 现有财务数据集 | T3 |
| 行业/板块 | `get_sector_list`、`get_stock_list_in_sector`、`get_relation` | 现有行业/概念快照及必要的板块数据集 | T4 |
| 涨跌停 | `get_zdt_data` | 涨跌停/交易行为数据集（盘点后定 Schema） | T5 |
| 资金统计 | `get_exday_data` | 个股资金统计数据集（盘点后定 Schema） | T5 |
| 个股/市场扩展统计 | `get_more_info`、`get_more_info_batch`、`get_scjy_value`、`get_scjy_value_by_date`、`get_gpjy_value`、`get_gpjy_value_by_date`、`get_bkjy_value`、`get_bkjy_value_by_date` | 依据字段和时间语义拆分市场/个股/板块统计数据集 | T5 |
| 其他证券资料 | `get_kzz_info`、`get_kzz_info_batch`、`get_trackzs_etf_info`、`get_ipo_info` | 可转债、ETF/IPO 辅助资料（候选） | T6 |

不将上述候选接口的存在解释为本地模式已支持。T0 必须逐项补齐官方文档链接、参数、返回结构、权限、客户端缓存依赖、历史日期能力、批量能力、字段单位和当前代码实现位置。若接口名称或能力未能从本地模式官方文档确认，应标记为待确认并从可执行开发清单剔除，不能猜测调用。

### 3.1 证券基础资料

优先研究 `get_stock_info_batch`，再评估单证券 `get_stock_info`。保留来源原始字段和 payload；标准化字段需有单位、类型、空值语义、字段映射版本。当前 ST/退市标记只作为当前状态属性，不在本轮构建退市历史事件。

### 3.2 行情

股票日线以未复权 OHLCV 为基础。原始行情必须明确 `source_adjustment_mode=none`，记录量额原始单位和标准化单位。指数成交量单位、股票成交量单位、成交额单位都必须通过字段文档和小样本核对，不允许按示例推断。

### 3.3 公司行为、股本与复权

保留现有 `corporate_actions_raw`、`corporate_actions`、冲突隔离和 `adjustment_factors`。先补齐 TQCenter 公司行为字段映射、历史股本能力及公司行为修订语义，再完善自有复权计算。

复权因子是公司行为经某种规则计算出的派生结果，不是公司行为本身。TQCenter `ForwardFactor` 不作为必需采集项；如果随未复权行情低成本返回且口径可确认，可作为可选对账证据，不进入核心数据依赖。

动态复权须区分：
- `adjustment_as_of`：复权价格基准截止日期。
- `knowledge_cutoff`：研究时点允许使用的信息截止时间。
- `ex_date`：公司行为实际除权除息日期。
- `announcement_date` / `available_at`：信息公开/可用时间。

回测成交价格使用未复权真实行情；分红、送转、配股等由组合账本处理。动态复权服务于连续价格分析、历史因子计算和 PIT 研究，不替代组合账本。

### 3.4 财务与板块

财务必须保留报告期、公告时间、可用时间、修订版本、合并口径、单位。当前快照不得冒充历史财报。

行业、概念、通达信板块 taxonomy 独立版本化。快照日期不等于业务生效日期；只有来源明确提供生效日期证据，才写入 `valid_from/valid_to`。快照推导的观察区间仍标记 `snapshot_only`，不能作为有效成分 PIT 查询依据。

## 4. 分阶段实施

### T0：仓库盘点和接口契约（当前启动）
- [x] 盘点 `future` 当前 TQCenter 适配器、注册表、配置、Schema、采集脚本、测试和 CI（首轮）。
- 为每个接口登记文档、参数、返回形状、字段、单位、权限、缓存依赖、日期范围、批量能力、实现位置和验证状态。
- [x] 对照现有 Schema，形成首轮新增/复用/不做清单，禁止重复建表。
- 修订来源能力矩阵和本路线图；T0 结束前不擅自新增猜测接口调用。
- 离线检查现有代码与测试，不触发批次 CI，直到形成一批完整变更。

### T1：证券主数据、日历和行情
- 批量证券基础资料、证券列表、交易日历、股票/指数日线。
- RAW → NORMALIZED → Parquet → Manifest → DuckDB Catalog 全链路。
- 单位、市场、证券类别、日期、重复、缺失、停牌边界检查。
- 提供有界 TQCenter Windows Smoke，不在 GitHub Actions 自动采集全量。

### T2：公司行为、历史股本和自有复权
- 公司行为字段映射、状态/修订、来源证据和多源归并。
- 历史股本数据和公司行为交叉检查。
- 自有复权公式、静态/动态复权、历史截止日和 knowledge cutoff 测试。
- 可选 TQCenter 因子仅用于对账，绝不作为必须数据。

### T3：财务和 PIT
- 三大报表、财务摘要及其他可确认数据。
- 报告期、公告日、available_at、修订和单位核验。
- PIT 查询与未来信息泄漏测试。

### T4：行业、概念和板块
- 通达信 taxonomy 独立登记。
- 主数据、成分快照、板块统计。
- 严格区分 snapshot_date 与有效日期；只使用有来源证据的历史生效区间。

### T5：市场、个股、资金与涨跌停统计
- 根据 T0 确认的接口和字段建设数据集。
- 区分市场聚合统计、个股统计、资金统计、涨跌停行为，不把统计值当作逐笔成交。

### T6：扩展证券类型与整体验收
- 可转债、ETF/IPO 等按实际接口能力和策略需求推进。
- 多源对账、覆盖率、Data Health、PIT、幂等和 Qlib 导出。

## 5. 通用接口能力登记字段

每个 provider interface 至少登记：

```text
source_id
provider_mode
interface_name
documentation_url
dataset_names
primary_role
supports_batch
supports_date_range
supports_historical_query
required_permission
local_data_dependency
supported_markets
supported_security_types
field_mapping_version
unit_mapping_version
last_document_checked_at
last_live_verified_at
validation_level
status
implementation_path
test_paths
notes
```

状态严格区分：`documented`、`offline_implemented`、`live_smoke_passed`、`historical_coverage_verified`、`business_reconciled`、`blocked_environment`、`not_supported`、`unknown`。未实测字段不得标记为已验证。

## 6. 真实数据验收与 CI

沿用现有 RT-001～RT-114，不覆盖既有状态。经确认新增的数据域再追加 RT 编号，记录 L1 接口、L2 字段、L3 历史覆盖、L4 业务一致性证据。

GitHub Actions 只跑离线代码/fixture/少量受控结构检查。TQCenter 本地 Windows Smoke 由用户本地人工执行；AKShare/BaoStock 真实验证有界且手动触发。任何 fixture 或离线 CI 通过均不升级真实数据 RT 状态。

沿用批次 CI：普通提交不触发自动完整回归；完成一批相关开发后再更新 `.github/ci/batch-ready` 一次。不得为了本次文档记录单独触发 CI。

## 7. 验收门槛

每个阶段完成前：
1. Schema、字段字典、单位和时间语义完成。
2. 原始响应留存，来源和接口版本可追溯。
3. 标准化和质量规则完成。
4. 通用 Parquet/Manifest/Catalog 发布链路通过。
5. 单元/集成测试覆盖边界和幂等。
6. Data Health 能正确呈现 unknown 与已验证状态。
7. 有界真实 Smoke 方案和 RT 对应关系明确。
8. 文档、路线图和开发状态同步。

## 8. 明确暂缓

- 退市历史事件：等待后续确认，不在本次 T0/T1/T2 中扩展。
- D3.5 CNINFO PDF/OCR：保留已有实现，暂停深化；先完成 TQCenter 覆盖能力调查。
- TQServer/tdxaidata：不混入本地 TQCenter 主线。
- 分钟行情、全量逐笔、公式指标引擎：不作为当前目标。


### T0 首轮盘点与 T1 代码进展（2026-12-19）

详细接口清单见 [TQCenter 本地模式接口与代码盘点](tqcenter-interface-inventory.md)。

- 新增共享的本地 TQCenter 懒加载/初始化入口，native 客户端不在 import 时启动。
- 已新增批量证券基础资料、native 股票日线和 native SH 交易日历入口。
- 现有指数日线 native get_market_data 路径继续复用；公司行为仍保留注入式适配器及本地 smoke。
- 本轮未新增 Schema；优先复用 security_master、stock_daily、index_daily、trade_calendar 和 corporate_actions_raw。
- 当前离线测试尚未触发集中 CI；Windows TQCenter 原生验证未执行，行情单位未确认。


### T2 前置适配进展（2026-12-19）

已先实现 TQCenter 股本接口的 RAW 层适配：
- get_gb_info_by_date：单证券日期区间查询。
- get_gb_info：单证券显式升序日期列表查询。
- 结果只保留 Date/Zgb/Ltgb 原始 payload 和规范证券/日期 envelope，不声明单位、不生成股本变更事件。
- 手动 Windows smoke 限制单证券和 31 个自然日；依赖本地已下载对应证券日 K 线。

尚未新增 NORMALIZED Schema，也未做真实客户端验证。后续必须先核实 Zgb/Ltgb 单位、重复日值的含义、历史可用范围和可用时间，再决定历史股本模型。


### T2 公司行为 native 采集入口补齐（2026-12-19）

- get_divid_factors 现已支持共享客户端 native lazy 初始化，也保留 callable 注入用于 fixture。
- 本地 collect_corporate_actions.py 选择 tqcenter 时可直接使用 native 客户端；无需自建 wrapper。
- CorporateActionReconciliationPipeline 对 TQCenter 证券请求按每批最多 10 只切分。
- 修复 DataFrame 把 Date 放在 index 时，原适配器会丢失除权日期的问题；现在在转换 records 前恢复 Date。
- 尚未进行 Windows 原生数据核验；Type/Bonus/AllotPrice/ShareBonus/Allotment 的实际业务口径和历史覆盖仍需实测。


### T1 证券主数据批次发布入口（2026-12-19）

- 新增显式证券代码输入的本地采集 CLI，支持逗号列表和代码文件。
- 每批最多 10 只证券，RAW 与 NORMALIZED 分别发布 Manifest，NORMALIZED 绑定 RAW parent。
- 同一 snapshot/run_id 可幂等重跑；不覆盖已有 Parquet，不自动枚举全市场。
- 仍需在 Windows TQCenter 客户端做一次单证券/小批量真实验证，确认字段和历史证券覆盖。


### 2026-12-19 集中 CI 验证记录

- T1 native adapter batch retry：436 passed。
- T2 share-capital / corporate-action batch：成功，覆盖 RAW 股本查询、native 分红接口、DataFrame Date 索引和请求分片。
- TQCenter security-master batch publication batch retry：**448 passed，3 warnings，0 failed**。
- Live TQCenter smoke 未执行；BaoStock/AKShare bounded samples按 workflow 条件跳过。上述结果仅证明离线代码和 fixture，不代表 TQCenter Windows 数据验证通过。


### T3 专业财务数据 RAW 适配启动（2026-12-19）

- 已新增 get_financial_data RAW adapter，支持显式 FN 指标字段、有限证券批次、report_type=announce_time/tag_time，并保留 announcement_date 与 report_period。
- 新增人工 smoke，要求本地先下载专业财务数据包；单证券、最多 367 自然日、最多 100 行。
- get_financial_data_by_date 暂不接入，因为返回值不带公告日期/报告期，无法独立建立 PIT 事实。
- 暂不新增 NORMALIZED Schema：字段单位需要按 FN 指标逐项映射；官方文档说明空值以 0 表示，不能直接转换为 NULL；available_at 仅有日期没有具体时间。


### TQCenter T3 集中 CI 记录（2026-12-19）

- 最新 Batch CI Run #49 成功：**456 passed、0 failed、3 warnings**。
- 覆盖专业财务 RAW adapter、FN 字段与公告/报告期双日期验证、人工 smoke 参数、TQCenter 证券主数据分批发布、RAW lineage 和幂等重跑。
- TQCenter Windows 客户端真实 Smoke 仍未执行；专业财务包下载状态、字段覆盖、单位和公告发布时间语义均未通过真实数据验收。


### T4 行业/概念当前成员快照适配启动（2026-12-19）

- 已根据本地模式官方文档新增 get_stock_list_in_sector RAW adapter。
- 每次显式指定 1..10 个 block_code，要求调用方提供已通过本地 get_sector_list 核验的 allowlist；固定 block_type=0、list_type=1。
- 官方文档警告不支持的板块代码可能回退为客户端自选股列表，因此新增单 block 手动 smoke 并要求人工确认返回成员。
- 输出只标记 snapshot_date 和 temporal_precision=snapshot_only，不产生 valid_from/valid_to；后续映射现有 industry_member_snapshots / concept_member_snapshots。
- get_sector_list 详细参数页尚未定位，当前不自动发现板块目录。


### T4 行业/概念现有采集入口接入 native TQCenter

- collect_industry_members.py：TQCenter 模式可直接使用 native get_stock_list_in_sector；固定 taxonomy=tdx_industry，要求 snapshot_date 为 Asia/Shanghai 当日，显式核验代码 allowlist，最多 10 个 block。
- collect_concept_members.py：同样接入 native TQCenter，固定 taxonomy=tdx_concept；概念代码作为 API block_code 传入，显示名称仅用于标准化标签。
- 两个脚本继续复用已有 RAW→NORMALIZED、Manifest lineage、幂等发布流程；没有新增行业/概念 Schema。
- unsupported block code 可能返回自选股，因此代码 allowlist 和单 block 人工 smoke 是前置条件。


### TQCenter T4 行业/概念快照批次 CI 记录（2026-12-19）

- Batch CI Run #50 成功：**462 passed、0 failed、3 warnings**。
- 覆盖 verified block code 校验、snapshot_only 语义、native fetcher、行业/概念脚本适配和 T3/T1 回归。
- BaoStock/AKShare live sample 步骤在该 run 中 skipped；TQCenter Windows smoke 未执行。真实行业/概念成员正确性和 fallback 风险仍需本机单 block 人工验证。


### Windows 真实证据采集工具（2026-12-19）

- 新增 scripts/tqcenter_evidence_collector.py：Windows 本地 TQCenter 端执行，按 JSON plan 调用 allowlist 中的接口。
- 原始返回结构序列化，DataFrame 保留 index/columns/dtypes/records；每次请求记录参数、时间、耗时、错误、响应文件 SHA-256。
- 限制每次最多 10 只证券、单请求日期跨度最多 15,000 天、单包最多 100 次调用；不自动重试、不自动发现全市场。
- 新增 phase-1、phase-1B adjustment experiment、phase-2 company actions/share capital/financial 三份计划。
- 尚未覆盖参数签名不明确的板块目录、涨跌停和市场统计接口；待本机签名/文档核实后添加计划，不猜测参数。


### T1 股票与指数行情证据计划补充（2026-12-23）

- `configs/tqcenter/evidence-phase-1.json` 已加入上证综指 `000001.SH` 与深证成指 `399001.SZ` 的未复权日线请求，与股票样本使用相同 `get_market_data` 原生接口。
- 证据包会分别保留股票/指数响应的 DataFrame index、columns、dtypes 和原始记录；成交量/成交额单位必须分开核验，不能假设股票和指数单位一致。
- 该计划仅是有界 Windows 取证请求，不代表接口已经真实运行或单位已确认。
