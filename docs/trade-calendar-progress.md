# 交易日历开发进度

## 设计约定
- 市场字段 market；中国市场统一标识 CN。
- 沪深北 A 股共用一份 CN 日历，不按交易所拆分。
- 主键 (market, trade_date)。
- TQCenter 是优先开市日期来源；BaoStock 提供当前可用的显式开市/休市基准，补齐闭市证据；AKShare（新浪交易日历接口）用于补充开市日期和交叉核验。
- 未返回日期不推断为休市。补充源与主源冲突时保留主源状态并记录告警。
- 个股停牌、复牌继续由 trading_status_events 独立管理。

## 本阶段代码
- 市场级 Schema 已升级到 1.4.0。
- 新增市场日历标准化、查询和多源合并函数。
- 新增 scripts/collect_trade_calendar.py，复用 CollectionEngine 和通用 Dataset Pipeline，形成 RAW -> NORMALIZED Parquet -> Manifest/Catalog 血缘。
- TQCenter 同时支持注入 callable 和本地 native 客户端；新增 native fetcher 与共享客户端懒初始化，CI 不启动 Windows 客户端。
- GitHub Actions 运行 mock/fixture、CLI 检查和有界真实数据接入 smoke；真实 smoke 仅查询 7 个自然日，不执行全量行情采集。

## 本地使用
```bash
python scripts/collect_trade_calendar.py --market CN --start-date 2020-01-01 --end-date 2026-12-31 --sources baostock,akshare --run-id cn-calendar-2020-2026
```
加入 TQCenter 时可直接使用 `--sources baostock,akshare,tqcenter`，本地 native 客户端自动初始化；如需自定义适配器，仍可传 `--tqcenter-callable package.module:function`。

## 验收状态
- [x] Schema 和市场级标准化
- [x] 三来源合并语义与冲突告警
- [x] 本地正式采集 CLI
- [x] Mock/fixture 与三源 RAW→NORMALIZED E2E 测试（后续集中 CI 已通过，见 Run 50294706195）
- [x] 集中 CI 验收：Run [50291878781](https://github.com/billowy-ai/AShareData/actions/runs/50291878781)，40 passed in 2.93s；CLI 编译与 --help 检查通过
- [x] AKShare 交易日历改用 calendar_trade_date_hist_sina（新浪来源，独立于东方财富 Push2）；本地筛选日期范围，单元测试覆盖接口名、字段、日期过滤、空数据和重复日期
- [x] BaoStock/AKShare 有界真实样本核验：Run [50294706195](https://github.com/billowy-ai/AShareData/actions/runs/50294706195)，查询 2026-12-12 至 2026-12-18；BaoStock 返回 7 天（5 个开市日），AKShare 新浪日历返回 5 个开市日，交集 5 天、双方独有日期 0、冲突告警 0；采集框架测试 43 passed。
- [x] TQCenter 注入接口契约验证：三源 RAW → 统一 NORMALIZED → Parquet → Manifest/Catalog E2E fixture 已通过；Windows 客户端现场验证为可选项


## TQCenter native 日历入口（2026-12-19）

- 新增 fetch_tqcenter_trading_dates 和 CLI native 路径；保留 callable 注入模式用于 fixture。
- 官方接口当前固定 market=SH，且要求客户端已下载上证指数（999999）盘后数据；仅返回开市日期，不提供闭市日证据。
- 新增测试核对 market/start_time/end_time/count 参数及日期边界。
- 不能将 SH 的开市日观测解释为 SZ/BJ 日历或完整 CN 开闭市证据；真实 Windows 客户端验证尚未执行。


## D02 Loop 批次 1：覆盖审计与来源语义（2026-12-22）

- 保留 TQCenter 优先级：存在 TQCenter 时以其开市日期观测优先；但它只返回 SH 开市日期，不能单独证明 CN 全市场闭市日。
- BaoStock 继续作为当前显式开市/休市状态基准，因此采集 CLI 仍要求 BaoStock；AKShare 只补充观察到的开市日期，不把未返回日期解释为休市。
- 新增 `audit_trade_calendar_coverage`：逐来源统计观察日期、开市/闭市数量、未观察日期、覆盖率和缺失日期样例；统一输出未知日期数量，并明确 `absence_means_closed=false`。
- 采集 CLI 将覆盖审计写入 NORMALIZED Manifest 参数和终端报告，便于后续 Data Health 消费；不因来源缺失自动生成休市记录。
- 新增 fixture 测试覆盖 TQCenter/AKShare 开市日观测、BaoStock 闭市证据、未知日期和缺失基准来源。
- 本批未运行单元测试、未触发 GitHub Actions、未执行 Windows TQCenter 真实数据采集。


## D02 Loop 批次 2：交易日历健康报告（2026-12-22）

- 新增确定性的交易日历健康报告，分别识别基准源覆盖缺口、发布日历未知日期和多源冲突/补充观察。
- 健康状态为 healthy / warning / error；BaoStock 基准日期未完整观察时标记 error，未知日期或来源告警标记 warning。
- CLI 将 health_report 同时写入 Manifest parameters 和终端 JSON，供后续 Data Health 汇总。
- 未知日期始终保持 unknown，不会被推断为休市。
- 增加 fixture 测试覆盖健康状态分级和非法覆盖输入。
- 本批仅添加测试，未执行测试或触发 GitHub Actions；Windows TQCenter 现场验证未执行。


## D02 Loop 批次 3：停复牌事件发布入口（2026-12-22）

- 新增基于已审核 JSONL 证据的停牌/复牌事件发布 CLI，不虚构 TQCenter、BaoStock 或 AKShare 的停复牌接口覆盖。
- 输入记录必须保留 source、source_record_id、security_code、status_type、effective_date；支持 announcement_date、end_date、reason。
- 必须提供一个或多个已登记 RAW Manifest 作为血缘父节点；仅允许 RAW 层父节点。
- 复用既有 trading_status_events Schema、标准化器、质量验证器及通用 Parquet/Manifest/Catalog 发布管线。
- 扩展标准化器 max_rows 参数为正整数限制，支持生产批次大于 100 条。
- 该入口解决证据落库与血缘发布，不代表已接通任何真实停复牌数据源。
- 本批测试尚未执行，Actions 未触发。


## D02 Loop 批次 4：事件证据身份约束（2026-12-22）

- 停复牌事件发布入口现在强制每条输入具备 source_record_id，避免无法追溯到原始公告/来源记录的事件进入 NORMALIZED。
- 增加正式 QualityValidator 构表测试，覆盖保留来源记录标识和缺失标识拒绝。
- D02 当前代码层已具备交易日历采集/覆盖健康报告，以及基于已审核 RAW 证据的停复牌事件发布路径；真实停复牌来源适配和历史完整性验收仍未完成。
- 本批测试未执行，Actions 未触发。


## D02 收尾检查（2026-12-23）

- 停复牌发布 Manifest 的 parameters 显式写入 `provider_coverage_claimed=false` 和 `evidence_mode=human_reviewed_source_records`；避免仅在 CLI 输出中声明“不代表供应商覆盖”，而元数据没有持久化这一边界。
- D02 代码收尾条件：交易日历覆盖健康报告、停复牌审核证据发布、RAW 父 Manifest 血缘、来源身份约束均具备；但自动停复牌来源和历史完整性仍是明确的外部验收缺口，因此 D02 不能标记为“真实数据完整验收通过”。


## D02 收尾边界更新（2026-12-23）

- 停复牌发布 Manifest 已将 `provider_coverage_claimed=false` 和 `evidence_mode=human_reviewed_source_records` 持久化到 parameters。
- D02 的代码发布闭环已具备；D02 的真实数据验收仍未完成。由于没有经过验证的全历史停复牌自动采集来源，不能把“事件发布入口可用”表述为“停复牌数据完整”。
- 交易日历完整性必须以来源覆盖报告为准；缺失日期保持 unknown，不得推断休市。
