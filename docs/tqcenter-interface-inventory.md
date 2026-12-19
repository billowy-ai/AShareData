# TQCenter 本地模式接口与代码盘点

> 更新日期：2026-12-19  
> 分支：future  
> 范围：仅通达信 Windows 客户端的 TQCenter 本地模式；不将 TQServer / TdxAiData 能力计入。

## 1. 本轮代码改造结果

| 接口 | 官方本地模式文档 | 当前代码入口 | 数据集/用途 | 当前状态与边界 |
|---|---|---|---|---|
| get_stock_info_batch | [批量获取股票基本信息](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hlnuonsp0amo.html) | collection/security_master.py：fetch_tqcenter_stock_info_batch、TQCenterBatchSecurityMasterCollector；scripts/collect_security_master.py | security_master RAW → NORMALIZED | 新增 1..10 代码适配器和本地批次发布 CLI；每批 RAW→NORMALIZED 并绑定 Manifest lineage；Windows 实测未做 |
| get_stock_info | [获取证券基本信息](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10jj7r7jol4.html) | 暂无独立 native collector | 与批量接口字段相近 | 文档已确认；批量接口优先，单只接口暂不重复实现 || get_stock_info | [获取证券基本信息](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10jj7r7jol4.html) | 暂无独立 native collector | 与批量接口字段相近 | 文档已确认；批量接口优先，单只接口暂不重复实现 |
| get_stock_list | [TQCenter 版本更新说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/TdxQuantVersion.html)提及分类扩展 | 暂无 native collector | security universe discovery | 官方更新记录提到该接口，但本轮未找到可核对的本地模式详细参数页；TdxAiData/tqserver 示例不作为本地模式调用契约。暂不假设 market='5' 等参数，需 Windows 有界实测或本地模式专页确认 || get_stock_list | [TQCenter 版本更新说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/TdxQuantVersion.html)提及分类扩展 | 暂无 native collector | security universe discovery | 官方更新记录提到该接口，但本轮未找到可核对的本地模式详细参数页；TdxAiData/tqserver 示例不作为本地模式调用契约。暂不假设 market='5' 等参数，需 Windows 有界实测或本地模式专页确认 |
| get_sector_list | [TQCenter 数据能力说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/)；[版本更新说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/TdxQuantVersion.html) | 暂无 native adapter | industry/concept/style block catalog | 官方能力页确认支持行业/概念/风格板块；更新记录提到 list_type，但本轮未找到完整参数/返回结构页；不猜测参数 | 
| get_stock_list_in_sector | [获取板块成份股](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhttn72svo/mindoc-1h10r92mchgug.html) | collection/sector_membership.py：fetch_tqcenter_sector_members、TQCenterSectorMembershipCollector | sector_membership_raw → industry_member_snapshots / concept_member_snapshots | 已新增显式 block_code RAW snapshot adapter；block_type=0、list_type=1；必须由调用方用本地 get_sector_list 预先核验 block_code；不支持代码可能回退自选股；只代表当前快照，不是历史有效区间 |
| get_market_data（日线） | [获取K线数据](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10g60jt68sc.html) | collection/index_daily.py：fetch_tqcenter_index_daily_bars；collection/daily_bars.py：fetch_tqcenter_daily_bars、tqcenter_native_collector | index_daily、stock_daily | 股票日线新增 native 调用入口，复用同一市场数据响应提取；明确 dividend_type=none。成交量/成交额单位必须由本机版本实测确认并显式传入 |
| get_trading_dates | [获取交易日列表](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10q7i3702rk.html) | collection/calendar.py：fetch_tqcenter_trading_dates | trade_calendar_raw | 新增 native 入口；文档当前固定 SH，需要本地预先下载上证指数 999999 盘后数据；只提供开市日观测，不提供闭市日证据 |
| get_divid_factors | [获取分红送配数据](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10hsiat36k4.html) | collection/corporate_actions.py：fetch_tqcenter_dividend_factors、TQCenterDividendCollector；corporate_actions_pipeline.py：TQCenterCorporateActionAdapter | corporate_actions_raw | 已支持 native lazy client 和注入 callable；Pipeline 自动按每批最多 10 只证券分组；修复 DataFrame Date 索引提取。字段 Type/Bonus/AllotPrice/ShareBonus/Allotment 仍需实测核验业务语义 |
| get_gb_info | [每日股本数据](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h3ru0b1tssrc.html) | collection/share_capital.py：fetch_tqcenter_share_capital_on_dates | share_capital_raw | 已实现选定日期 RAW 查询；升序 date_list + count；单位未注明，保留供应商值，不做单位转换 |
| get_gb_info_by_date | [按时间段获取股本数据](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hc4303vsv1fk.html) | collection/share_capital.py：fetch_tqcenter_share_capital_by_date、TQCenterShareCapitalCollector | share_capital_raw | 已实现有界 RAW 日期区间查询；依赖本地对应证券日 K 线；单位、历史覆盖边界和历史修订仍待实测 |
| get_financial_data | [专业财务数据](https://help.tdx.com.cn/quant/docs/markdown/TdxQuant.md/mindoc-1h10m001ic888.html) | collection/financial_data.py：fetch_tqcenter_financial_data、TQCenterFinancialDataCollector | financial_statements_raw | 已新增 RAW 适配；显式字段 FN 列表、1..10 证券、announce_time/tag_time；需先在客户端下载专业财务数据包。零值空值语义与单位暂不转换 |\n| get_financial_data_by_date | [指定日期专业财务数据](https://help.tdx.com.cn/quant/docs/markdown/TdxQuant.md/mindoc-1h10mdt617qss.html) | 暂无适配器 | financial_statements_raw | 返回单期指标但无 announce_time/tag_time，不足以单独构建 PIT；暂不接入 NORMALIZED |
| get_relation / 板块接口 | 本轮未完成本地模式文档核验 | 现有行业/概念适配器不等于 TQCenter native 已接入 | industry / concept snapshots | T4 调查项；taxonomy 独立版本化，不能把板块快照伪装成历史有效区间 |

## 2. 本轮代码改动

- 新增 collection/tqcenter_client.py，统一懒加载和初始化本地 TQCenter 客户端；导入模块和普通 CI 不连接 Windows 客户端。
- security_master.py 新增 get_stock_info_batch native adapter 和 TQCenterBatchSecurityMasterCollector。限制每次 1..10 个显式证券代码；拒绝缺失、额外、重复、身份不匹配和 ErrorId 非零记录；保留供应商字段。
- daily_bars.py 新增 native TQCenter 股票日线入口，复用 index_daily.py 的 get_market_data 响应解析逻辑。
- collect_daily_bars.py 支持无自定义 callable 时使用 native TQCenter；TQCenter 成交量和成交额单位不再有默认值，必须显式指定。
- calendar.py 新增 native TQCenter 交易日入口；collect_trade_calendar.py 支持本地 native 调用，也保留注入 callable 以便离线测试。
- smoke_akshare_security_master.py 增加 TQCenter 单证券手动 smoke 选项；采集范围仍严格为一个证券代码。
- 新增离线测试覆盖批量证券边界、TQCenter 日线适配入口、交易日历参数契约和股本 RAW 日期/字段边界。
- 新增 get_gb_info / get_gb_info_by_date RAW 适配器和单证券、31 自然日以内的手动 Windows smoke；Zgb/Ltgb 原值保留，不推断单位。
- get_divid_factors 已加入共享客户端 native 路径，生产 Pipeline 可直接选择 tqcenter 并按每批最多 10 只证券分组；DataFrame 的 Date 索引会在 RAW 映射前恢复。

## 3. Schema 复用结论

本轮没有新增 Schema，优先复用现有：

- security_master：证券代码、名称、交易所、上市日期和基础生命周期字段。
- stock_daily：未复权个股日线。
- index_daily：未复权指数日线。
- trade_calendar：统一市场交易日历；TQCenter SH-only 观测不能单独推断 SZ/BJ 或闭市日。
- corporate_actions_raw / corporate_actions / adjustment_factors：公司行为证据、归一事件和自有派生复权因子。

get_stock_info_batch 返回的大量股本、财务摘要、股东人数、ST/资格、行业地域字段暂时只保留在 RAW 原始记录，不塞入 security_master。后续按数据时间语义分别设计证券属性快照、财务报告期数据、股本历史和行业分类数据。尤其 J_gdrs、J_HalfYearFlag 等字段尚不能仅凭字段名确定可用时间和 PIT 语义。

## 4. 原生客户端共享初始化

所有 native adapter 应经 collection/tqcenter_client.py 的 get_tqcenter_client() 获取客户端。禁止在模块 import 时导入 tqcenter 或初始化客户端。测试通过注入 callable / fake client 完成，不要求 GitHub runner 安装 Windows 客户端。

## 5. 验证状态

- 离线适配与 fixture 测试：代码已新增，待本轮集中 CI。
- TQCenter Windows 原生接口：尚未在用户本机执行，本轮不能标记 live_smoke_passed。
- 行情单位：未由用户本机客户端实测前不得猜测。
- 历史覆盖、业务一致性：均未通过本轮代码提交获得证明。


## 6.1 T2 股本接口文档补充调查（2026-12-19）

官方本地模式文档已确认两种不同查询形态：

- get_gb_info(stock_code, date_list, count)：给定升序日期列表，返回指定日期的总股本 Zgb 和流通股本 Ltgb。
- get_gb_info_by_date(stock_code, start_date, end_date)：按时间范围返回 Date/Zgb/Ltgb 日频序列；文档明确要求先通过客户端或 refresh_kline 下载该证券日 K 线。

这两种接口都尚未说明股本字段单位，也没有在文档中承诺历史数据从何时开始、公司行为生效日如何对齐、是否回补或修订历史值。T2 实现前必须用一只证券的窄日期范围与官方/独立数据核对单位和日期，不能把接口返回的 daily rows 直接解释成“每天发生股本变化”；相同数值可能只是按日展开的最近可用股本状态。


## 7. T2 股本 RAW 适配进度

- 新增 collection/share_capital.py：支持 get_gb_info_by_date 日期范围和 get_gb_info 显式日期列表两种查询。
- 每次请求限制 1..10 个显式证券代码；校验证券身份、日期格式/边界、重复日期、数值有限性和可选 max_rows。
- 原始 Zgb/Ltgb 保存在 source_payload，不做单位换算，不把重复的日频观测解释成股本变更事件。
- 新增 scripts/smoke_tqcenter_share_capital.py，限定单证券、最多 31 个自然日、最多 1000 行，仅供 Windows 人工检查。
- 尚未新增 NORMALIZED Schema；待 TQCenter 原生实测确认股本单位、历史覆盖、数据可用时间和重复值语义后再定。


## 8. TQCenter 公司行为 native 路径补齐

- TQCenterDividendCollector 支持 native lazy client 或注入 callable；get_divid_factors 的日期参数仍使用显式 start/end 范围。
- CorporateActionReconciliationPipeline 可通过 opt-in 参数包含 native TQCenter 适配器；本地 CLI 选择 tqcenter 时不再强制用户自行编写 callable。
- Pipeline 将证券列表按每批最多 10 只分组，避免单个 CollectionRequest 超过采集器边界。
- 修复 TQCenter 返回 DataFrame 以 Date 作为索引时丢失除权日期的问题；在提取 records 前恢复索引字段。
- 新增测试覆盖 Date 索引、max_rows、native client 注入和 11 只证券分批。
- Windows 原生验证仍未执行；字段映射与历史覆盖仍不能标记通过。


## 9. T1 证券主数据批次发布 CLI

- scripts/collect_security_master.py 接受显式证券代码列表或文件，不调用全市场列表接口。
- 固定每批最多 10 只，复用 get_stock_info_batch；每批分别产生 RAW JSONL、RAW Manifest、NORMALIZED Parquet 和 NORMALIZED Manifest。
- NORMALIZED Manifest 的 parent_manifest_ids 绑定对应 RAW Manifest；parameters 保存 snapshot_id、batch_index 和 batch_count。
- 同一 snapshot/run_id 重跑会复用 RAW 和 NORMALIZED Manifest，不重复请求 TQCenter、不覆盖 Parquet。
- 该 CLI 只用于用户本地 Windows TQCenter 环境；GitHub Actions 不执行真实采集。


## 10. 全市场证券列表接口边界

当前证券主数据 CLI 仅接收用户显式提供的证券代码列表/文件。get_stock_list 虽出现在 TQCenter 版本更新说明中，但本轮没有找到详细的本地模式参数与返回结构说明；网上的 get_stock_list(market="5") 示例使用 TdxAiData/tqs，不能直接移植到 TQCenter/tq。下一步需要先确认本地模式的参数、市场分类、证券后缀、退市/暂停品种覆盖，再决定是否增加自动证券池发现。未确认前不自动枚举全市场。


## 11. T3 专业财务数据 RAW 适配

- get_financial_data 的官方文档位于 TdxQuant 专业财务章节，示例使用本地 tqcenter.tq，明确要求先在客户端下载专业财务数据包。
- 新增 financial_data.py：要求显式 FN 字段列表、每批 1..10 只证券、显式 start_time；支持 report_type=announce_time 或 tag_time。
- 每条记录同时保存 announcement_date（announce_time）和 report_period（tag_time），PIT 研究默认使用 announce_time 过滤。
- 原始字段值不做单位换算；官方文档说明空值显示为 0，因此当前不能把 0 自动改成 NULL。
- 未生成 available_at：API 只给公告日期，没有公告具体时刻；日期粒度和发布时间边界需另行确定。
- get_financial_data_by_date 只返回所选期的指标，没有公告日期/报告期字段，不作为 PIT 历史事实入口。
- 新增单证券、最多 367 个自然日、最多 100 行的人工 Windows smoke。
- 暂不新增 NORMALIZED Schema；需先建立 FN 字段字典、单位映射、报表修订与公告时间语义。


## 12. T4 TQCenter 行业/概念当前成分快照

- 官方本地模式文档明确 get_stock_list_in_sector(block_code, block_type=0, list_type=1)，可按板块指数代码或名称获取当前成员及名称。
- 文档特别警告：不支持的板块指数代码可能回退为客户端自选股列表；因此本适配器要求调用方先通过本地 get_sector_list 核验 block_code，且一次最多 10 个 block。
- 新增 RAW adapter 保留 taxonomy、block_code、snapshot_date、成员代码/名称和 source_payload，标记 temporal_precision=snapshot_only。
- 已接入现有 scripts/collect_industry_members.py 和 scripts/collect_concept_members.py：TQCenter source 默认使用 native get_stock_list_in_sector，无需自定义 callable；要求 --tqcenter-verified-codes 覆盖全部 block code，且一次最多 10 个 block。
- 仅允许 block_type=0（通达信行业/概念/风格板块指数）；不把 block_type=1 自定义板块当作公共分类体系。
- 该接口只返回当前成员，不生成 valid_from/valid_to。后续映射到现有 industry_member_snapshots 或 concept_member_snapshots，不能伪造历史生效区间。
- get_sector_list 的完整本地参数/返回结构页尚未定位，暂不自动发现板块目录；先支持经人工核验的显式 block_code。
- 手动 smoke 一次只查一个 block，结果必须人工确认不是自选股回退。
