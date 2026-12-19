# AShareData 数据 Schema 与数据字典规范

- 版本：1.3.0\n- 状态：已完成（Registry YAML 解析、结构校验、Arrow 映射与表契约测试通过）
- 适用范围：AShareData 全部 RAW / NORMALIZED / DERIVED 数据集
- 原则：明确业务语义、时间语义、单位、主键和来源；不因数据源字段相似而假设语义相同。

## 1. 分层和命名

| 层 | 含义 | 覆盖规则 |
|---|---|---|
| RAW | 数据源原始响应或原始文件，尽量保留源字段 | 不覆盖；新批次使用新文件/批次标识 |
| NORMALIZED | 按本规范统一类型、字段和单位的数据事实 | 可按明确的重建策略替换分区，必须保留版本/来源 |
| DERIVED | 复权行情、因子、Qlib 等计算结果 | 可重建；必须记录输入版本和计算版本 |

字段和数据集统一使用 snake_case。日期以 _date 结尾，时间戳以 _at 结尾，时刻以 _time 结尾；比率使用 _ratio，百分数使用 _pct；金额、数量字段必须体现业务含义。布尔字段使用 is_ / has_ 前缀。未知值使用 null，不得默认 false 或 0。源字段只允许出现在 RAW 或 source mapping 中。

## 2. 类型规范

| 逻辑类型 | 标准表示 | 规则 |
|---|---|---|
| 证券代码 | string | 保留前导零，统一交易所后缀 |
| 日期 | date / YYYY-MM-DD | 不带时区，Parquet 使用 DATE |
| 时间戳 | timestamp[us, UTC] | 存储 UTC，展示层转换时区 |
| 字符串 | UTF-8 string | 未知值为 null，不用空字符串 |
| 整数 | int8/int16/int32/int64 | 按范围选型 |
| 金额/价格 | decimal 或统一精度 float64 | 财务金额和价格优先 Decimal |
| 比率/因子 | float64 或 decimal | 明确 fraction / percent |
| 布尔 | bool | 未知用 null |
| 原始响应 | string / struct / JSON | 不作为跨数据集主键 |

## 3. 证券标识与主键

标准证券字段为 security_code，格式为 证券代码.交易所，例如 000001.SZ、600000.SH、430047.BJ。交易所后缀：SH、SZ、BJ。不得只凭代码前缀推断最终交易所；优先使用来源字段或经过核验的证券主数据映射。无法确认的记录进入隔离区。

证券类型初始枚举：stock、index、fund、bond、other、unknown。源类型代码必须保留在 RAW 或 source_security_type；ETF 等基金可通过 security_subtype 细分。

主键原则：
- 证券主表：security_code。
- 日行情：security_code + trade_date（指数/板块使用各自代码空间）。
- 交易日历：exchange + trade_date。
- 区间状态/分类成员：业务对象代码 + valid_from + 分类体系/类型（按数据集定义）。
- 事件：来源公告 ID；无稳定 ID 时用规范化业务字段生成确定性 ID，并保留来源定位信息。
- 财务事实：security_code + report_period + statement_type + revision_id。
- 公司行为：来源事件 ID；无稳定 ID 时用证券、行为类型、关键日期和来源记录形成稳定键。
- 主键非空；禁止用文件行号作为业务主键。

## 4. 时间语义与 PIT

| 字段 | 语义 |
|---|---|
| trade_date | 交易所交易日/行情归属日 |
| announcement_date | 公告公开日期，不能用采集日期代替 |
| announced_at | 公告发布时间；来源提供时间精度时存 UTC timestamp |
| effective_date | 事件或规则开始生效日期 |
| end_date | 事件/状态结束日期 |
| report_period | 财务报告期末日期 |
| available_at | 信息在研究系统中可合法使用的时间点，用于 PIT |
| valid_from / valid_to | 事实现实业务有效区间，左闭右开 |
| collected_at | 本系统采集时间，不代表信息首次可用时间 |
| ingested_at | 数据进入仓库的时间 |

PIT 必须同时考虑业务有效时间和信息可用时间。财务、公告、公司行为修订采用追加版本，不覆盖旧版本。若只有公告日期而无具体发布时间，日频回测最早只能在公告日期之后的下一个可交易时点使用；具体执行时点由回测规则统一定义，不能默认公告日开盘前已知。

区间统一采用 [valid_from, valid_to)：起始日包含，结束日不包含；未结束时 valid_to 为 null。若源端结束日期是最后一个有效日，标准化时须转换为右开区间并记录映射规则。

## 5. 单位规范

| 数据 | 标准单位 | 转换规则 |
|---|---|---|
| 股票价格 | CNY/share | 元/股 |
| 指数点位 | index point | 不进行金额换算 |
| 成交量 | share | 来源为手时乘 100，保留原始值/单位 |
| 成交额 | CNY | 来源为万元乘 10,000；亿元乘 100,000,000 |
| 股本/持股数量 | share | 明确总股本、流通股本、持股数量口径 |
| 财务金额 | CNY | 统一元，保留合并/母公司口径和原始单位 |
| 每股指标 | CNY/share | EPS 等按元/股 |
| 比率 | fraction | 统一 0–1 小数，5% 存为 0.05 |
| 复权因子 | dimensionless | 无量纲，记录基准约定和计算版本 |
| 交易日期 | exchange local date | A 股交易日按交易所本地日期 |

来源单位未知的数据不得写入正式 NORMALIZED 数据集。成交额、财务金额、价格和数量必须有单位测试。

## 6. 通用元数据

每个 NORMALIZED 数据集的文件级 manifest 至少记录：dataset、schema_version、data_version、source、source_endpoint（可用时）、source_batch_id、collected_at、ingested_at、generated_at、coverage_start、coverage_end、markets、row_count、file_count、checksum、code_version、parameters（派生数据）、quality_report、status。

这些字段属于 manifest/catalog 元数据，不要求每行重复。行级来源追溯按数据集保留 source、source_record_id、announcement_id 等字段。

## 7. 核心数据集契约

### 7.1 security_master

主键：security_code。

| 字段 | 类型 | 可空 | 说明 |
|---|---|---:|---|
| security_code | string | 否 | 标准证券代码 |
| security_name | string | 是 | 名称快照；历史名称另存 |
| exchange | string | 否 | SH/SZ/BJ |
| security_type | string | 否 | stock/index/fund/bond/other/unknown |
| security_subtype | string | 是 | 细分类型 |
| currency | string | 是 | ISO 4217，如 CNY |
| list_date | date | 是 | 上市日期 |
| last_trade_date | date | 是 | 最后交易日 |
| delisting_date | date | 是 | 终止上市日期，须有来源依据 |
| delist_reason | string | 是 | 无明确来源时为空 |
| list_status | string | 否 | listed/delisted/suspended/unknown，仅表示当前快照 |
| source | string | 否 | 事实来源 |
| source_record_id | string | 是 | 来源记录标识 |
| collected_at | timestamp[us, UTC] | 否 | 采集时间 |

上市、最后交易、终止上市、摘牌日期不合并。来源只有单一“退市日期”时，必须先核实其语义，不能擅自映射到多个字段。

### 7.2 security_lifecycle

主键：security_code + lifecycle_type + valid_from。字段：security_code、lifecycle_type（listing/trading/delisting/termination）、valid_from、valid_to、source、source_record_id。区间左闭右开。

### 7.3 trade_calendar

主键：exchange + trade_date。字段：exchange（SH/SZ/BJ）、trade_date、is_open、session_type（normal/half_day/special/unknown）、source、collected_at。is_open 不允许 null。

### 7.4 trading_status_events

主键：event_id。字段：event_id、security_code、status_type（suspended/resumed/temporary_halt/other）、announcement_date、effective_date、end_date、reason、source、source_record_id、collected_at。日频停牌区间和日内临停不得混为同一粒度。

### 7.5 stock_daily / index_daily / sector_daily

主键分别为 security_code + trade_date、index_code + trade_date、sector_code + trade_date。共同字段：代码、trade_date、open、high、low、close、volume、turnover、source、source_record_id、collected_at。

- 股票 OHLC 单位 CNY/share；指数/行业指数 OHLC 单位 index point。
- 股票 volume 单位 share；指数/行业成交量须按来源定义，无法确认则 null。
- turnover 单位 CNY。
- OHLC 使用 decimal 或统一精度 float64，同一数据集不可混用精度。
- 原始未复权行情是基础事实；复权行情只能进入 DERIVED，不得覆盖原始行情。
- prev_close、change、change_pct、turnover_rate 等可选字段必须先登记 schema；change_pct 存 fraction。

### 7.6 corporate_actions

主键 action_id；无稳定来源 ID 时生成确定性 ID 并保留 source_record_id。字段：action_id、security_code、action_type、announcement_date、plan_announcement_date、implementation_announcement_date、record_date、ex_date、pay_date、share_credit_date、bonus_share_listing_date、cash_dividend_per_share、bonus_share_ratio、transfer_share_ratio、share_bonus_ratio、rights_issue_ratio、rights_issue_price、currency、revision_id、source、source_record_id、collected_at。股权比例字段（如持股比例）使用 fraction；送股、转增、配股及来源未区分送转时的合计送转比例分别使用 share/share（每股对应新增股份数，可大于 1），不按百分数处理；现金分红和配股价格为 CNY/share。无对应业务含义或尚未披露的字段为 null，不填 0；尚无除权日的预案仍可保留在 NORMALIZED，但不得参与复权因子计算。公告修订追加版本。

### 7.7 security_events

主键 event_id。字段：event_id、security_code、event_type、event_subtype、announcement_date、announced_at、effective_date、end_date、reason、source、source_record_id、source_url、revision_id、collected_at。

event_type 初始枚举：risk_warning_applied、risk_warning_changed、risk_warning_removed、trading_suspended、trading_resumed、delisting_risk、delisting、other。ST 与 *ST 具体类型放 event_subtype。每日状态快照是派生视图，不替代事件事实。

### 7.8 financial_statements

主键 security_code + report_period + statement_type + revision_id。字段：security_code、report_period、statement_type（income/balance/cashflow）、announcement_date、announced_at、available_at、revision_id、consolidation_scope、currency、source、source_record_id、collected_at。具体科目字段由独立版本化 statement schema 管理；金额统一 CNY。禁止把三张报表无类型地拼成一张宽表。

### 7.9 industry_members / index_constituents_history

主键由 classification_system（或 index_code）、member_code、valid_from 组成。字段：classification_system、classification_version、industry_code / index_code、member_code、valid_from、valid_to、announcement_date、source、source_record_id。有效区间左闭右开；当前成分不得回填历史。

### 7.10 shareholder_events

主键 event_id。字段：event_id、security_code、shareholder_name、shareholder_role、event_stage（plan/progress/completed/cancelled）、direction（increase/decrease/unknown）、plan_start_date、plan_end_date、announcement_date、effective_date、shares_qty、price_amount、amount、holding_ratio_before、holding_ratio_after、source、source_record_id、collected_at。计划、进展、完成、取消是不同事实阶段；计划量不得当成实际成交量。

## 8. 枚举、版本和兼容性

- Schema 使用语义化版本：MAJOR 不兼容变更；MINOR 新增可选字段/枚举；PATCH 修正文档或约束描述。
- 删除字段、改变字段含义/单位、改变主键或时间语义属于 MAJOR。
- 新增字段默认 nullable；新增枚举值须检查消费者能否处理未知枚举。
- 来源映射需记录 source、source_field、target_field、transform、unit_before、unit_after、mapping_version。
- 无法确认的字段语义留在 RAW 或隔离区，禁止猜测写入 NORMALIZED。

## 9. 旧数据迁移映射（仅定义，不在 A1.2 执行迁移）

- BaoStock code 映射为 security_code 前，须校验交易所后缀和证券类型。
- ipoDate 只有在确认接口语义后才能映射为 list_date。
- outDate 暂存为来源退市日期；在明确其代表最后交易日还是终止上市日之前，不映射到 last_trade_date 或 delisting_date。
- 旧 ST 日状态 date 映射为 trade_date；isST 仅表示来源提供的 ST 布尔状态，不能区分 ST 与 *ST。
- 旧空字符串转 null；源文件原样保留。
- 迁移须另行生成行数、代码覆盖、日期范围、字段空值率和校验报告，不覆盖原始归档。

## 10. 机器可读 Schema Registry

核心数据集的声明式字段契约同步维护于 [`configs/schemas/registry.yaml`](../configs/schemas/registry.yaml)。该文件与本文使用相同的数据集命名、证券代码、时间语义和单位口径；它由 `ashare_data.schema.registry` 在运行时加载和校验，并可通过 `arrow_schema_for()` 生成 PyArrow Schema、通过 `validate_table()` 检查表字段和类型。若文档与 Registry 出现冲突，以修订后的文档和 Registry 同步提交为准，禁止只改其中一份。

## 11. A1.2 验收标准

- [ ] 核心数据域有字段、类型、可空性、主键和单位定义。
- [ ] 证券代码和交易所后缀规范明确，覆盖 SH/SZ/BJ。
- [ ] 公告时间、生效时间、有效区间、报告期和 available_at 语义明确。
- [ ] 价格、成交量、成交额、财务金额、比率、复权因子单位明确。
- [ ] ST、停复牌、退市事件和每日状态快照语义分离。
- [ ] 公司行为和财务修订采用追加版本，不覆盖历史。
- [ ] 旧字段映射中不确定的日期/单位明确标记待核验。
- [ ] Schema 文档与机器可读 registry 一致。
- [x] Registry YAML 解析/结构检查、Arrow 类型映射和表契约检查通过专项自动化测试。

本规范是 Schema 设计基线。实际来源字段映射和接口可用性仍需后续小样本验证；不声称尚未实测的数据源已满足字段要求。


#### 公司行为来源映射规则（D04）

RAW 数据集 `corporate_actions_raw` 以 raw_record_id 为主键，保存 security_code、source、source_endpoint、source_payload_json 和 collected_at。每条来源记录先进入 RAW，再经过 source-specific mapping 生成 NORMALIZED `corporate_actions`；两层均通过 schema registry、Arrow 表契约和 quality validator 后才能发布。

| 来源 | 源字段 | 标准字段 | 转换 |
|---|---|---|---|
| AKShare CNINFO | 派息比例 | cash_dividend_per_share | 源值为每 10 股金额，除以 10，单位 CNY/share |
| AKShare CNINFO | 送股比例 | bonus_share_ratio | 源值为每 10 股股数，除以 10，单位 share/share |
| AKShare CNINFO | 转增比例 | transfer_share_ratio | 源值为每 10 股股数，除以 10，单位 share/share |
| BaoStock | dividCashPsBeforeTax | cash_dividend_per_share | 已是每股税前现金分红，不缩放 |
| BaoStock | dividStocksPs | bonus_share_ratio | 已是每股送股数，不缩放 |
| BaoStock | dividReserveToStockPs | transfer_share_ratio | 已是每股转增数，不缩放 |
| TQCenter Type=1 | Bonus | cash_dividend_per_share | 源值为每 10 股现金分红，除以 10 |
| TQCenter Type=1 | ShareBonus | share_bonus_ratio | 源值为每 10 股合计送转股数，除以 10；不擅自拆分送股/转增 |
| TQCenter Type=1 | Allotment | rights_issue_ratio | 源值为每 10 股配股数，除以 10 |
| TQCenter Type=1 | AllotPrice | rights_issue_price | 配股价，CNY/share，不缩放 |

AKShare 的“实施方案公告日期”映射 announcement_date 和 implementation_announcement_date；“股权登记日/除权日/派息日/股份到账日”分别映射 record_date/ex_date/pay_date/share_credit_date。BaoStock 的 dividPlanAnnounceDate、dividPlanDate、dividRegistDate、dividOperateDate、dividPayDate、dividStockMarketDate 分别映射 plan_announcement_date、implementation_announcement_date、record_date、ex_date、pay_date、bonus_share_listing_date；announcement_date 保持为 implementation_announcement_date 的通用兼容字段。BaoStock 的 dividCashPsAfterTax 不替代税前现金分红字段；dividCashStock 只作为 RAW 描述保留。

TQCenter Type=1 的字段语义已有文档依据并映射到统一模型（参考 [TQCenter 接口说明](https://cms.hxquant.com/?id=63) 与 [字段参考](https://github.com/nickliqian/tdxquant/blob/master/references/market-data.md)）：Bonus/10 为每股现金分红，ShareBonus/10 为合计送转股比例，Allotment/10 为配股比例，AllotPrice 为配股价；Type=11 扩缩股和 Type=15 重新调整仍只保留 RAW，待独立规则核验。Type=1 的 Windows 实际返回值和数值仍需本机小样本核验。

每条标准化记录以源记录内容指纹生成 source_record_id/revision_id，保留来源修订；原始 source_payload 必须留在 RAW 层，不以标准化结果替代。空值保留 null。缺失 ex_date 的计划可入 NORMALIZED，但不得进入 adjustment_factors 计算。


公司行为复权计算必须使用单一来源或先经过明确的跨源事件对账。当前 `calculate_adjustment_factors()` 在同一证券、同一除权日检测到多个来源时默认拒绝计算；调用方可显式指定 source 选用单一来源。此保护用于防止 AKShare 与 BaoStock 同一分红事件被相加两次。跨源一致性报告与自动事件合并尚未完成，不能把来源记录简单 union 后直接计算复权。


TQCenter `get_divid_factors` 的 Type=1 行按接口字段说明映射：`Bonus`（每 10 股现金分红）除以 10；`ShareBonus`（每 10 股送转股）除以 10，写入 `share_bonus_ratio`，不擅自拆分为送股和转增；`Allotment`（每 10 股配股数）除以 10，`AllotPrice` 映射为 CNY/share。Type=11（扩缩股）和 Type=15（重新调整）先保留 RAW，不作为普通分红记录；待取得更详细规则后另行建模。TQCenter Type=1 已有映射，但实际 Windows 返回值仍需本机小样本核验。


公司行为采集的幂等约定：RAW 的 raw_record_id 包含采集批次标识，同一来源记录在不同批次重复观察时保留为不同 RAW 观察；NORMALIZED 的 action_id 稳定标识业务事件，不依赖来源或 revision_id，revision_id 对当前 canonical 字段集做内容指纹。同一业务事件再次采集时更新当前快照中的对应事件；无变化不发布新快照。当前仓库尚无已发布的公司行为生产数据，正式数据首次入库按空库初始化，不迁移此前测试运行产生的临时数据。


本地统一采集入口为 `collect_and_publish_corporate_actions()`：AKShare 按证券发现历史分红；BaoStock 按 start/end 年份逐年查询；TQCenter 使用 Windows 客户端注入的 `get_divid_factors`，按显式日期区间查询。该入口不设置 CI 样本级证券数/行数限制，调用方按证券批次控制本地采集规模；采集完成后统一调用 RAW → NORMALIZED → Parquet/Manifest/Catalog 发布。


## 多数据源与单一事实库（公司行为）

公司行为采用“多源观测、单一事实”的存储语义：

- RAW 层按来源、接口和采集批次保留原始观测，用于审计、重放和追责；RAW 多份记录是来源证据，不是多份业务事实。
- NORMALIZED 层必须跨来源按业务事件归并。同一证券、同一除权事件只能发布一份 canonical fact；来源补充字段写入该事实，来源标识与来源记录 ID 作为 lineage，不得为每个来源各发布一条重复事实。
- 非空字段一致时允许互补合并；非空字段冲突时进入冲突隔离/质量报告，不得按采集先后静默覆盖，也不得把冲突值相加。
- 行情数据可配置单一主来源；公司行为、证券生命周期等事件型数据可多源补充和校验，但下游只消费统一事实。
- DERIVED 复权因子只从已对账的 canonical facts 计算，严禁将多个来源的同一事件重复累计。

公司行为 canonical fact 的身份是业务事件身份及其修订版本，不是 source_record_id。来源变化只更新证据/修订，不应产生一份平行的业务事件。


### Canonical snapshot and revision semantics

NORMALIZED `corporate_actions` is published as a complete current snapshot, not as independent per-source append-only business rows. `action_id` is stable for the business event (security + effective date/plan identity); `revision_id` fingerprints the current canonical field set. When a later source enriches or corrects an event, the new snapshot replaces that event by `action_id`; the previous manifest remains historical lineage. Repeated unchanged pulls do not create a new normalized snapshot. RAW source observations remain append-only evidence. `source_ids_json` and `source_record_ids_json` record corroboration, not additional events. The repository has not published a production corporate-action dataset yet: initialize the first production catalog and snapshot from an empty state; do not migrate or import earlier test-run artifacts.

### 公司行为冲突隔离数据集

- `corporate_actions_quarantine` 保存字段冲突、同源同日多记录歧义、与当前 canonical snapshot 冲突等无法安全发布为业务事实的记录。
- 隔离数据包含 conflict_id、run_id、证券代码（可空）、action_id（可空）、冲突状态、来源列表和完整冲突详情 JSON。
- 每批隔离记录通过 Manifest 关联产生该批 RAW 观察的父 Manifest；隔离记录不是下游复权输入。
- 首次正式入库从空 Catalog 和空 NORMALIZED 快照开始。之前测试运行产生的临时数据不迁移、不导入。

本次 1.3.0 版本新增公司行为冲突隔离数据集 corporate_actions_quarantine；其数据只用于质量审计和人工复核，不进入复权计算。

多源事件归并不能只依赖证券代码和除权日。若多个来源只有相同除权日、但没有可交叉确认的日期字段或经济字段，记录必须进入 insufficient_overlap 隔离，不能把现金分红与送转等不同事件错误拼成一条事实。TQCenter 合计送转比例与其他来源送股/转增比例之和可作为同一经济比较项。

跨来源送转归一化规则：AKShare/BaoStock 分别提供送股与转增比例，TQCenter 可能只提供合计送转比例。跨源对账先比较每股送转总比例；一致时保留可区分送股/转增的拆分字段，并清空聚合字段，避免下游复权重复累计；总比例不一致则隔离。


## D1.8 概念板块数据

概念板块与行业分类是不同的数据域，必须使用独立的 `taxonomy` / `taxonomy_version`，不得把概念代码写入 `industry_code` 或复用行业分类版本。

| 数据集 | 层 | 主键语义 | 时间语义 |
|---|---|---|---|
| `concept_master` | NORMALIZED | taxonomy + version + concept + source | 当前主数据观测，保留 collected_at |
| `concept_member_snapshots` | NORMALIZED | taxonomy + version + concept + member + snapshot_date + source | 来源快照日期、available_at、collected_at |
| `concept_members` | NORMALIZED | taxonomy + version + concept + member + valid_from + source | 仅来源明确的左闭右开业务有效区间 |
| `concept_membership_observations` | DERIVED | taxonomy + version + concept + member + observed_from + source | 从完整快照归并的 snapshot_only 观测区间 |

AKShare Eastmoney 当前概念接口只能生成当前列表和当前成分快照；采集入口强制使用 Asia/Shanghai 当日作为 snapshot_date。不能用查询时指定的任意历史日期给当前成分回填日期。TQCenter 原生接口需 Windows 授权客户端实测。快照差异不能推断精确调入/调出日，PIT 仅返回 `temporal_precision=effective_interval` 的来源证据区间，并按 knowledge cutoff 过滤未来信息。


## CNINFO 风险公告候选（security_event_announcements）

`security_event_announcements` 是公告元数据候选层，不等同于 `security_events` 业务事件层。

- 主键：`announcement_id + query_category`，其中 announcement_id 基于 CNINFO 公告 ID、证券代码和查询类别生成。
- 时间字段：`announcement_date` 是上海时区公告日；`announced_at` 是 UTC 精确公告时间；查询日期范围单独保留。
- 来源字段：保留 CNINFO announcementId、orgId、公告详情 URL 和可选 PDF URL。
- 允许空结果：指定证券/类别/日期范围内没有公告是合法情况。
- 不包含 `event_type`、`effective_date` 或 `end_date`。只有解析原始公告并验证其明确表述后，才能写入 `security_events`。

Schema Registry 版本为 1.9.0，Quality Rules 版本为 1.5.0。


## CNINFO 原始公告文档证据

公告候选的 `document_url` 只允许下载自 `static.cninfo.com.cn` 的 HTTPS PDF。下载器对单份 PDF 限制 20 MiB、单次请求、15 秒超时、无重试，并验证最终重定向主机、Content-Length、PDF magic bytes、SHA-256 和文件大小。已存在的目标文件不会被覆盖。

文本提取使用 pypdf，默认最多 100 页、最多 2,000,000 字符。无可用文本或近似扫描件时返回 `ocr_required`，不自动 OCR、不推测公告内容。提取文本和 PDF 哈希是文档证据；仍不能自动生成 `security_events`，必须独立抽取并复核明确的业务生效日期。


## CNINFO 事件/日期候选提取

`extract_cninfo_event_candidates` 只生成 review-only JSON 候选，不写入 `security_events`。事件类型候选从公告标题中的明确措辞匹配；日期证据从 PDF 提取文本中提取，并保留原文片段、字符位置和上下文。条件性/可能性表述会标记为 `conditional`。

每条候选和日期证据均要求人工复核。候选 CLI 必须核对原始 PDF 与提取文本的 SHA-256/大小、公告 ID/证券代码/来源 URL；审核文件再绑定 PDF 与文本双哈希。输出不包含可直接用于 PIT 的 `effective_date`，不会自动修改 ST 状态、退市状态或 RT 验收台账。


## CNINFO 人工审核与事件晋升

人工审核 JSON 必须绑定 announcement_id、security_code、相同的 document_sha256 与 document_text_sha256、完整且未截断的文本提取状态、reviewer、带时区 reviewed_at，以及唯一 candidate_id 决策。批准事件时必须引用与事件类型语义匹配的 date_evidence_id；条件性标题必须显式确认并填写审核说明。审批器从被引用日期证据生成 effective_date，再调用统一 `normalize_security_events`。

输出仅是待导入的规范化事件 JSON，带 review_id、reviewer、reviewed_at、document_sha256、decision audit，以及 event_id → candidate_id/date_evidence_id/document_sha256/document_text_sha256 的逐事件 provenance；`published=false`，不会写入 Catalog、Parquet 或 RT 验收台账。
