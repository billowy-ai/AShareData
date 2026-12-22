# 个股日线行情数据底座进度

## 目标与边界

- 正式行情数据集：未复权 `stock_daily`；价格单位 CNY/share、成交量单位 share、成交额单位 CNY。
- 三个来源同步维护：BaoStock、AKShare、TQCenter。
- RAW 保留供应商字段；NORMALIZED 统一字段和单位；Parquet 保存数据，Manifest 与 DuckDB Catalog 保存元数据及血缘。
- 本地采集 CLI 不设单证券/短日期硬限制；`--max-rows` 是可选安全阀。
- GitHub Actions 只执行 fixture、代码测试和有界真实接入 smoke；真实数据 smoke 限定一只证券、最多 10 个自然日，绝不全市场或全历史采集。
- TQCenter 通过注入 callable 和 fixture 验证，不启动 Windows 桌面程序；Windows native smoke 不是 CI/release gate。
- 日线统一保存未复权数据；复权由公司行为事件和派生因子单独计算，禁止将复权行情再次套用复权因子。

## 已实现

- [x] BaoStock、AKShare、TQCenter 三源 RAW collector 和标准化 adapter。
- [x] BaoStock 明确请求 `adjustflag=3`；AKShare 历史日线接口明确传入 `adjust=""`；TQCenter 支持列映射及 share/lot、CNY/10k_CNY 配置。
- [x] 统一规范证券代码、交易日期、OHLC、成交量、成交额和未复权语义；拒绝非有限数值、布尔数值、越界日期、重复日期和无时区采集时间。
- [x] 本地采集 CLI：RAW JSONL + RAW Manifest，再标准化并发布 NORMALIZED Parquet + Manifest，注册 DuckDB Catalog；NORMALIZED manifest parent 指向 RAW manifest。
- [x] 跨源对账按 `(security_code, trade_date)` 严格校验键，Decimal 语义比较，输出 `matched / mismatch / single_source`；冲突保留逐字段差异，不静默选择赢家。
- [x] 对账 CLI 读取多个来源的 NORMALIZED Parquet，输出 JSON 审计报告；可将报告登记为 DERIVED Manifest，并显式关联本次输入的 NORMALIZED parent manifests。
- [x] DERIVED 报告 Manifest 使用 schema registry 实际版本，row_count 对应报告记录数；发现 mismatch 时 quality_status 标记为 failed，而不是错误地标记 passed。
- [x] 三源同样本单位换算 fixture：BaoStock 股、AKShare 手、TQCenter 手与万元成交额归一后对齐；另测来源冲突识别。
- [x] 三源 RAW → NORMALIZED → Parquet → Manifest/Catalog → 对账报告 → DERIVED lineage 的 E2E fixture。
- [x] 复权因子既有独立发布测试；本轮补充日线多源 close 一致性检查，避免多个 Parquet 来源同日收盘价不一致时随机取值。
- [x] 将有界日线真实数据 smoke 纳入 A1.7 workflow：自动 CI 只查询 BaoStock 的 `600000.SH`，日期窗口不超过 10 个自然日；AKShare 通过手动 workflow 单独触发，避免 Eastmoney Push2 对共享 runner IP 限流；限流状态显式报告 deferred，不自动重试；TQCenter 继续 fixture 契约验证。

## 仍需完成的验收

- [x] 三源 E2E、DERIVED 元数据、复权因子联动和跨来源前收盘价冲突检查均已通过对应 CI：A1.7 Run 50299467967、Security Master Run 50299467950、Corporate Actions Run 50299131671。
- [x] BaoStock 有界日线真实 smoke 已成功返回 8 行并通过质量校验（Run 50299131481 的首次执行记录）。
- [ ] AKShare 日线真实 smoke 首次运行触发 Eastmoney Push2 限流，连接被服务端断开；未完成真实接口验证。已改为手动 workflow 触发并在限流时不自动重试，等待冷却后再单独验证。
- [ ] 若有界真实 smoke 发现 provider 字段或单位与 fixture 契约不一致，修复 adapter 后重跑；不扩大采集范围。
- [ ] Windows TQCenter 原生接口仅在用户本地环境可用时做可选人工验收，不阻塞代码和 fixture 的完成。

## 关键使用方式

单来源完整本地采集（示例）：

```bash
python scripts/collect_daily_bars.py \
  --source baostock \
  --security-codes 600000.SH \
  --start-date 2010-01-01 \
  --end-date 2026-12-18 \
  --run-id stock-daily-baostock-600000
```

多源对账：

```bash
python scripts/reconcile_daily_bars.py \
  --input baostock=data/normalized/market/stock_daily/baostock/<run-id>.parquet \
  --input akshare=data/normalized/market/stock_daily/akshare/<run-id>.parquet \
  --input tqcenter=data/normalized/market/stock_daily/tqcenter/<run-id>.parquet \
  --output data/derived/daily-bars-reconciliation.json
```

若发布 DERIVED Manifest，还需传入每个 NORMALIZED parent 的 manifest ID：

```bash
  --data-root data --manifest-root manifests --catalog-path catalog.duckdb \
  --parent-manifest <baostock-normalized-manifest-id> \
  --parent-manifest <akshare-normalized-manifest-id> \
  --parent-manifest <tqcenter-normalized-manifest-id>
```

## 最新验证记录

- `8998547`：修复 reconciliation CLI 测试导入与 JSON 输出；Run [50297730856](https://github.com/billowy-ai/AShareData/actions/runs/50297730856) A1.7 成功，Run [50297730879](https://github.com/billowy-ai/AShareData/actions/runs/50297730879) Security Master 成功。
- `d3d0bbb`：三源标准化与 RAW→Parquet→DERIVED lineage E2E；A1.7 Run [50298783223](https://github.com/billowy-ai/AShareData/actions/runs/50298783223) 成功，Security Master Run [50298783236](https://github.com/billowy-ai/AShareData/actions/runs/50298783236) 成功。
- `be9d73e`：新增日线与公司行为复权因子联动、跨源前收盘价冲突保护和有界真实 smoke。Corporate Actions Run [50299131671](https://github.com/billowy-ai/AShareData/actions/runs/50299131671) 通过（97 项测试）；首次 A1.7 Run [50299131481](https://github.com/billowy-ai/AShareData/actions/runs/50299131481) 因 AKShare Push2 限流失败，BaoStock smoke 已成功 8 行。
- `54a8594`：自动 A1.7 workflow 改为只执行 BaoStock 日线真实 smoke；AKShare 改走手动 smoke，限流时显式 deferred 且不重试。A1.7 Run [50299467967](https://github.com/billowy-ai/AShareData/actions/runs/50299467967) 成功（64 项测试，BaoStock 日线 8 行，窗口 2026-12-09 至 2026-12-18）；Security Master Run [50299467950](https://github.com/billowy-ai/AShareData/actions/runs/50299467950) 成功（107 项测试）。
- `365a999`：Security Master workflow 去掉日历、日线、公司行为和 dataset pipeline 的重复测试，仅运行自身负责的模块；Run [50299741160](https://github.com/billowy-ai/AShareData/actions/runs/50299741160) 成功（33 项测试）。
- 当前开发分支：`future`。不自动合并 `main`。


## CI 去重

- 日历与日线行情测试统一由 A1.7 workflow 负责。
- 公司行为映射、公司行为复权因子及相关 pipeline 测试由 Corporate Actions workflow 负责。
- Security Master workflow 只保留证券主数据、生命周期、事件/财报和股东/持仓测试，不再重复执行日线、日历、公司行为和 dataset pipeline 测试。


## AKShare Push2 限流处理补充

- 手动日线 smoke 遇到 AKShare 明确标识的 `Push2RateLimitError` 时，输出 `deferred_rate_limited` 和 `live_validation=not_completed`，不自动重试。
- GitHub Actions Job Summary 明确标记为 deferred，避免绿色工作流被误读为真实行情验证通过；普通成功路径也会记录来源、证券、行数和质量结果。
- 新增 `tests/unit/test_daily_bars_smoke.py`，验证限流只触发一次采集调用、输出 deferred 状态并写入 Job Summary。
- A1.7 自动工作流只执行 BaoStock 日线真实 smoke；AKShare 日线仅保留手动触发入口。AKShare 真实日线接口当前仍未完成验证，不影响离线 adapter/fixture 测试。


## 最新验证补充

- 提交 `70473e5` 的 A1.7 Run [50303964746](https://github.com/billowy-ai/AShareData/actions/runs/50303964746) 已通过：65 项采集/日历/日线/dataset 测试通过；BaoStock 有界真实日线 smoke 返回 8 行，质量校验通过，Parquet/Manifest/DuckDB 注册成功；BaoStock 与 AKShare 新浪交易日历样本核对通过（7 个自然日，5 个开市日，无冲突）。
- 新增 AKShare Push2 限流 deferred 行为测试通过；真实 AKShare 日线没有在该自动工作流中请求，仍保持手动验证。


## 跨源覆盖缺口识别

- 对账现在区分“只提供一个来源的单源模式”与“本次请求了多个来源、但某个证券/交易日缺少部分来源观测”的情况。
- 多源请求中缺失观测会标记为 `coverage_gap` 并列出 `missing_source_ids`；若同时存在数值冲突，主状态仍为 `mismatch`，但缺失来源仍会保留。
- 对账 DERIVED Manifest 将 `mismatch` 或 `coverage_gap` 标记为质量失败；CLI 在发现任一情况时以非零状态退出，防止覆盖不完整的对账结果被误认为通过。
- 新增 fixture 测试覆盖多源缺失、真正单源模式，以及“值冲突与来源缺失同时发生”的情形。


## 跨源覆盖缺口功能验收

- 提交 `d872d36` 的 A1.7 Run [50304525181](https://github.com/billowy-ai/AShareData/actions/runs/50304525181) 成功，68 项测试通过；BaoStock 有界日线 smoke 返回 8 行，质量校验通过，Manifest 与 DuckDB Catalog 注册成功。
- 对账报告现在能区分单源模式与多源覆盖缺口：多源请求中某个证券/交易日缺少部分来源时标记 `coverage_gap` 并列出 `missing_source_ids`；若同时存在数值差异，状态仍标记 `mismatch`，但缺失来源信息保留。
- CLI 的 `coverage_gap` 或 `mismatch` 都会使 DERIVED 质量状态失败并以非零状态退出；单源输入仍保留 `single_source`，不误报为覆盖缺口。


## TQCenter native 股票日线入口（2026-12-19）

- 新增 native 股票日线 fetcher，复用现有 get_market_data DataFrame 响应提取逻辑；股票和指数均使用单证券、显式日期范围请求。
- 股票日线请求保持 dividend_type=none，原始行情不复权；复权仍由公司行为和自有 adjustment_factors 派生。
- collect_daily_bars.py 在不提供自定义 callable 时可直接使用本地 Windows TQCenter 客户端。
- TQCenter 成交量单位（share/lot）与成交额单位（CNY/10k_CNY）取消默认值，必须显式指定，防止未实测单位导致静默错误。
- 新增 fixture 测试覆盖 native 股票入口对公共市场数据解析器的调用及单位换算。
- Windows 客户端原生字段/单位验证仍未执行；本次 fixture 不代表真实行情验收。


## D03 Loop 批次 1：按证券生命周期和交易日历审计行情覆盖（2026-12-22）

- 新增按证券有效区间 [valid_from, valid_to) 与明确开市日历构造预期证券-交易日组合的覆盖审计。
- 逐来源统计预期行数、实际行数、缺失行、覆盖率和越界样例；不把缺失行情解释为停牌。
- 对账 CLI 增加可选 --calendar-parquet 与 --security-ranges-json；必须显式声明日历基准完整，才允许覆盖报告为 complete。
- security ranges JSON 格式为 {"securities":[{"security_code":"600000.SH","valid_from":"2010-01-01","valid_to":null}]}，valid_to 为排他边界。
- 本批添加 fixture 测试，尚未执行；未触发 GitHub Actions。真实 TQCenter / AKShare 行情数据未验证。


## D03 Loop 批次 2：TQCenter 优先的统一行情选择层（2026-12-22）

- 新增 DERIVED 数据集 stock_daily_preferred，按 TQCenter > AKShare > BaoStock 逐字段选择非空值。
- 较低优先级来源只补充高优先级缺失字段；不同来源非空值不静默覆盖，完整差异写入 conflicts_json。
- 输出 source_ids_json、field_sources_json、conflicts_json、reconciliation_status 和 selection_policy，保留逐字段来源血缘。
- Schema Registry 升级至 1.10.0，quality rules 升级至 1.8.0；增加 OHLC 与非负数值质量规则。
- 该函数只生成可审计的优先选择结果，不改变原始来源 NORMALIZED 数据；后续批次将接入 Parquet/Manifest 发布入口。
- 本批测试尚未执行，Actions 未触发。


## D03 Loop 批次 3：统一优先行情 DERIVED 发布（2026-12-22）

- 新增 build_preferred_daily_bars.py：读取一个或多个来源的 NORMALIZED stock_daily Parquet，要求每个来源对应一个 parent Manifest。
- 将 TQCenter > AKShare > BaoStock 的逐字段优先结果写入 stock_daily_preferred Parquet，并通过统一质量校验、Manifest、DuckDB Catalog 发布。
- Manifest 保存输入来源、父 Manifest ID、冲突行数、补全行数和选择策略；逐字段来源与冲突明细保存在数据行。
- 数值冲突比较采用 Decimal 语义，避免 10.0 与 10.00 这类表示差异产生伪冲突。
- 本批尚未执行单元测试/CLI；未触发 GitHub Actions。
