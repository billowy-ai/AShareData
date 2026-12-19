# Security Master Development Progress

Last updated: 2026-12-18

## Scope

Implement the security master as a bounded, source-adaptable pipeline. Normal CI
validates code and mocked responses; it does not perform live or bulk market-data
collection. TQCenter remains an injected/offline adapter in CI because it is a
Windows desktop application.

## Progress

| Item | Status | Evidence / remaining work |
|---|---|---|
| Canonical security code and exchange validation | Done | \`security_code()\`; explicit SH/SZ/BJ suffix required |
| Common security-master normalization | Done | \`normalize_security()\`; nullable lifecycle dates and timezone-aware collection time |
| AKShare response mapping | Done (unit-level) | Explicit source-column map; live endpoint attempt failed upstream JSON parsing |
| TQCenter response mapping | Done (offline) | \`map_tqcenter_record()\`; no terminal/network connection in CI |
| BaoStock single-security adapter | Live sample passed | \`query_stock_basic(code=...)\`; one requested security only |
| Bounded collector contract | Done | Explicit request scope; collector accepts 1..10 codes; live smoke passes exactly one |
| NORMALIZED Parquet publication | Done | Security pipeline and quality validation |
| Manifest, SHA-256 and DuckDB catalog registration | Done | Integration test verifies manifest round-trip and catalog lookup; live smoke also registered manifest |
| AKShare live endpoint verification | Failed upstream | Run #1 for 600000.SH reached the adapter; Eastmoney response was not valid JSON; no rows were published |
| BaoStock live endpoint and full-pipeline verification | Passed | Run #7, 600000.SH returned 浦发银行, IPO date 1999-11-10, status listed; quality passed, manifest and DuckDB registration succeeded |
| TQCenter live verification | Deferred | Requires the user's Windows TQCenter environment; do not run in GitHub Actions |

## Verified BaoStock sample

- Workflow: [Run #7](https://github.com/billowy-ai/AShareData/actions/runs/50200690978)
- Requested and returned code: \`600000.SH\`
- Name: 浦发银行
- Listing date: \`1999-11-10\`
- Delisting date: null
- Status: \`listed\`
- Rows normalized: 1
- Quality validation: passed
- Manifest ID: \`ed4e3a1ff191ff35f268c72ec10ba90b4bf60238a281c9e2ed364edc14b4949c\`
- DuckDB Catalog registration: passed
- Files were written to a temporary runner directory and were not committed.

Unit/integration CI: [Test security master #11](https://github.com/billowy-ai/AShareData/actions/runs/50200559950) passed.

## Strict collection boundary

- Live smoke tests are restricted to one explicit code. The accepted format is
  \`NNNNNN.SH\`, \`.SZ\` or \`.BJ\`.
- AKShare uses its per-symbol \`stock_individual_info_em(symbol=...)\` endpoint.
- BaoStock uses its code-filtered \`query_stock_basic(code=...)\` endpoint. The
  implementation does not call \`query_stock_basic()\` without a code.
- No all-market stock listing endpoint is called by either smoke test.
- Parquet, quality report, manifest and DuckDB catalog are written only to a
  temporary GitHub Actions runner directory. No data is committed or retained
  as a repository artifact.
- Normal unit-test CI remains mocked and offline. Mocked tests do not prove that
  a live upstream endpoint is available.
- The live workflow supports choosing one source and one code. Push-triggered
  live validation only runs for a commit message containing
  \`[run-akshare-one-symbol-smoke]\`.

## Next acceptance steps

1. Keep BaoStock security-master support as a validated single-symbol option,
   not as evidence that every BaoStock dataset/domain is validated.
2. Keep AKShare's Eastmoney basic-info endpoint unverified until its upstream
   response can be obtained and parsed reliably.
3. Add only narrowly scoped live checks for additional datasets, with one
   security or a small explicit date range per run.
4. Keep TQCenter adapter tests offline; arrange separate Windows validation
   when the desktop environment is available.


## Additional source adaptation (2026-12-18)

- BaoStock was already implemented and live-validated before this change:
  filtered query_stock_basic(code=...) for exactly one requested security; no
  unfiltered listing call. The previous full-pipeline evidence remains Run #7.
- Added efinance as an additional single-security adapter:
  stock.get_base_info(code) is called with one string code, not a list. Returned
  code is checked against the requested code before normalization.
- efinance does not supply reliable IPO/delisting lifecycle fields through this
  basic-info response; those values remain null and list_status remains unknown.
  They are not inferred from other fields.
- Added efinance to the dependency list, source registry, manual smoke selector,
  and mocked unit tests.
- Important source lineage caveat: efinance and AKShare both consume Eastmoney
  services. They are separate client libraries, not independent upstream data
  providers. efinance is currently configured but not live-verified.

## Strict sample boundary

The manual smoke script requires exactly one security code. The efinance call is
made as get_base_info("600000"), never get_base_info([...]) and never invokes
a market-wide listing endpoint. Normal CI remains mocked/offline. No collected
data is committed to the repository.


## Live integration test trigger policy (updated 2026-12-18)

- The bounded real-data smoke workflow runs on pushes to `future` when its
  adapter, schema, quality, source-registry, requirements, script, or workflow
  paths change. It also supports manual dispatch with a selected source.
- Push-triggered runs use the default BaoStock source and exactly one fixed
  security code (`600000.SH`); they do not iterate a universe or fetch history.
- Manual runs can select BaoStock, AKShare, or efinance, but must still provide
  exactly one explicit security code.
- The purpose is integration testing only: verify connectivity, response
  mapping, symbol identity, normalization, quality, Parquet, manifest and
  DuckDB catalog registration. Outputs remain in a temporary runner directory.
- No full-market endpoint, symbol-list expansion, multi-code loop, or bulk
  historical range is permitted in this workflow. Ordinary unit CI remains
  mocked/offline.


## Repository-wide CI boundary clarification

The policy in [data-source-integration-policy.md](data-source-integration-policy.md)
is authoritative for **all data sources and all data domains**, not just the
security-master adapters. GitHub Actions may run bounded live integration
checks, but must never perform full-market, full-history, or bulk collection.
Full data acquisition is intended to run locally after the adapters and data
pipeline are ready. A successful one-symbol test validates only that specific
endpoint and sample scope.

 
## B1.3 implementation update (2026-12-18)

Implemented in `src/ashare_data/security_lifecycle.py`:
- Separate lifecycle facts for listing, last trade, delisting, termination and delist dates; no inference from current listing status.
- Point-in-time security name history using half-open `[valid_from, valid_to)` intervals.
- Explicit security-code successor history with interval validation.
- Deterministic event IDs and source/source-record provenance.
- Added normalized schemas for `security_lifecycle_events`, `security_name_history` and `security_code_history`.
- Added unit tests for date separation, no-inference behavior, PIT name lookup, interval overlap rejection, code-change validation and schema registration.

Still unverified: provider-specific historical name/code-change endpoints and broad lifecycle coverage. BaoStock's one-symbol security-master test does not prove historical lifecycle completeness. TQCenter remains pending Windows client verification.


## B1.4 / B1.5 foundational normalization (2026-12-18)

Added:
- `src/ashare_data/calendar.py`: bounded SH/SZ/BJ calendar normalization, strict open/closed parsing, duplicate/range checks, explicit suspension/resumption events and PIT status reconstruction.
- `src/ashare_data/market_data.py`: bounded single-security daily-bar normalization, explicit source volume/turnover units, conversion of lots to shares and 10k CNY to CNY, OHLC validation, and rejection of adjusted bars in the raw `stock_daily` dataset.
- `tests/unit/test_calendar_market_data.py`: offline tests for date bounds, duplicate dates, event state reconstruction, unit conversion and invalid OHLC.
- Added both modules to the focused unit-test workflow.

Important scope: these are normalized data contracts and reusable transformations, not proof that each provider endpoint is implemented or live-validated. TQCenter still requires Windows verification. Provider-specific calendar and daily-bar adapters plus bounded real samples remain open.

The former `collect-st-data.yml` workflow, which invoked unbounded market-wide collection and committed collected data from Actions, has been removed. Full collection remains a local-only operation.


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


## Latest verified CI (2026-12-18)

- Commit: `c8431b8ef346339dd12590360bbb869e5a63f098`
- Focused core data normalization workflow: [Run #26](https://github.com/billowy-ai/AShareData/actions/runs/50203829305)
- Result: **48 passed**.
- Covered security master/pipeline, lifecycle and name/code history, calendar and suspension events, raw daily-bar normalization, corporate-action adjustment factors, ST/risk events, financial PIT, index/industry membership, shareholder events, and generic dataset publication.
- Schema/layout and data-quality workflows passed for the corresponding schema updates.
- Live BaoStock one-symbol security-master integration run: [Run #19](https://github.com/billowy-ai/AShareData/actions/runs/50203497647) passed; exactly one symbol and temporary output only.

This verifies the implemented normalization contracts and the tested publication path. It does **not** validate every provider endpoint or prove complete historical coverage. Provider-specific live adapters and bounded sample reconciliation remain open per data domain.


## Bounded daily-bars adapter milestone (2026-12-18)

- Added BaoStock daily-history adapter using its code-filtered history API, explicit daily frequency and unadjusted flag (adjustflag=3).
- Added AKShare daily-history adapter using the per-symbol Eastmoney history endpoint with adjust="".
- Both adapters require exactly one explicit security, an inclusive date range no wider than 10 calendar days, and reject empty, oversized, mismatched, duplicate, or out-of-range responses through the shared normalizer.
- AKShare volume is mapped from lots to shares; BaoStock volume is mapped as shares. Turnover unit is explicit in each adapter configuration.
- Added an injected TQCenter daily-bars adapter contract. No Windows application or TQCenter connection is used in GitHub Actions.
- Added a one-symbol live smoke script that validates stock_daily, publishes a temporary Parquet file, quality report, manifest and DuckDB catalog entry. The workflow is manual-dispatch only; it does not run on every push.
- Added mocked unit coverage for unit conversion, request scope, single-security enforcement and date-boundary rejection.

Status distinction: adapter implementation and mocked tests are present. Real live daily-bars validation has not yet been run; BaoStock security-master live success does not imply daily-history validation. Full historical collection remains a local task.


## Daily-bars CI result (2026-12-18)

- Implementation commit: `6ff471957531f657eec5624d1d92e3006b72b582`.
- Focused core test workflow: [Run #28](https://github.com/billowy-ai/AShareData/actions/runs/50205008754) passed.
- Result: **51 passed in 1.17s**, including three new daily-bars adapter contract tests.
- This is unit/mock evidence only. The dedicated daily-bars live workflow is manual-dispatch only and has not yet been executed; therefore neither BaoStock nor AKShare daily-history endpoints are marked live-verified.
- BaoStock daily-history mapping uses volume in shares and amount in CNY. AKShare Eastmoney historical mapping uses volume in lots and amount in CNY; this differs from other AKShare endpoints and must not be reused for spot snapshots.


## Daily-bars provider-call contract tests (2026-12-18)

- Tightened the live scope validator to accept plain exchange-local `date` values only (not `datetime`), preventing timezone/time-of-day ambiguity.
- Enforced provider-specific unit contracts in the collector factory boundary: BaoStock = shares/CNY; AKShare Eastmoney history = lots/CNY. These units cannot be silently overridden for those providers.
- Added API-call contract tests with stubbed provider modules: BaoStock login/query/logout lifecycle, exact daily/unadjusted arguments, wrong-security rejection and logout-on-error; AKShare symbol/date/adjust arguments and response conversion and returned-field checks; injected TQCenter mapping.
- These are deterministic mocked provider-call tests, not live endpoint validation. The manual live smoke workflow remains the separate real-network check.


## Daily-bars provider adapter hardening and publication test (2026-12-18)

- Commit `2284788b` added strict exchange-local date validation, locked BaoStock and AKShare unit contracts, and mocked provider API-call tests covering BaoStock login/query/logout, unadjusted parameters, wrong-security rejection, AKShare symbol/date/adjust arguments and response-size limits, plus injected TQCenter.
- Core test run [#29](https://github.com/billowy-ai/AShareData/actions/runs/50206797063) initially found one test fixture conflict: a generic `10k_CNY` conversion test was incorrectly configured as AKShare despite the new AKShare fixed-unit contract. The implementation guard was correct; the fixture was moved to the injected TQCenter source.
- Corrected run [#30](https://github.com/billowy-ai/AShareData/actions/runs/50206904597) passed: **57 passed in 1.27s**.
- Commit `d50dd9c1` added a full stock_daily publication test: normalizer -> Arrow/schema/quality validation -> Parquet -> manifest -> DuckDB catalog.
- Core test run [#31](https://github.com/billowy-ai/AShareData/actions/runs/50207004915) passed: **58 passed in 1.87s**.
- Real BaoStock/AKShare daily-history requests have not yet been executed. The one-symbol security-master live smoke is a separate endpoint and does not validate daily bars. Use the dedicated manual daily-bars workflow for the live endpoint check.


## BaoStock calendar adapter milestone (2026-12-18)

- Added a bounded BaoStock `query_trade_dates(start_date, end_date)` adapter. It requires an explicit date range and preserves the provider-native `calendar_date` / `is_trading_day` fields.
- Validates returned fields, date bounds, duplicate dates and the 0/1 trading flag; logout is guaranteed on query/row-validation errors.
- The provider response has no exchange identifier. The adapter deliberately does not manufacture SH/SZ/BJ labels or publish directly into the exchange-keyed `trade_calendar` schema. A market-level schema or independently evidenced exchange mapping is still required.
- Added mocked API-contract tests for exact request parameters, source-field preservation, out-of-range rejection and logout.
- Status: adapter and offline mocked tests implemented; live calendar endpoint remains unverified. No full-history collection was run.

## Synchronized three-provider calendar adapters (2026-12-18)

- Implemented BaoStock, AKShare and TQCenter adapters together for `trade_calendar_raw`, with a common explicit-range collector contract and mock API tests.
- BaoStock uses its date-bounded `query_trade_dates` endpoint and preserves explicit open/closed flags. Its response has no exchange field; none is fabricated.
- AKShare deliberately avoids `tool_trade_date_hist_sina`, which has no date parameters and returns multi-decade history. It uses date-bounded `index_zh_a_hist` for an explicitly configured index (default `000001`) and marks only returned dates as observed trading days. Missing dates remain unknown, not closed.
- TQCenter uses an injected `get_trading_dates` callable, currently restricted to the documented SH market. GitHub Actions never launches the Windows desktop client.
- All three validate date types, returned scope and duplicate dates; no arbitrary 10-day or 10-row cap is imposed in production adapters. CI smoke callers must explicitly choose a small sample.
- Adapter and mocked contract coverage exists for all three providers. BaoStock/AKShare live samples remain unverified; TQCenter requires Windows-side validation.
- Provider semantics are not interchangeable yet: BaoStock returns open/closed flags, while AKShare and TQCenter return trading dates only. Do not merge these as equivalent exchange calendars without additional evidence.


## D04 三源公司行为接口适配（2026-12-18）

- 新增 `collection/corporate_actions.py`，BaoStock、AKShare、TQCenter 三个来源同步进入 `corporate_actions_raw` 采集域，先保留源字段，不在采集层猜测单位或事件语义。
- BaoStock 使用单证券 `query_dividend_data(code, year, yearType)`。接口只能按年度查询，故明确为本地年度采集，不纳入 GitHub Actions 窄范围 live smoke。
- AKShare 历史事件发现使用 `stock_dividend_cninfo(symbol)`，按单证券返回巨潮资讯历史分红记录，可作为本地历史分红发现入口；返回字段原样保留。`stock_history_dividend_detail(symbol, indicator, date)` 作为已知除权日的详情补充接口。GitHub Actions 不调用全市场历史接口。
- TQCenter 使用注入式 `get_divid_factors(code, start_time, end_time)` 位置参数 wrapper，单次 provider 调用按单证券查询；生产日期跨度不由适配器限制，CI 不启动 Windows 客户端。Windows 实际签名仍待验证。
- 新增三源 mock 契约测试，覆盖精确请求参数、代码范围、日期边界、重复事件、AKShare 不允许无界查询、BaoStock logout。
- 该阶段只完成 RAW 适配和 mock 测试，不代表 NORMALIZED corporate_actions、复权因子对账或真实接口验证已完成。


## 采集能力与 CI 测试边界修正（2026-12-18）

本次修正明确区分生产采集能力与 GitHub Actions 的真实接口 smoke 限制：

- 日线 adapter/collector 不再强制单证券、10 个自然日或 10 条记录；collector 接受多证券并逐证券调用供应商接口。CI smoke 脚本单独限制单证券和最多 10 个自然日。
- 交易日历仍要求调用方显式提供 start/end，但适配器不限制日期跨度、返回天数或行数。BaoStock、AKShare、TQCenter 的返回语义仍按各自来源保留。
- 公司行为 adapter 移除测试用途的 10 天、100 行等硬限制。BaoStock 年度查询粒度属于供应商接口能力；AKShare 现有 CNINFO 历史分红接口按证券发现事件，详情接口仍按已知除权日查询。
- TQCenter 公司行为改为注入式位置参数 wrapper，避免在非 Windows CI 环境假定未经核验的关键字参数名；Windows 本机仍需验证实际调用签名和字段。
- 正式全历史、批量、分段和增量采集由上层任务编排；CI 只传入小样本，不下载全市场或全历史数据。后续在任务层补充限流、重试和断点续采。
- 当前 CI 仍是 mock/API 契约测试，不代表 BaoStock、AKShare 的真实网络接口或 TQCenter Windows 集成已验证。


## D04 收尾：公司行为历史发现与多证券覆盖（2026-12-18）

- 根据 AKShare 文档和当前导出接口确认，新增 `stock_dividend_cninfo(symbol)` 历史分红适配器。接口按单只证券查询，返回实施方案公告日期、送股/转增/派息比例、股权登记日、除权日、派息日等字段。
- 新增 `AKShareDividendHistoryCollector`，接受多个证券代码并逐只调用 CNINFO 接口；不要求预先知道除权日，适用于本地历史分红发现。原始行保存在 `source_payload`，不在 RAW 层擅自转换单位或事件语义。
- 保留 `stock_history_dividend_detail` 作为已知除权日期后的详情补充接口，不再把它当作唯一历史发现途径。
- BaoStock 年度 collector、AKShare 历史 collector、AKShare detail collector 均增加多证券 fan-out 单元测试；测试仅使用 mock，不产生真实网络请求。
- 文档中早期“AKShare 必须已知除权日才能采集历史分红”的表述已修正。当前只实现分红历史发现；没有在文档中找到可确认覆盖所有公司行为类型的 AKShare 统一历史接口，因此不虚构配股、回购等其他域的覆盖能力。
- 本次没有运行真实 API。CNINFO endpoint 的联网可用性、字段稳定性及历史完整性仍需后续小样本 live smoke 验证。

## D04 bounded live-smoke entry point (2026-12-18)

- Added `scripts/smoke_corporate_actions.py` and the manually triggered workflow `.github/workflows/manual-corporate-actions-smoke.yml`.
- The workflow supports exactly one explicit security and one selected provider: AKShare CNINFO dividend-history discovery or BaoStock dividend-year query.
- AKShare is queried by one symbol through `stock_dividend_cninfo`; BaoStock is queried by one symbol and one explicit year because that provider endpoint is annual.
- The smoke prints response row count and source field names only. It does not write Parquet, manifests, catalog entries, artifacts, or commit source records.
- The workflow is `workflow_dispatch` only: no push trigger and no automatic live requests on ordinary code changes.
- This is a separate corporate-action workflow; the existing `manual-akshare-one-symbol-smoke.yml` is a security-master workflow, not a corporate-action verification.
- Live execution is still pending. Mocked unit tests remain the only verification evidence for these corporate-action provider calls until the new workflow is manually run. TQCenter remains deferred to Windows.


## D04 CNINFO 分红历史样本质量核验（2026-12-18）

- 首次真实接口 smoke：AKShare stock_dividend_cninfo(symbol="600000")，请求证券 600000.SH，返回 26 条；GitHub Actions Run [50231919949](https://github.com/billowy-ai/AShareData/actions/runs/50231919949) 成功。
- 日志确认源字段包括：分红类型、实施方案公告日期、实施方案分红说明、报告时间、派息日、派息比例、股份到账日、股权登记日、转增比例、送股比例、除权日。
- 该次 smoke 只输出记录数量和字段清单，没有输出逐行值；因此不能据此宣称 26 条记录的日期/比例逐条校验已通过。
- 为后续真实样本复核增强 smoke：检查六类日期字段的非空值格式、派息/送股/转增比例的非空值是否为有限非负数、源行重复数；不转换比例单位，不覆盖原始字段。
- 质量审计只针对单只证券本次返回样本，不判断历史完整性，也不把空字段视为错误；供应商源字段和值仍原样保留。
- 新增 mock 单测覆盖合法记录、非法日期/比例和重复源行。下一次手动运行将把逐字段审计计数写入日志；当前真实 26 条样本的逐行审计状态仍为待复跑确认。


## D04 公司行为 RAW → NORMALIZED → Parquet/Manifest/Catalog 闭环（2026-12-18）

- 新增 `corporate_actions_raw` RAW schema：统一封装证券代码、来源、endpoint、原始 JSON payload 和采集时间；每次采集观察使用内容与采集时间指纹生成 raw_record_id，重复采集同一源行不会与旧观察冲突。
- 新增 `corporate_actions_mapping.py`：AKShare CNINFO 和 BaoStock 分别按已核实的单位语义映射到每股标准模型；映射后再调用 `normalize_corporate_actions`，不是直接将供应商字段写入标准表。
- AKShare CNINFO 的派息、送股、转增源值按每 10 股换算为每股口径；BaoStock 的税前每股现金分红、每股送股、每股转增字段不做二次缩放。
- 日期字段分别保留方案公告、实施公告、股权登记、除权、派息、股份到账/红股上市日期；供应商未提供的日期仍为 null。原始报告期、税后派息值、分红说明等不在标准模型中丢弃，继续保存在 RAW JSON。
- 修正 NORMALIZED 规则：未知数值保留 null，不再默认写 0；没有除权日的已公告方案可以进入 NORMALIZED，但复权因子计算明确拒绝无 ex_date 记录。
- 移除公司行为 normalizer 的默认 1,000 行上限，并移除通用 dataset table builder 的默认 5,000 行/最大 100,000 行硬上限；CI smoke 应显式传入小样本限制，本地完整采集不受测试上限影响。
- TQCenter 的当前接口仍是供应商复权因子原始行，不等同于现金分红/送股/转增事实。已接入 RAW 保存，但在 Windows API 字段、因子方向和单位完成核验前，标准化入口会明确拒绝把它映射成 corporate_actions。
- 新增端到端测试：RAW schema/质量检查、NORMALIZED schema/质量检查、Parquet 文件发布、Manifest 写入、DuckDB Catalog 注册；同时覆盖 AKShare/BaoStock 单位映射、日期字段、空值、异常值、修订指纹和 TQCenter 防误映射。
- 专项 CI Run [50233947630](https://github.com/billowy-ai/AShareData/actions/runs/50233947630) 在 `future` 分支通过：**28 passed in 1.13s**。
- 该 CI 使用 mock 样本，不进行批量爬取；它验证代码和发布链路，不代表真实历史数据已全量采集或三源数据已完成逐行交叉对账。
- 当前数据源状态：AKShare 有 600000.SH 的 26 条真实接口返回记录，但原始 smoke 未逐行审计；BaoStock 字段语义已完成映射设计，尚待真实小样本复核；TQCenter 仍待 Windows 本机验证。下一阶段继续做真实小样本映射核对、跨源重复/冲突处理和复权因子对账。


## D04 公司行为批次发布入口与 Schema 1.1（2026-12-18）

- 新增 `publish_corporate_action_batch()`：调用方传入已采集的单批源记录后，先封存 RAW Parquet 并登记 Manifest/Catalog；对 AKShare CNINFO、BaoStock 再执行来源映射和 NORMALIZED 发布。
- NORMALIZED Manifest 通过 `parent_manifest_ids` 指向对应 RAW Manifest，形成可追溯血缘；映射失败时 RAW 已先落地，不会因标准化失败而丢失原始供应商记录。
- TQCenter 当前只发布 RAW，返回 `raw_only_unverified_source_semantics`，不生成错误的 NORMALIZED 公司行为记录。
- Schema Registry 升级到 1.1.0，送股/转增/配股比例单位明确为 `share/share`，可大于 1；不再错误套用 0–1 百分比比例约束。持股比例等真正百分比字段仍使用 fraction。
- 专项 CI Run [50234165346](https://github.com/billowy-ai/AShareData/actions/runs/50234165346) 通过：**30 passed in 1.11s**，覆盖 RAW/normalized 批次发布、Manifest 血缘、DuckDB Catalog 和 TQCenter RAW-only 分支。
- Schema/layout CI Run [50234233586](https://github.com/billowy-ai/AShareData/actions/runs/50234233586) 通过：**25 passed in 0.37s**。升级版本时首次发现测试仍固定断言 1.0.0，已同步更新为 1.1.0 后通过。
- 同批次元数据注册、采集框架和既有安全主数据相关 CI 也通过：Runs [50233952899](https://github.com/billowy-ai/AShareData/actions/runs/50233952899)、[50233952905](https://github.com/billowy-ai/AShareData/actions/runs/50233952905)、[50234119572](https://github.com/billowy-ai/AShareData/actions/runs/50234119572)。
- 以上均为代码/测试验证；没有触发全市场采集。真实 AKShare 26 条样本仍需重新运行逐行质量审计，BaoStock 仍需单证券小样本对照，TQCenter 仍需 Windows 本机核验。


## D04 TQCenter Type=1 标准化与三源复权防重（2026-12-18）

- 根据 TQCenter `get_divid_factors` 字段说明补齐 Type=1 映射：`Bonus` 每 10 股现金分红 /10；`ShareBonus` 每 10 股合计送转数 /10，写入独立的 `share_bonus_ratio`，不擅自拆成送股/转增；`Allotment` 每 10 股配股数 /10；`AllotPrice` 作为 CNY/share 配股价。
- Type=11（扩缩股）和 Type=15（重新调整）尚未取得足以定义统一经济含义的规则，仍完整保存 RAW，不进入普通公司行为 NORMALIZED 层。
- Schema Registry 升级到 **1.2.0**，新增 `share_bonus_ratio`，单位为 share/share。复权公式将其纳入新增股份总比例，避免丢失 TQCenter 未区分送股/转增的合计口径。
- `publish_corporate_action_batch()` 对 TQCenter 支持部分标准化：Type=1 写入 NORMALIZED，Type=11/15 只留 RAW；Manifest 参数记录 mapping_version 和 raw/normalized 行数，并保留 RAW → NORMALIZED 父 Manifest 血缘。
- 新增 Windows 本机脚本 `scripts/smoke_tqcenter_corporate_actions.py`：显式单证券+日期区间，打印 Type 分布和少量标准化数值，不写文件。GitHub Actions 不启动 TQCenter 客户端。
- 更新 `scripts/smoke_corporate_actions.py`：AKShare/BaoStock 有界真实样本现在会执行实际 source mapping 和 canonical normalization，并打印最多 10 条标准化字段样本，不只验证原始字段形状。
- 修正 CNINFO 质量审计：`报告时间` 是报告期标签（例如“2015年报”），不再误当成日期解析；真实日期字段若出现 1970 年等不可能的 A 股事件日期则标记为异常。
- 复权计算增加跨源防重保护：同一证券/除权日混入多个来源时默认拒绝计算，可显式指定单一 source；新增 `compare_corporate_action_sources()` 输出 matched、partial_match、conflict、ambiguous 等对账状态，不自动合并冲突记录。
- 专项 CI Run [50235076740](https://github.com/billowy-ai/AShareData/actions/runs/50235076740) 在 `future` 分支通过：**71 passed in 2.53s**。覆盖公司行为映射/复权、RAW 与 NORMALIZED 发布、Manifest/Catalog、schema 1.2.0、quality、storage layout、CNINFO 审计和 TQCenter 类型处理。
- 真实数据边界仍需明确：AKShare 600000.SH 已有 26 条历史接口返回，但旧 smoke 未执行新映射审计；BaoStock 真实小样本尚未复核；TQCenter Type=1 规则已有文档依据但尚未在 Windows 本机执行新 smoke。CI 全部是 mock/结构测试，不做全市场采集。


## D04 三源映射与统一发布专项回归（2026-12-18）

- 三个数据源现有可验证范围：
  - AKShare CNINFO：历史分红行映射现金、送股、转增及日期字段。
  - BaoStock：年度分红记录按每股字段映射，不做二次缩放。
  - TQCenter：Type=1 映射现金、合计送转、配股比例和配股价；Type=11/15 保留 RAW。
- TQCenter Type=1 不区分送股与转增时，新增 `share_bonus_ratio`，统一复权公式使用 `bonus_share_ratio + transfer_share_ratio + share_bonus_ratio`，避免丢失来源语义。
- `compare_corporate_action_sources()` 已实现来源对账摘要：matched、partial_match、conflict、ambiguous_multiple_rows、insufficient_overlap；不自动挑选赢家、不合并冲突值。
- `calculate_adjustment_factors()` 默认拒绝同一证券/除权日混用多个来源，防止相同事件被 AKShare 与 BaoStock 重复计入；显式指定 source 可按单一来源计算。
- `scripts/smoke_corporate_actions.py` 现可在有界 AKShare/BaoStock 真实样本上执行标准化映射，输出少量规范字段；报告时间按标签审计，1970 年日期会被标记。
- `scripts/smoke_tqcenter_corporate_actions.py` 为 Windows 本机有界验证入口，尚未在用户 Windows/TQCenter 环境执行。
- 最新专项 CI Run [50235261731](https://github.com/billowy-ai/AShareData/actions/runs/50235261731) 成功：**73 passed in 3.63s**；涵盖公司行为、数据集发布、schema registry 1.2.0、质量规则、存储布局、TQCenter Type 处理和来源对账。
- CI 触发策略已调整：公司行为/数据集发布测试由专项 workflow 负责，security-master workflow 不再因公司行为文件和 dataset pipeline 改动重复触发；专项 workflow 纳入通用 dataset pipeline 测试。


## D04 NORMALIZED 幂等发布与修订追加（2026-12-18）

- RAW 的 raw_record_id 增加 batch_id；相同供应商记录在不同采集批次会留下不同 RAW 观察记录。
- NORMALIZED 发布前扫描 Catalog 已登记的 `corporate_actions` Parquet 文件，按 action_id 过滤已存在的相同修订；重复拉取只新增 RAW 采集记录，不重复发布 NORMALIZED 行。
- 当来源 payload 改变时，source_record_id/revision_id/action_id 随内容指纹变化，新修订会追加发布，旧修订不被覆盖。
- ID 扫描严格只读取 Catalog 中的 Parquet 文件，不会把质量报告 JSON 当成 Parquet。首轮回归发现此边界问题后已修复。
- 专项 CI Run [50235667089](https://github.com/billowy-ai/AShareData/actions/runs/50235667089) 成功：**74 passed in 4.76s**，包括重复采集跳过、源修订追加、RAW 批次历史和前述三源映射/入库测试。


## D04 采集器统一调度与日期窗口过滤（2026-12-18）

- 新增 `collect_and_publish_corporate_actions()`，直接调用 AKShare/BaoStock/TQCenter collector，并把源记录送入统一发布器。AKShare 获取单证券历史，BaoStock 按请求年份逐年调用，TQCenter 通过 Windows 客户端注入函数并按日期区间获取。
- 该入口不设置 CI 样本级证券数或行数限制；本地由调用方分批传入 security_codes，CI 仍只使用小样本测试。
- Run [50235952232](https://github.com/billowy-ai/AShareData/actions/runs/50235952232) 通过：**76 passed in 4.46s**，验证三类 collector 的调度、BaoStock 年度 fan-out、TQCenter 注入以及统一发布调用。
- 随后修正完整历史/年度接口的日期窗口语义：AKShare RAW 保留接口返回的完整历史；BaoStock RAW 保留所查询年度数据；NORMALIZED 仅纳入调用方指定 start_date/end_date 内的有效 ex_date，缺失 ex_date 的预案仍保留。该改动的专项 CI Run [50236105827](https://github.com/billowy-ai/AShareData/actions/runs/50236105827) 后续成功：77 passed in 4.60s。


### 公司行为单一事实库原则（2026-12-18）

用户确认的目标是多源采集、单一事实库：RAW 保存来源观测以便追溯；NORMALIZED 只保存去重、补全、校验后的 canonical business facts；来源标识和原始记录 ID 作为 lineage，不构成多份业务记录。行情可指定单一主来源，公司行为可多源互补和校验。跨源冲突必须隔离，不能静默覆盖或相加。

该早期审查结论已由下方 2026-12-18 多源生产化实现更新：统一 pipeline 已具备多源收集、单一 canonical snapshot 发布和持久化冲突隔离；专项 CI 通过。当前仍待完成的是 AKShare/BaoStock 有界真实数据逐行复核及 TQCenter Windows 本机验证，不把 mock 测试等同于真实接口覆盖。


### 2026-12-18 multi-source single-fact pipeline refactor

Added `corporate_actions_pipeline.py` as the application-service abstraction (`CorporateActionBatch`, `CorporateActionSourceAdapter`, `CorporateActionReconciliationPipeline`). The shared publisher writes source-scoped RAW evidence and one source-neutral NORMALIZED snapshot. Event identity is stable across provider enrichment; revisions update the same event in the latest snapshot while old manifests remain lineage history. Adjustment-factor publication reads only the latest canonical snapshot and records that snapshot as its Manifest parent. The focused corporate-action workflow passed 93 tests in Run 50244300013, including automatic previous-trading-close lookup from stock_daily Parquet, multi-source event identity checks, aggregate/split share reconciliation, source-record lineage union, and local CLI syntax/help validation.

### 公司行为统一生产入口与冲突隔离（2026-12-18）

- CorporateActionReconciliationPipeline.collect_and_publish() 成为多源统一运行入口：先收齐配置的数据源，再统一对账和发布；空批次不会创建空的 NORMALIZED 数据集。
- 单源旧入口继续用于兼容和特定来源诊断，但多源正式采集必须使用统一入口，不能逐源独立发布。
- canonical 快照修订指纹按同一组业务字段计算，来源新增但事实未变化时保持幂等；来源补充事实字段时更新同一 action_id。
- 同一来源同一证券同一除权日返回多条记录时，当前无法可靠区分是否为不同公司行为，统一进入 ambiguous_same_source 冲突隔离，不静默合并。
- 新增 corporate_actions_quarantine DERIVED 数据集，持久化跨源字段冲突、同源歧义和与现有快照冲突，并通过 Manifest 与 RAW 父批次建立血缘。
- 专项 CI 已覆盖统一采集发布入口、空批次行为、同源同日歧义隔离和快照幂等性；真实数据完整性仍须通过小样本 smoke 和 Windows TQCenter 验证确认。

### 本地正式采集 CLI（2026-12-18）

- 新增 scripts/collect_corporate_actions.py，默认同时采集 AKShare 与 BaoStock，再统一对账发布；支持证券列表、日期范围、输出目录、Catalog、BaoStock 年度查询类型。
- Windows TQCenter 通过 module:attribute 方式注入真实客户端 wrapper；GitHub Actions 不启动桌面程序。
- 该 CLI 不设证券数量或行数硬上限；大规模任务由本地调用者按证券批次执行。CI 继续使用小样本单测和显式 smoke。
- adjustment_factors 发布接口可从本地 stock_daily Parquet 自动读取除权日前最近一个交易日收盘价；CLI 的 --publish-adjustment-factors 显式开启此步骤，缺少前收数据时拒绝发布。
- 专项 CI Run [50242968668](https://github.com/billowy-ai/AShareData/actions/runs/50242968668) 通过：90 passed in 5.12s；同时通过本地 CLI py_compile 和 --help 检查。

### 有界真实多源 E2E 验证

- 新增手动触发的 Manual multi-source corporate-action E2E smoke：每次只允许一只证券，日期范围必须位于同一自然年，同时调用 AKShare 与 BaoStock，执行真实 RAW → 对账 → quarantine / canonical NORMALIZED → Manifest / Catalog 发布。
- 所有输出仅写入 GitHub runner 临时目录，不提交、不上传真实数据文件；该流程不采集全市场数据。TQCenter 仍由 Windows 本机单独验证。
- 多源同日归并增加 insufficient_overlap 门禁：除权日相同之外，还必须有至少一个共同日期标识或共同经济分量；TQCenter 合计送转与其他源送股+转增按合计值比较。无法交叉确认的记录进入隔离集，不自动合并。
- TQCenter ShareBonus（合计送转）与 AKShare/BaoStock 拆分送股、转增字段完成跨源语义对齐：对账比较总比例，一致时只保留拆分表示，避免将聚合比例再次叠加；action_type 由合并后的 canonical 经济字段重新计算，不使用来源各自的分类标签直接判冲突。
- 公司行为映射版本升至 1.1.0：canonical snapshot 增量补源时同时合并 source_ids_json 与 source_record_ids_json；来源佐证变化会触发新快照，但不改变事实 revision_id。复权仍只消费一条 canonical fact。

### 最新专项回归（2026-12-18）

- Run [50244300013](https://github.com/billowy-ai/AShareData/actions/runs/50244300013) 成功：93 passed in 4.68s。
- 复核并修复 Decimal 不同 scale（如 0.25 与 0.2500000000）被误判为来源冲突的问题；跨源数值按 Decimal 数值比较，日期按规范化日期比较。
- 增量来源补充会合并 source_ids_json 和 source_record_ids_json，且仅当来源血缘或 canonical 事实变化时发布新快照；revision_id 仍只代表业务事实内容。


## 2026-12-18 company-action acceptance clarification

- TQCenter is not blocked on a Windows desktop environment. The current acceptance target is the injected adapter and its complete data flow using deterministic mock/fixture responses in CI: adapter -> RAW -> canonical reconciliation -> conflict quarantine (when applicable) -> NORMALIZED Parquet -> Manifest/Catalog and lineage.
- CI must not start the Windows client, import a native desktop runtime, or require a Windows runner. A later native-client smoke is optional operational verification only, not a release gate.
- The production collection CLI already invokes `CorporateActionReconciliationPipeline.collect_and_publish()`; the adjustment-factor publisher reads only the latest canonical `corporate_actions` snapshot and records its manifest as the DERIVED factor dataset parent.
- The remaining acceptance work is a three-provider pipeline E2E fixture (AKShare + BaoStock + TQCenter) and one consolidated CI run after the documentation/test updates. The latest prior focused run is 93 passed in Run 50244300013; it predates this acceptance clarification.
- Historical notes elsewhere in this file describing Windows verification as pending are historical status snapshots. They do not represent a current blocker or a required acceptance step.

### D04 unified corporate-action pipeline acceptance update (2026-12-18)

- The six-item review is now reconciled against the implementation:
  1. TQCenter legacy status compatibility: implemented and covered by unit tests.
  2. Historical legacy `action_id` migration: intentionally not required. The prior data was unpublished test data; the project starts formal ingestion from an empty canonical store. Stable business IDs are used for new facts.
  3. Multi-source enrichment, conflict quarantine and repeat-collection idempotency: implemented and covered by focused tests, including source-lineage union and same-source ambiguity isolation.
  4. Production collection orchestration: implemented. `scripts/collect_corporate_actions.py` invokes `CorporateActionReconciliationPipeline.collect_and_publish()`.
  5. Adjustment-factor consumption of canonical facts: implemented and now has an end-to-end publication test verifying latest canonical snapshot selection, previous trading-session close lookup from stock_daily Parquet, derived factor Parquet output, and Manifest parent lineage.
  6. Progress documentation and consolidated CI: this update records the acceptance evidence; the focused workflow passed after the final test correction.
- Latest focused CI: commit `5d823fc931e2e673629cb5c91d65af514e175669`, Run [50260414426](https://github.com/billowy-ai/AShareData/actions/runs/50260414426), **93 passed in 5.60s**. Both local collection CLI validation and focused corporate-action tests passed.
- The factor E2E fixture confirms the previous close is taken from 2025-06-09 (10.20), not the ex-date close on 2025-06-10 (9.95), and checks the calculated theoretical ex-price and factor.
- Remaining hardening: add a dedicated repeated factor-publication test to define and verify derived-output idempotency; verify missing prior-close and invalid/conflicting event behavior; rerun the bounded live AKShare row audit and BaoStock sample mapping check when appropriate. These are distinct from the now-passing mock/fixture CI.
- TQCenter CI acceptance uses injected deterministic responses through the full pipeline. Windows desktop execution remains optional and is not a blocker. GitHub Actions must remain limited to code tests and small, bounded live samples; no full-history or market-wide collection.

### D04 复权因子幂等与安全边界验收（2026-12-18）

- 在复权因子发布器中增加内容级幂等检查：同一 canonical corporate_actions 父快照已发布且计算结果未变化时，返回 `already_published`，不重复创建 DERIVED snapshot；不同 run_id 重试也保持幂等。
- 增加缺少前一交易日收盘价的拒绝发布测试：即使行情目录中存在其他证券的 Parquet，目标证券缺少除权日前收盘价仍会报错，且不会创建 adjustment_factors Manifest。
- 增加冲突公司行为安全测试：冲突进入 quarantine，不会覆盖 canonical 事实；复权因子只消费 latest canonical snapshot。
- 修正缺前收测试夹具，明确区分“完全没有行情 Parquet”与“存在行情文件但目标证券没有前收”两种错误路径。
- 最新专项 CI：commit `fcf60c11d04493d5f80890250201bdde06fd6927`，Run [50288101830](https://github.com/billowy-ai/AShareData/actions/runs/50288101830)，**96 passed in 9.53s**；本地正式采集 CLI 的 `py_compile` 与 `--help` 检查也通过。
- 此次 CI 为 mock/fixture 与本地 CLI 验证，不代表已完成 AKShare/BaoStock 历史公司行为全量采集，也不代表 TQCenter Windows 客户端已做现场验证。GitHub Actions 仍只执行代码测试和有界接入测试。

### B1.5 本地日线 RAW → NORMALIZED 发布入口（2026-12-18）

- 新增 `RawDailyBarsCollector`，保留 BaoStock/AKShare/TQCenter 供应商原始字段，并补充统一证券代码与交易日期范围信息。
- 新增 `scripts/collect_daily_bars.py`：通过 CollectionEngine 发布 RAW JSONL 和 Manifest；随后执行单位换算、未复权行情标准化、质量验证和 NORMALIZED Parquet 发布。
- NORMALIZED Manifest 以 RAW Manifest 为 parent，并与 RAW 一同登记 DuckDB Catalog。
- 支持多证券和本地完整日期范围；CI 小样本边界不进入生产 collector。TQCenter 通过本地注入 callable 接入，CI 不运行 Windows 客户端。
- CI Run [50288997485](https://github.com/billowy-ai/AShareData/actions/runs/50288997485) 成功：**38 passed in 1.98s**；CLI 编译及帮助输出检查通过。
- 仍未完成：BaoStock/AKShare 日线真实样本逐行核验、跨源价格/成交量/成交额差异审计，以及 TQCenter 本地真实客户端验证。不能将本次 mock/fixture 测试表述为真实行情覆盖验收。



## TQCenter 批量证券基础资料适配（2026-12-19）

- 已按本地模式官方文档接入 get_stock_info_batch，新增有界 1..10 只证券的 native adapter 和 TQCenterBatchSecurityMasterCollector。
- 请求必须显式给出带市场后缀的证券代码；拒绝重复代码、缺失返回、额外返回、错误 ErrorId、无名称及证券身份冲突。
- RAW 记录保留通达信返回字段；NORMALIZED security_master 当前只映射代码、名称和上市日期，其他财务、股本、股东人数、ST/资格和行业地域字段不混入 security_master。
- 手动单证券 smoke 增加 --source tqcenter，要求本地 Windows TQCenter 客户端；不会在 GitHub Actions 调用。
- 新增 fixture 测试覆盖批量请求边界、顺序、字段保留和异常响应。
- 官方文档：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hlnuonsp0amo.html
- 当前仅为代码实现与离线测试待集中 CI；TQCenter Windows 原生验证、历史覆盖和财务字段 PIT 语义均未完成。


## TQCenter 证券主数据本地批次发布入口（2026-12-19）

- 新增 scripts/collect_security_master.py，支持显式证券代码逗号列表或 UTF-8 codes file。
- 代码按每批最多 10 只分组，调用 get_stock_info_batch；不调用全市场列表发现接口，也不在 GitHub Actions 运行真实采集。
- 每批发布 RAW JSONL/Manifest 和 NORMALIZED Parquet/Manifest；NORMALIZED Manifest 绑定对应 RAW parent，记录统一 snapshot_id 与 batch 序号。
- 重跑同一 snapshot/run_id 会复用已完成的 RAW 和 NORMALIZED Manifest，不重复请求或覆盖 Parquet。
- 新增 11 只证券跨两批的 fixture E2E 测试，覆盖批次大小、lineage 和重复运行幂等。
- Windows 原生验证尚未执行；当前仅完成代码与 fixture 验证。


- 2026-12-19 集中 CI Run #48：448 passed，0 failed，3 warnings；11 只证券跨两批的 RAW/NORMALIZED lineage 和幂等重跑测试通过。Windows 原生 TQCenter smoke 未执行。
