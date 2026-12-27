# B1.1 数据源接口能力盘点

> 盘点日期：2026-12-18。本文记录公开文档可确认的接口和限制；“文档可用”不等于当前账号/客户端可调用，也不等于历史数据覆盖已验收。TQCenter 真实接口测试需要 Windows + 已授权客户端环境，本次未运行真实采集。

## 1. 来源策略

| 来源 | 定位 | 优先级 | 当前状态 | 使用原则 |
|---|---|---:|---|---|
| TQCenter | 主行情和通达信分类数据 | 1 | 文档已盘点，真实接口待验证 | 首选；以本地 tqcenter 模式为主，先验证本地数据覆盖和单位 |
| AKShare | 可配置补充数据源 | 2 | 文档已盘点，真实接口待验证 | 用于补充行情、公司行为、财务和公告/股东数据；逐接口验证可用性 |
| BaoStock | 参考/交叉核验和已有生命周期数据 | 3 | 已有旧采集器，完整覆盖待验证 | 不作为主数据源；不依赖其单一结果判断退市完整性 |
| 巨潮资讯 | 官方公告证据 | 1（事件核验） | PDF/结构化公告能力待专项验证 | 重点用于公司行为、风险事件、财报更正和股东行为的证据链 |
| 上交所/深交所/北交所 | 官方规则、公告和上市状态核验 | 1（官方核验） | 接口/历史批量获取方式待专项验证 | 作为权威核验来源；公告原件保留，不只保存解析文本 |

不使用 Tushare。

## 2. TQCenter（主来源）

### 2.1 已确认接口

| 数据域 | 接口 | 文档可确认能力 | 关键限制/待核验 |
|---|---|---|---|
| 股票/指数/板块日线 | `get_market_data` | 按证券列表、周期和时间区间取 OHLCV/Amount；可选不复权/前复权/后复权 | 本地 tqcenter 模式依赖客户端盘后已下载数据；需分批取数；分钟数据受 Level2 和客户端下载范围约束 |
| 证券基础信息 | `get_stock_info`、`get_stock_list` | 单证券扩展信息、按分类取证券列表 | `get_stock_info` 不是完整历史主表；需确认沪深北证券类别参数和退市证券保留情况 |
| 交易日历 | `get_trading_dates` | 指定市场和日期范围返回交易日 | 文档当前注明 market 暂固定为 SH，且依赖客户端下载上证指数盘后数据；不能直接假设已覆盖 SZ/BJ |
| 板块/行业成分 | `get_sector_list`、`get_stock_list_in_sector`、`get_relation` | 获取通达信板块和板块成分 | `get_stock_list_in_sector` 支持板块指数/自定义板块，不支持系统“全部A股/沪深A股”等列表；自定义板块依赖本地客户端 |
| 公司行为/复权 | `get_divid_factors`、`get_market_data` 的 `ForwardFactor` | 可取除权除息/复权因子相关信息；不复权行情可返回 ForwardFactor | 我们仍以未复权行情为基础，自行按公司行为计算复权；需样本核对字段定义、除权日和历史修订 |
| 财务 | `get_financial_data`、`get_financial_data_by_date` | 可按股票、字段和日期获取专业财务数据 | 需客户端预先下载专业财务数据；字段名需按通达信定义；文档说明空值可能返回 0，必须区分真实零值和缺失值 |
| 涨跌停 | `get_zdt_data` | 提供涨跌停相关数据 | 需确认历史日期覆盖、证券范围和字段语义 |
| 股本 | `get_gb_info`、`get_gb_info_by_date` | 获取股本相关数据 | 需确认历史时点口径、单位和修订行为 |
| 日线资金统计 | `get_exday_data` | 单证券资金分档数据 | 需要专业分析权限；金额字段为万元，成交量字段为手，不能直接与标准化 CNY/股混用 |

### 2.2 关键环境限制

- 指数日线已提供原生适配：默认调用 `tq.get_market_data(field_list=[], stock_list=[index_code], period="1d", dividend_type="none", fill_data=False)`，把返回的字段 DataFrame 转换为按交易日排列的记录；若用户有自定义包装，可通过 `--tqcenter-callable` 覆盖。
- TQCenter `get_market_data` 返回字段为 DataFrame 映射，官方说明的行列方向与示例显示存在差异；适配器同时兼容代码位于列或索引两种方向。

- tqcenter 本地模式依赖 Windows 通达信客户端及其策略运行环境，运行前需初始化 `tq.initialize(...)`。
- 本地模式可获取的数据受客户端已下载的盘后数据范围影响；分钟数据还受 Level2 权限影响。
- 官方文档同时存在成交量单位表述差异：部分策略说明写“手”，当前行情接口说明写“最小交易单位（股票为股）”。成交额在行情接口文档中明确为万元。**成交量单位必须通过具体证券/指数样本与交易所/AKShare数据实测确认，不能只凭旧示例写死。** TQCenter 指数采集 CLI 不提供默认单位，必须显式指定 `share`/`lot` 和 `CNY`/`10k_CNY`，防止未核实的默认值污染标准化数据。指数分钟线成交量是成交额的 1/100，不代表真实指数成交量，因此本项目只接入指数日线。
- 行情金额标准化：若确认源字段单位为万元，转换为 CNY 元需乘以 10,000；保存原始值和原始单位信息。
- 不将 tqserver/tdxaidata 能力直接等同于本地 tqcenter；两种模式的接口覆盖、数据来源和权限不同。

## 3. AKShare（补充来源）

### 3.1 优先调查接口

| 数据域 | 候选接口 | 可用方向 | 主要限制/注意事项 |
|---|---|---|---|
| 沪深京证券列表/快照 | `stock_zh_a_spot_em`、`stock_info_a_code_name`、`stock_info_bj_name_code`、`stock_info_sh_name_code`、`stock_info_sz_name_code` | 当前证券列表、基础代码/名称、实时快照 | 当前列表不能替代历史生命周期主表；需分别验证沪深北和退市证券 |
| 历史股票日线 | `stock_zh_a_hist_em` | 单证券、日/周/月历史行情；支持不复权/前复权/后复权参数 | 当前 AKShare 接口命名已变化；旧 `stock_zh_a_hist` 在 1.20.46 起更名为 `stock_zh_a_hist_em`，不要照搬旧教程 |
| 指数日线 | `index_zh_hist_em`（1.20.44 起由 `index_zh_a_hist` 改名） | 东方财富指数历史日/周/月行情；指定指数和日期范围 | 不传复权参数；成交量单位为手，成交额单位为元；需按具体指数确认代码和历史起始日期 |
| 公司行为 | `stock_dividend_cninfo`、`stock_fhps_em` 等 | 分红送转方案和公告相关字段 | 不同接口覆盖阶段不同；需拆分预案、股东大会、实施、除权和派息状态 |
| 财务报表 | `stock_financial_report_sina` 及当前利润表/资产负债表/现金流量表接口 | 三大报表及财务摘要 | 必须核公告日期、报告期、合并口径、更正版本和 PIT 可用时间 |
| ST/退市 | `stock_info_sh_delist`、`stock_info_sz_delist` 等 | 交易所退市资料；可辅助建立退市事件 | 退市列表不是完整 ST 历史事件；北交所历史覆盖需单独确认 |
| 股东行为 | `stock_zh_a_gdhs_detail_em`、股东增减持/质押/解禁相关接口 | 股东人数、增减持、质押、解禁候选数据 | 逐接口核验公告日期、执行日期、股东身份、数量单位和历史覆盖 |
| 行业/概念 | `stock_board_industry_*`、`stock_board_concept_*` | 行业/概念板块列表、成分和历史行情候选 | 行业分类体系和版本不统一；概念板块不能等同于标准行业分类 |

### 3.2 版本与接口名管理

- AKShare 官方仓库说明，1.20.41–1.20.54 对大量接口统一命名；例如 `stock_zh_a_hist` 更名为 `stock_zh_a_hist_em`，`index_zh_a_hist` 更名为 `index_zh_hist_em`（1.20.44）。
- 适配器实现前必须检查当前安装版本的接口名；可用 `ak.search(...)` 和 `ak.renamed_info(old_name)` 辅助发现变更。
- 不允许仅凭旧教程复制接口名；将 AKShare 版本、接口名、参数和字段快照写入采集 Manifest。`index_zh_hist_em` 不含 `adjust` 参数，指数历史点位直接按原始返回使用；其成交量为手，成交额为元。
- AKShare 数据源可能依赖上游网站页面/API变化；接口存在不代表请求稳定或历史覆盖连续。


### 3.3 指数历史成分与权重

| 来源 | 接口 | 日期能力 | 当前定位 |
|---|---|---|---|
| TQCenter | `get_index_stocks(index_symbol, date=None)`、`get_index_weight(index_symbol, date=None)` | 文档支持指定日期查询成分和权重 | 历史快照主候选；需 Windows 客户端实测历史日期覆盖、返回字段和更新日语义 |
| BaoStock | `query_hs300_stocks(date)`、`query_sz50_stocks(date)`、`query_zz500_stocks(date)` | 支持指定日期，按每周更新日返回历史快照 | 仅覆盖沪深300、上证50、中证500；可作为独立历史交叉来源 |
| AKShare | `index_stock_cons_csindex(symbol)`、`index_stock_cons_weight_csindex(symbol)` | 当前文档接口无日期参数，返回数据带一个成分日期 | 只作为最新快照/权重补充，不能将当前成分冒充历史成分 |

- 统一先保存来源快照：`index_code`、`snapshot_date`、`source_update_date`、`security_code`、`security_name`、`weight`、`source`、`collected_at`。
- 不把查询日期直接等同于成分生效日期；保留来源返回的更新日期，待核验后再构建 `[valid_from, valid_to)` 历史区间。
- BaoStock 的历史成分按周更新；TQCenter 日期参数的真实可回溯范围仍需有界验证。AKShare 最新快照不能补足历史成分缺口。

## 4. BaoStock（参考来源）

| 数据域 | 接口 | 已知能力 | 限制 |
|---|---|---|---|
| 证券主数据/生命周期 | `query_stock_basic` | 代码、名称、上市日期、退市日期、类型、状态 | 历史证券完整性和北交所覆盖需独立核验 |
| 历史行情 | `query_history_k_data_plus` | 日/周/月及分钟 K 线；不复权/前复权/后复权 | 日线和分钟线字段集合不同；量额单位需核对 |
| 交易日历 | `query_trade_dates` | 交易日历 | 市场范围和历史完整性待验证 |
| 公司行为/复权 | `query_dividend_data`、`query_adjust_factor` | 分红和复权因子参考 | 不作为我方自算复权因子的唯一依据 |
| 行业 | `query_stock_industry` | 股票所属行业 | 历史行业变更时间点未必完整 |

BaoStock 的已有数据可用于交叉核验，但不能把返回行数当成全市场覆盖证明。

## 5. P0/P1 数据域来源建议

| 数据域 | 主来源建议 | 补充/核验 | 首个实测任务 |
|---|---|---|---|
| D01 证券主数据与生命周期 | TQCenter `get_stock_list` + AKShare 证券列表 | BaoStock、交易所退市资料 | 沪深北各抽样；含已退市证券；对齐上市/最后交易/终止上市/摘牌日期语义 |
| D02 交易日历 | TQCenter `get_trading_dates` | AKShare、交易所官方日历 | 检查 SH/SZ/BJ 是否均可取；节假日和临时调整逐项核对 |
| D03 股票日线 | TQCenter `get_market_data` | AKShare `stock_zh_a_hist_em` | 10 只股票、限定日期；核价、成交量单位、成交额万元换元、停牌日处理 |
| D03 指数日线 | TQCenter `get_market_data` | AKShare `index_zh_hist_em`、BaoStock `query_history_k_data_plus` | 沪深300、中证500、中证1000、上证指数、深证成指、创业板指、北证50 抽样 |
| D04 公司行为 | TQCenter `get_divid_factors` + 公告证据 | AKShare、巨潮资讯、交易所 | 现金分红、送转、配股各抽样；核公告日/股权登记日/除权日 |
| D05 ST/退市事件 | TQCenter 历史能力待验证 | AKShare、交易所公告、巨潮资讯 | ST/*ST 实施、撤销、变更、退市风险、终止上市分别抽样；不能用当前 ST 标记替代历史事件 |
| D06 财务 | TQCenter 专业财务 + AKShare 报表接口 | 巨潮资讯公告 | 三表报告期、公告时间、更正版本和 PIT 字段对齐 |

## 6. 需明确验证的问题

1. TQCenter `get_market_data` 在当前 tqcenter 客户端模式下，沪深北股票、指数和板块日线的实际历史起始日期及下载缺口。
2. TQCenter 成交量单位在当前版本中的实际返回口径（股/手）；成交额按万元转 CNY。
3. `get_trading_dates` 是否仅能返回 SH；SZ/BJ 日历需由其他接口或官方日历补齐。
4. TQCenter `get_stock_list` 能否返回已退市证券，以及不同分类参数对沪深北和基金/指数的筛选行为。
5. TQCenter `get_divid_factors` 返回的字段、因子方向、除权日有效区间和修订处理。
6. AKShare 当前安装版本的接口名与历史接口变更；不将旧文档中的接口名称直接用于新代码。
7. AKShare 退市数据的北交所覆盖，以及 ST 实施/撤销历史是否存在可靠、连续的可机读接口。
8. 财务和股东类接口的公告时间、单位、历史修订和缺失语义。

## 7. 官方参考文档

- 通达信 TQ 平台能力概览：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/
- TQCenter 历史行情 `get_market_data`：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10g60jt68sc.html
- TQCenter 交易日历 `get_trading_dates`：https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10q7i3702rk.html
- TQCenter 证券基本信息 `get_stock_info`：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10jj7r7jol4.html
- TQCenter 板块成分 `get_stock_list_in_sector`：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhttn72svo/mindoc-1h10r92mchgug.html
- TQCenter 专业财务 `get_financial_data`：https://help.tdx.com.cn/quant/docs/markdown/TdxQuant.md/mindoc-1h10m001ic888.html
- TQCenter 更新说明：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/TdxQuantVersion.html
- AKShare 指数历史行情及最新成分接口文档：https://github.com/akfamily/akshare/blob/main/docs/data/index/index.md
- TQCenter 指数、行业和概念成分接口：`get_index_stocks` / `get_index_weight`，见通达信官方 TQ 文档：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1hho7blr2j340/mindoc-1hhoaleti08f0/mindoc-1hhob9ldbiqak.html
- BaoStock 历史指数成分接口：`query_hs300_stocks(date)` / `query_sz50_stocks(date)` / `query_zz500_stocks(date)`，见 API 参考文档：https://github.com/lzwme/finance-quant-skills/blob/main/skills/baostock/references/markdown/pythonAPI.md
- AKShare 指数历史行情 `index_zh_hist_em` 文档：https://github.com/akfamily/akshare/blob/main/docs/data/index/index.md
- AKShare 官方更新日志（1.20.44 接口更名）：https://github.com/akfamily/akshare/blob/main/docs/changelog.md
- AKShare 官方仓库及接口重命名说明：https://github.com/akfamily/akshare
- AKShare 接口检索/旧名称迁移说明：https://github.com/akfamily/akshare/blob/main/docs/search.md
- BaoStock Python API 文档：https://github.com/baostock/baostock/blob/master/docs/pythonAPI.md

## 8. 本次盘点范围

- **完成**：公开接口文档检索、接口候选整理、来源定位、已知限制和 P0/P1 首轮验证顺序。
- **未执行**：未调用 TQCenter、AKShare、BaoStock 实际接口；未下载全市场数据；未将来源状态改为 validated；未触发数据采集工作流。
- **下一步**：B1.2 证券主数据采集前，先用 TQCenter 和 AKShare 做有界证券列表样本测试；BaoStock 只作对照。


## Historical index constituent snapshots

- Added a provider-neutral `index_constituent_snapshots` NORMALIZED dataset. Its primary key is `(index_code, snapshot_date, security_code, source)`, retaining multiple source observations without silently selecting a winner.
- `snapshot_date` means the date requested/collected; `source_update_date` is populated only when the provider explicitly reports an update date. They are never conflated.
- BaoStock adapter supports only its documented historical snapshots for CSI 300, SSE 50 and CSI 500, preserving `updateDate`.
- AKShare adapter is explicitly current-snapshot-only; it has no historical date argument and must not be used to reconstruct past membership.
- TQCenter adapter is injected-callable based so Linux fixtures can validate normalization and contracts without a Windows client. Native Windows verification remains deferred; no fixture is recorded as live-source validation.
- Weights are nullable and stored as provider-reported numeric values pending source-unit verification. Do not convert them to valid-from/valid-to intervals until update-date semantics are validated.
- Unit tests cover date semantics, duplicate/empty rejection, weight validation, BaoStock support boundaries and TQCenter fixture injection.

- AKShare CSI constituent APIs are current-snapshot-only. The adapter rejects historical query dates and labels the snapshot with the current Asia/Shanghai collection date; it must not be used to reconstruct past index membership.


## Concept-board source capability (D1.8)

The source registry now exposes a separate `concepts` domain for AKShare and TQCenter. BaoStock is not registered as a concept provider.

| Provider | Candidate interface | Safe current interpretation | Historical boundary |
|---|---|---|---|
| AKShare | `stock_board_concept_name_em()` | Current Eastmoney concept list | No historical taxonomy/effective-date claim |
| AKShare | `stock_board_concept_cons_em(symbol=...)` | Current constituents for one selected concept | Snapshot only; no historical membership reconstruction |
| TQCenter | `get_sector_list`, `get_stock_list_in_sector` | Candidate board list/member calls through explicit injected mapping | Native Windows behavior and board-type semantics must be verified |
| BaoStock | No concept-history adapter registered | Not used as a concept source in this milestone | No inferred capability |

AKShare candidate calls are isolated in the concept adapter and must be confirmed against the installed AKShare version with a bounded sample before any RT item is upgraded. Industry and concept taxonomies are not interchangeable.


## CNINFO security-risk announcement candidates (D3.5.1)

CNINFO's announcement search exposes distinct categories for `风险提示`, `特别处理和退市`, and `退市整理期`. The current adapter uses the official CNINFO stock-code/orgId mapping and one `hisAnnouncement/query` page for one security, one category and at most seven calendar days. It caps `pageSize` at 30, performs no automatic pagination or retry, and reports truncation when the upstream total exceeds the returned page. The normalized dataset is announcement metadata only: title, publication date/time, source record ID, detail URL and optional PDF URL.

**Important semantic boundary:** an announcement candidate is not a confirmed ST/*ST or delisting event. The adapter does not infer `event_type`, `effective_date`, or `end_date` from a title. Those require reading and validating the original announcement document and extracting the explicitly stated business effective date. The source is marked unverified until bounded live samples and original-document checks are completed.


### CNINFO 原始公告 PDF 证据（D3.5.2）

- 单份 PDF 下载只允许 `static.cninfo.com.cn` HTTPS 域名；检查最终 URL，禁止跨域重定向。
- 默认上限 20 MiB、单请求、15 秒超时、无自动重试；验证 Content-Length、PDF 文件头、SHA-256 和文件大小。
- pypdf 文本提取默认限制 100 页/2,000,000 字符；扫描版或无文本文件标记 `ocr_required`，不自动 OCR。
- PDF 与文本输出不可覆盖既有文件；提取报告不嵌入全文，只记录哈希、字节数、页数与提取状态。
- 文本提取不是业务事件识别；不得从标题推断风险警示类型或有效日期。


### CNINFO 事件候选规则提取（D3.5.3）

标题规则可识别风险警示实施/撤销/变更、停牌/复牌、进入退市整理期和终止上市等候选；正文日期规则只提取明确年月日，并附带原文上下文与字符位置。可能、拟实施、事先告知等措辞标记为 conditional。候选始终要求人工复核，不能自动转成 PIT 生效事件。


## TQCenter-first upgrade baseline (2026-12-19)

本项目将 TQCenter **本地模式**设为主要数据来源；AKShare 为补充和交叉验证来源，BaoStock 仅在其实际覆盖的数据域补充/核验，交易所与巨潮资讯用于官方证据。该优先级不代表 TQCenter 数据未经核验即可视为权威。TQServer/tdxaidata 的能力不得映射为本地 tqcenter 能力。

### 当前可作为 T0 盘点起点的接口

| 接口 | 数据域 | 当前证据状态 | 尚需确认 |
|---|---|---|---|
| `get_stock_list` | 证券列表 | 仓库既有能力矩阵有记录 | 参数、市场/证券类别覆盖、退市证券范围 |
| `get_stock_info` | 单证券基础资料 | 已查阅官方字段文档 | 字段值空值语义、时间语义、证券类型差异 |
| `get_stock_info_batch` | 批量基础资料 | 已查阅官方字段文档 | 批量上限、字段筛选、不同证券类型字段覆盖 |
| `get_market_data` | 股票/指数/板块行情 | 仓库既有适配和文档记录 | 本地缓存范围、成交量单位、日期范围和复权参数 |
| `get_trading_dates` | 交易日历 | 仓库既有文档记录 | 当前 market 参数限制及 SH/SZ/BJ 覆盖 |
| `get_divid_factors` | 公司行为/复权相关数据 | 仓库既有文档记录 | 原始字段、事件类型、修订语义及历史覆盖 |
| `get_gb_info` / `get_gb_info_by_date` | 股本 | 仓库既有文档记录 | 历史时点含义、单位、日期覆盖和本地缓存依赖 |
| `get_financial_data` / `get_financial_data_by_date` | 财务 | 仓库既有文档记录 | 字段字典、报告期/公告时间、空值和修订语义 |
| `get_sector_list` / `get_stock_list_in_sector` / `get_relation` | 板块和成员 | 仓库既有文档记录 | 板块类型、taxonomy、历史快照和生效日期能力 |
| `get_zdt_data` | 涨跌停 | 仓库既有文档记录 | 历史日期、字段定义、证券覆盖和权限 |
| `get_exday_data` | 个股资金统计 | 仓库既有文档记录 | 权限、单位、历史日期和字段口径 |

`get_more_info`、`get_more_info_batch`、`get_scjy_value`、`get_gpjy_value`、`get_bkjy_value` 等接口作为调查候选，不在官方本地模式文档、参数和返回结构完成核对前视为已确认能力。接口清单以 [TQCenter 升级方案](tqcenter-upgrade-plan.md) 的状态登记为准。

### 重要边界

- `get_stock_info_batch` 的当前状态字段（如 ST 标记）只能作为当前属性候选，不能代替历史风险事件；退市历史事件当前暂缓。
- 原始行情统一使用未复权数据；通达信 `ForwardFactor` 非必需，不作为自有复权计算输入，只可在低成本且口径明确时作为可选对账证据。
- 自有复权因子由标准化公司行为计算；动态复权区分 `adjustment_as_of` 与 `knowledge_cutoff`。
- 所有快照保留 `snapshot_date`；只有来源明确提供业务生效日期，才生成 `valid_from/valid_to`。
- 文档可确认、离线适配完成、Windows 本地真实接口通过、历史覆盖通过、业务一致性通过必须分别标记。
- 本轮不新增指标/公式引擎；所有指标和因子由 AShareData 自行计算。
- TQCenter 本地模式需要 Windows 客户端及其本地缓存/权限，Linux fixture 只能验证适配契约，不能作为真实数据验收。


## 9. TQCenter 本地模式升级实现进度（2026-12-19）

本节以代码实现状态更新前述候选能力表，详细接口/字段/Schema 对照见 [TQCenter 本地模式接口与代码盘点](tqcenter-interface-inventory.md)。

- 新增 get_stock_info_batch native adapter：每次只允许 1..10 个显式证券代码，保留 RAW 字段；标准化 security_master 仅吸收代码、名称、上市日期。批量接口文档：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hlnuonsp0amo.html
- 新增 get_trading_dates native adapter 和本地 CLI 入口；官方文档固定 SH，依赖本地下载上证指数 999999 盘后数据，不能代替 SZ/BJ 或完整闭市日历。
- 新增股票 get_market_data native 采集入口，复用指数日线字段 DataFrame 提取器；仍明确使用 dividend_type=none。股票日线与指数日线 TQCenter CLI 均要求显式提供成交量/成交额单位，禁止默认猜测。
- 新增共享的懒加载 TQCenter 客户端初始化模块；普通 import、fixture 和 CI 不启动 Windows 客户端。
- get_divid_factors 已支持 native lazy client 和注入 callable；生产 Pipeline 可直接选择 TQCenter，并按每批最多 10 只证券分组。DataFrame Date 索引提取已修复。
- 所有上述新增功能目前只有离线适配/fixture 证据；Windows 原生验证、历史覆盖和业务一致性均未通过。


### 9.1 T2 股本接口文档补充

官方本地模式文档进一步确认：

- [get_gb_info](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h3ru0b1tssrc.html)：单证券 + 升序日期数组 + count，返回 Date/Zgb/Ltgb。
- [get_gb_info_by_date](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hc4303vsv1fk.html)：按开始/截止日期返回 Date/Zgb/Ltgb 日频序列，要求本地先下载该证券日 K 线。

文档未注明 Zgb/Ltgb 单位，也未说明历史修订和历史起始覆盖。按日返回的相同股本值不能解释成每天都发生一次股本变更。T2 必须先做一只证券、窄日期范围的单位和日期语义核验，再设计股本历史 Schema。


### 9.2 TQCenter 股本历史 RAW 适配（2026-12-19）

- get_gb_info_by_date 与 get_gb_info 已新增 RAW 适配器，输出保留 Date/Zgb/Ltgb 原始 payload。
- 每次请求限制 1..10 个显式证券代码；日期范围、日期列表、重复日期、数值有效性和 max_rows 均有离线边界校验。
- 本地人工 smoke 限定单证券和最多 31 个自然日。get_gb_info_by_date 依赖本地对应证券日 K 线。
- Zgb/Ltgb 单位未在官方文档明确，本轮不做转换，不新增 NORMALIZED Schema，不声称历史覆盖已验证。


### 9.3 TQCenter 证券主数据 RAW→NORMALIZED 本地批次入口

- 新增 scripts/collect_security_master.py，显式接收代码列表/文件，不自动调用全市场证券列表。
- 每批最多 10 只证券；每批发布 RAW JSONL/Manifest 与 NORMALIZED Parquet/Manifest，NORMALIZED parent_manifest_ids 绑定 RAW。
- 相同 snapshot/run_id 重跑复用已有结果；不会覆盖 Parquet，也不会在 GitHub Actions 触发真实 TQCenter 调用。
- 仍未在 Windows 客户端验证 get_stock_info_batch 字段、历史证券覆盖及空值语义。


### 9.4 TQCenter 专业财务数据 RAW 接入

- get_financial_data 已新增 RAW adapter；官方接口要求 field_list 非空，且客户端先下载专业财务数据包。
- report_type 支持 announce_time 和 tag_time；记录同时保留 announcement_date 和 report_period，默认 PIT 路径按公告日期过滤。
- FN 字段值保留原样。官方文档说明空值以 0 返回；字段单位因指标而异，当前不统一换算。
- get_financial_data_by_date 不带公告日期/报告期字段，暂不用于 PIT；available_at 需等公告时刻语义明确后再填。
- 新增人工 smoke 限制单证券、367 天、100 行；GitHub CI 不请求真实 TQCenter。


TQCenter T3 专业财务 RAW 适配离线回归：Batch CI Run #49，456 passed、0 failed、3 warnings。该证据不包含 Windows TQCenter 专业财务包下载或真实数据核验。


### 9.5 TQCenter 行业/概念当前成分快照

- get_stock_list_in_sector 本地模式文档明确 block_type=0/list_type=1，可返回板块当前成员代码和名称。
- 适配器只接受显式且预先核验的 block_code；每批最多 10 个 block。文档警告不支持代码可能回退到自选股，因此必须人工核验单 block smoke。
- 输出 temporal_precision=snapshot_only，后续映射现有行业/概念快照表，不写历史 valid_from/valid_to。
- get_sector_list 详细参数/返回结构仍未确认，暂不自动发现分类目录。


TQCenter 当前成员快照已接入现有行业/概念采集脚本：industry 使用 tdx_industry，concept 使用 tdx_concept；native 模式要求调用方传入经 get_sector_list 核验的 block code 列表，限制 10 个 block，并将 snapshot_date 限制为当天。RAW→NORMALIZED 复用现有 schema 和 Manifest lineage。


TQCenter T4 行业/概念快照适配离线回归：Batch CI Run #50，462 passed、0 failed、3 warnings；真实 Windows TQCenter block code 和返回成员尚未核验。


### Windows TQCenter Evidence Collector

新增 Windows 端真实接口证据采集工具及三个 profile。当前代码/配置已提交，尚未执行真实 Windows 请求；数据包交付后再验收接口字段、单位、覆盖和业务一致性。


#### TQCenter security-master normalization guardrails (2026-12-22)
- `get_stock_info_batch` RAW rows retain native fields; requested fields are checked per returned security. Missing requested fields fail the batch instead of silently publishing partial records.
- Provider `Code` is validated against both the requested six-digit code and exchange suffix. A matching numeric code with a conflicting exchange is rejected.
- `IsSTGP` and `IsQuitGP` remain native current-state attributes; neither is promoted to historical lifecycle or list-status evidence.
- TQCenter security type remains `unknown` unless a separately validated classification mapping is supplied. Do not infer `stock` merely because the record came from the stock-info endpoint; mixed instrument coverage and `HSStockKind` semantics still require Windows evidence.
- The 1..10 explicit-code batch bound remains an implementation safety bound, not a claim about the vendor's documented maximum. Full-market enumeration remains a separate, not-yet-validated workflow.
