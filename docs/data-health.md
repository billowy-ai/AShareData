# D1.9 全局数据健康度分析

## 目标和范围

D1.9 建立统一的 Data Health 入口，覆盖数据集、来源和仓库全局三个层次。首版只读取 DuckDB MetadataCatalog 中的来源、Manifest、文件登记和 lineage 元数据；不扫描 Parquet payload，不请求任何外部数据源。

六个维度：完整性（Manifest 行数/文件登记）、准确性（已存在的质量报告状态）、及时性（数据日期与可配置阈值）、一致性（来源登记和 Schema 版本证据）、可靠性（来源运行历史；首版没有运行历史时保持 unknown）、可追溯性（RAW/派生 Manifest 父级关系）。

## 状态与评分

状态包括 pass、fail、warning、partial、unknown、not_assessed。缺少证据时维持 unknown/not_assessed；不将未验证来源或缺失历史覆盖当作失败分数，也不当作通过。每项指标保留证据。未知维度不进入维度加权分；报告同时输出已评估数据集数、维度覆盖率和关键阻断项。首版不计算跨数据集全局分数：不同数据域的关键性、样本分母和研究用途不同，简单平均会误导；先输出逐数据集分数和全局状态，待配置数据域权重与覆盖基准后再计算聚合分数。

来源 registry 的 validated 是配置登记状态，不是运行成功率。采集引擎现在记录每次 success/failed/reused 尝试；近 30 日少于 5 次有效尝试一律标记 warning；达到 5 次后，成功率不低于 99% 才标记 reliability pass，低于 95% 标记 fail，其余为 warning。reused 幂等命中不计入成功率分母。无运行历史仍为 unknown。PIT 未来信息泄漏和 RT-001..RT-114 真实数据验收仍以专门检查及真实证据为准，本报告不会自动升级 RT 状态。

## 使用

```bash
PYTHONPATH=src python scripts/analyze_data_health.py \
  --catalog metadata/catalog.duckdb \
  --output metadata/health_reports/latest.json \
  --freshness-days 7
```

默认仅读取 DuckDB 元数据，成本与 Manifest 数量相关；不遍历数据文件。无 catalog/无数据集时返回 not_assessed，不创建虚假的健康分数。

## 当前边界与后续扩展

当前运行历史可计算采集成功/失败率和最近成功/失败时间；尚未单独统计每个内部重试次数。没有全量覆盖基准，因此历史覆盖率为 unknown；没有独立多源基准，因此准确性只反映已有质量报告；PIT 风险、行业/概念历史快照差异和真实数据验收需要专用检查器。后续应建立数据域覆盖基准、独立多源对照样本和 PIT 专项检查器，并接入行业/概念成分差异分析。

### CLI 参数补充

- `--reliability-window-days 30`：来源运行成功率的滚动统计窗口。
- `--weights-json '{"completeness":1,"accuracy":1,"timeliness":1,"consistency":1,"reliability":1,"lineage":1}'`：可覆盖六维权重。
- 来源运行历史仅统计 CollectionEngine 已自动登记的尝试；幂等复用不进入成功率分母。


## 覆盖率、多源准确性与 PIT 专项证据

健康度 Catalog 提供显式证据登记 API：

- `register_health_coverage_target`：登记数据集/范围的预期分母（证券数、交易日数或证券-交易日组合数由调用方明确定义）。
- `record_health_coverage`：登记已覆盖数量和测量证据。健康度只使用最近且不晚于报告时点的观测；没有分母或观测时保持 unknown。覆盖率 >=99% 为 pass，95%–99% 为 warning，低于 95% 为 fail。
- `record_health_comparison`：登记两数据源在同一范围内的样本量和差异量。样本少于 10 只标 warning；差异率 >5% 为 fail，>1% 为 warning。比较类型可用 `price_bar`、`index_bar`、`industry_membership`、`concept_membership` 等。
- `record_health_pit_finding`：持久化 PIT 审计结果。error/critical 且发现数大于 0 会阻断对应数据集健康状态；没有 PIT 审计记录仍为 unknown。

### PIT 审计工具

`audit_pit_records(records, as_of_date, knowledge_cutoff)` 对调用方提供的有界记录检查：
- 缺失 `available_at`；
- `available_at` 晚于 knowledge cutoff 的未来信息；
- effective query 中混入 `snapshot_only`；
- 无效/倒置的 `valid_from` / `valid_to` 区间。

CLI 可通过 `--pit-audit-json` 和 `--pit-dataset` 导入一份受控 JSON 审计样本。输入包含 `as_of_date`、带时区的 `knowledge_cutoff` 和 `records`。不自动读取/扫描全量 Parquet，也不自动调用数据源。

行业/概念成分差异通过 comparison_type 分别登记；必须保持 taxonomy、taxonomy_version、source、snapshot_date 和有效期语义，不得把 snapshot-only 观测当作业务有效期。


准确性维度只有存在独立多源比较证据时才给出 pass/warning/fail。单一来源的 quality_status=passed 只作为辅助证据，不等价于独立准确性验证；因此准确性维度仍为 unknown。


覆盖率多个 scope 不做简单平均，采用各 scope 中最低的实测覆盖率作为该数据集的保守覆盖评分，避免完整的小范围掩盖其他范围缺口。多源成员对账会将一侧缺失的 taxonomy/version/category/snapshot_date scope 计入差异，不会只比较交集。


### 行业与概念成分快照对账 API

- `compare_membership_snapshots(..., category_field="industry_code")`：行业成员对账。
- `compare_membership_snapshots(..., category_field="concept_code")`：概念成员对账。
- 两边必须使用相同 taxonomy、taxonomy_version、分类代码和 snapshot_date；不同范围不混合比较。
- `record_membership_snapshot_comparison(catalog, ...)` 将有界对账结果写入健康度证据库。仅一侧出现的范围会按完整差异计入，不会被忽略。
- 样本量不足 10 时准确性结果保持 warning；需扩大受控样本后才能判定 pass/fail。


## D1.9.3 最终离线验收

- 最终批次 CI：[Run #19](https://github.com/billowy-ai/AShareData/actions/runs/50354151969) 成功，**339 passed、0 failed、3 warnings**。
- 通过 Python 3.12 compileall。
- Live Smoke 按约定跳过；本轮没有真实数据采集，也没有 TQCenter Windows 验证。
- 报告 Schema：`1.2.0`。
- RT-001–RT-114 状态未更改。真实数据覆盖和业务一致性仍需后续有界实测。


## D2.1 真实数据验收台账接入

健康度 CLI 默认读取唯一真实数据验收台账 `docs/real-data-validation-plan.md`，将 RT-001 至 RT-114 的条目导入报告的 `real_data_validation` 区域。

- 台账仍是唯一人工维护的状态来源；解析器只读取，不写回、不升级状态。
- 报告提供各状态计数、L1-L4 涉及数量和逐项 RT 记录（目标、范围、层级、原始状态文本）。
- 状态统一映射为 passed、partial、not_tested、environment_limited、failed、not_applicable；未知状态或重复 RT ID 会使报告生成失败，避免静默漏项。
- 未通过数量包含部分通过、未验证、环境受限、失败和不适用；不将 CI、fixture 或离线测试结果映射成真实数据通过。
- 可通过 `--validation-ledger` 指定另一份受控 Markdown 台账；默认路径为仓库权威台账。

示例：

```bash
PYTHONPATH=src python scripts/analyze_data_health.py \
  --catalog metadata/catalog.duckdb \
  --validation-ledger docs/real-data-validation-plan.md \
  --output metadata/health_reports/latest.json
```

此项只完成验收状态的可机器读取和报告聚合；各 RT 项仍以台账中的原始真实证据状态为准。


## D2.2 采集运行证据

CollectionEngine 的每次执行记录继续写入 DuckDB `collection_attempts`，并新增显式 `retry_count`：

- success / failed / reused 分开统计；reused 幂等命中不计入成功率分母。
- 成功运行记录真实发生的重试次数；达到重试上限后失败记录重试次数。
- Catalog 同时提供来源级和数据集级滚动运行统计，包括成功/失败/复用次数、重试次数、耗时累计和最近成功/失败时间。
- Data Health 报告新增 `collection_runs`，逐数据集暴露运行统计；新增有界 `collection_attempts` 明细，包含 run_id、source_id、dataset_name、status、retry_count、row_count、duration_ms、Manifest ID 和数据日期边界。明细默认最多 500 条（Catalog API 上限 5000），并刻意排除原始错误消息，避免健康报告传播可能含敏感内容的异常文本；来源摘要增加 retry_count。
- 旧 Catalog 通过 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` 兼容迁移，旧记录的 retry_count 默认为 0（代表历史上未记录，不代表历史上没有发生重试）。

该证据只覆盖 CollectionEngine 登记的运行；绕过 CollectionEngine 的脚本或手工采集不会自动出现在运行统计中。


## D2.3 覆盖率分母基准与证据导入

`configs/health/coverage-benchmarks.json` 定义各数据域覆盖率的统计单位、scope 维度、分母规则、分子规则、排除口径和关联 RT 编号。它只定义“如何测量”，**不预填 expected_count**，避免把估算数量当作真实覆盖分母。

已覆盖证券主数据、交易日历、股票/指数日线、指数成分、公司行为、证券事件、财务、行业/概念成员快照和股东行为等数据域。

通过 `scripts/register_health_coverage.py --input <evidence.json>` 导入有界测量结果。每个 target 必须包含：
- 与基准定义匹配的 scope；
- 来自独立参考范围的正整数 expected_count；
- denominator_evidence.reference、method、measured_at（带时区）。

每个 observation 必须包含 observed_count、带时区 measured_at，以及 reference 和 method。没有分母证据、scope 不匹配或观察没有对应 target 时拒绝导入。Catalog 保留分母证据，Data Health 报告同时展示分母和观测证据。

当前模板不代表已取得任何数据域的真实分母；没有导入实测分母的覆盖率仍为 unknown。历史股票覆盖必须使用证券×交易日可交易配对分母，并明确上市前、退市后和经核实停牌排除项；行业/概念快照不能冒充业务有效区间。


## D2.4 有界真实 Smoke 证据包导入

真实测试完成后，可用 `scripts/import_real_data_validation_evidence.py --input <evidence.json>` 将证据引用关联到 RT 编号。导入记录必须包含：
- 已存在的 RT ID、带时区测试时间、provider/API、分支和 Git commit SHA；
- 明确的受限 scope（证券/指数/日期范围等）和正整数 max_rows / max_requests / max_items；
- L1-L4 各层级的结果；
- 报告路径，以及 RAW 路径、Manifest ID 或 run_id 至少一项。

导入器拒绝未知 RT ID、无界样本、无效 Git SHA、缺少报告/原始证据引用和疑似凭证字段。相同 RT/provider/API/commit/time 的相同证据重复导入幂等；相同身份但内容不同会报冲突。

证据记录只追加到 Catalog，并在 Data Health 的 `real_data_validation.evidence_records` 展示；**不会修改 Markdown 台账状态**。只有人工核验报告、原始数据和独立参考依据后，才可更新 RT 状态和 L1-L4 结论。不要将凭证、完整原始行情或带签名参数的临时 URL 放入证据包。


## D2.5 汇总报告与复现保证

D2 报告 Schema 升级为 `1.2.0`，包含：
- 数据集六维健康状态与证据；
- 来源级、数据集级采集运行统计；
- 有界单次采集明细（不含原始错误文本）；
- RT 台账状态统计、L1-L4 分布、逐项 RT 记录；
- 已导入的真实测试证据引用和层级结果。

固定 `as_of`、Catalog 内容和台账内容时，报告必须可重复生成。RT 台账没有通过的项目不会因 Catalog 里存在证据记录而自动变为通过；没有 Catalog 观测或可信分母的覆盖率仍为 unknown。报告生成不扫描 Parquet payload，也不发起外部请求。


## D2.6 最终离线回归验收

- 批次 CI：[Run #23](https://github.com/billowy-ai/AShareData/actions/runs/50358304759) 成功。
- Python 3.12 `compileall` 通过。
- **364 passed、0 failed、3 warnings**。
- Live Smoke 按策略跳过；本轮没有请求 BaoStock、AKShare 或 TQCenter 真实数据接口。
- 没有扫描 Parquet 全量数据，没有执行全市场或全历史采集。
- RT-001～RT-114 的真实验收状态未被本轮离线 CI 或证据工具自动升级。
- 最终报告 Schema：`1.2.0`。

D2 完成的是“真实数据验收证据接入、组织和健康度呈现能力”，不代表 114 项真实数据验收已经完成。真实接口、字段正确性、历史覆盖和业务一致性仍按 RT 台账分批有界验证。


## D3.1 初始有界 Smoke 执行器

新增手动命令 `scripts/run_real_data_smoke.py`，当前只开放以下明确映射：

| RT ID | 来源 | 接口 | 约束 |
|---|---|---|---|
| RT-007 | BaoStock | `query_trade_dates` | 单次请求，最多 10 个日历日 |
| RT-008 | AKShare Sina calendar | `calendar_trade_date_hist_sina` | 单次请求，最多 10 个目标日；该接口本身无日期参数，返回轻量日期列表后本地过滤 |
| RT-017 | BaoStock | `query_history_k_data_plus` | 单只证券、最多 10 个日历日、未复权 |
| RT-018 | AKShare Eastmoney | `stock_zh_a_hist_em` | 单只证券、最多 10 个日历日、未复权 |

示例：

```bash
PYTHONPATH=src python scripts/run_real_data_smoke.py \
  --test-id RT-018 \
  --security-code 600000.SH \
  --start-date 2026-12-01 \
  --end-date 2026-12-10 \
  --max-rows 10
```

执行器不重试；将 provider-native RAW、NORMALIZED 样本、报告和 D2 兼容 evidence.json 保存到独立 run 目录。失败也保留空/已返回 RAW、错误类型和证据报告，不把异常文本或凭证写入证据。默认只把 L1 标为 passed（响应结构/规范化链路通过），L2-L4 保持 not_tested；本地质量规则结果单独记录，不等价于独立数据正确性核验。

导入证据：

```bash
PYTHONPATH=src python scripts/import_real_data_validation_evidence.py \
  --input metadata/real_data_smoke/<run-id>/evidence.json
```

当前未开放 TQCenter RT-009/RT-019：需要 Windows + 已授权客户端。其他 RT 编号也不能通过参数绕过白名单。此执行器仅供人工手动运行，不接入自动 CI，不执行全市场/全历史请求。


### D3.1 离线回归结果（2026-12-19）

- Batch CI [Run #24](https://github.com/billowy-ai/AShareData/actions/runs/50359228368)：**success**。
- Python 3.12 compileall 通过；完整测试 **369 passed、0 failed、3 warnings**。
- Live Smoke 按策略 skipped；没有调用真实 BaoStock/AKShare 接口。
- 首批执行器的单元测试覆盖 RT 映射、10 日范围、单证券约束、RAW/NORMALIZED 保存、失败证据保留，以及与 D2 evidence importer 的兼容性。
- D3.1 仅表示离线执行器通过，不代表 RT-007/008/017/018 的真实数据验收已通过。


### D3.2 指数日线 Smoke 扩展（离线实现，待 CI）

在首批日历/股票日线基础上，Smoke 白名单增加：
- RT-032：BaoStock 指数日线，单指数、最多 10 个日历日，未复权。
- RT-033：AKShare Eastmoney 指数日线，单指数、最多 10 个日历日，使用当前 `index_zh_hist_em`（旧版接口兼容仍由 adapter 处理）。

调用示例：

```bash
PYTHONPATH=src python scripts/run_real_data_smoke.py \
  --test-id RT-032 --index-code 000001.SH \
  --start-date 2026-12-01 --end-date 2026-12-10 --max-rows 10
```

这两项只扩展离线执行器和 mock 测试覆盖；真实数据 Smoke 仍需人工运行，L2-L4 不自动通过。


### D3.2 指数日线 Smoke 回归结果（2026-12-19）

- Batch CI [Run #25](https://github.com/billowy-ai/AShareData/actions/runs/50359819509)：**success**。
- Python 3.12 compileall 通过；完整测试 **371 passed、0 failed、3 warnings**。
- Live Smoke skipped；没有调用真实指数行情接口。
- RT-032/RT-033 的执行器离线契约和质量校验通过；真实 L1-L4 状态仍以台账为准。


### D3.3 指数成分快照 Smoke 扩展（离线实现，待 CI）

新增：
- RT-038：BaoStock 历史指数成分快照，单指数、单个 snapshot_date、最多 10/100 条（CLI 默认 10、最大 100）。
- RT-039：AKShare 当前指数成分快照，单指数、单次请求、最多 100 条；必须使用 Asia/Shanghai 当日日期。
- 输出统一标记 `temporal_semantics=snapshot_only`，不推断成员有效区间，也不允许将当前快照回填历史。
- 超过 max_rows 直接拒绝；真实接口仍需人工运行。

示例：

```bash
PYTHONPATH=src python scripts/run_real_data_smoke.py \
  --test-id RT-038 --index-code 000016.SH --snapshot-date 2026-12-18 --max-rows 100
```


### D3.3 指数成分快照 Smoke 回归结果（2026-12-19）

- Batch CI [Run #26](https://github.com/billowy-ai/AShareData/actions/runs/50360428173)：**success**。
- Python 3.12 compileall 通过；完整测试 **375 passed、0 failed、3 warnings**。
- Live Smoke skipped；没有请求 BaoStock 或 AKShare 的真实指数成分接口。
- 离线测试确认 RT-038/RT-039 都输出 snapshot-only 语义；RT-039 不允许历史日期，首批执行器只开放 CSI 50（000016.SH）并限制 50～100 行。


### D3.4 公司行为 Smoke 扩展（离线实现，待 CI）

新增两个严格受限入口：
- RT-051 BaoStock：单只证券、单个自然年度、year_type=operate/report、最大行数默认 10 且不超过 100。BaoStock 接口本身按年查询；执行器在 API 读取时就传入 max_rows，超限即停止。
- RT-052 AKShare：单只证券、一个已知 ex_date、一个 indicator（分红/配股）、单次请求、最大行数默认 10 且不超过 100。

不调用 AKShare 全历史 `stock_dividend_cninfo`，不遍历证券列表。当前仅保留 provider-native RAW；公司行为经济字段的统一映射属于 L2，必须独立核验后另行完成，因此 NORMALIZED 结果为空且 L2-L4 均为 not_tested。该阶段只证明接口请求和有界响应能力。


### D3.4 公司行为 Smoke 回归结果（2026-12-19）

- Batch CI [Run #28](https://github.com/billowy-ai/AShareData/actions/runs/50361545004)：**success**。
- Python 3.12 compileall 通过；完整测试 **379 passed、0 failed、3 warnings**。
- Live Smoke skipped；没有请求 BaoStock 或 AKShare 公司行为真实接口。
- RT-051/RT-052 仅证明单证券、单年度/单除权日、最大行数约束和 RAW 证据流程。公司行为经济字段映射尚未由本 Smoke runner 验收，L2-L4 保持 not_tested。


## D3.5 ST/退市事件 Smoke 的来源阻断项

当前没有足够依据开放 ST/停复牌/退市事件 Smoke：
- AKShare 当前 ST 名单属于当前状态快照，不能证明历史实施/撤销日期。
- BaoStock 行情中的 `isST` 是日频辅助标记，不等价于公告事件，也不能可靠区分完整的 ST/*ST 生命周期。
- 交易所退市名单可辅助终止上市事件，但不覆盖 ST 实施、撤销和风险警示变更。
- TQCenter 历史事件能力尚未完成 Windows 原生验证。

因此暂不将上述快照或日频标记包装成历史事件。只有找到带公告日期/生效日期、可追溯来源的事件接口或公告证据链后，才增加 RT-060～RT-068 Smoke。

## D3.6 L2-L4 独立验收证据门禁

证据导入器进一步约束层级声明：
- L2 的 passed/partial/failed 必须带独立来源 reference：来源、引用、比较方法、带时区核验时间和样本量。
- L3 的 passed/partial/failed 必须带分子/分母计数、分母和分子证据引用、带时区测量时间；观测数不能超过分母。
- L4 的 passed/partial/failed 必须带业务规则检查 ID、结果、证据引用和规则集版本。
- 缺少对应证据时拒绝导入，不允许仅凭本地 Schema/quality 通过宣称 L2-L4 通过。
- 即使证据导入成功，也只追加 Catalog 记录，不修改 RT Markdown 状态；人工审阅后才更新台账。



### D3.6 L2-L4 证据门禁回归结果（2026-12-19）

- Batch CI [Run #29](https://github.com/billowy-ai/AShareData/actions/runs/50361976135)：**success**。
- Python 3.12 compileall 通过；完整测试 **382 passed、0 failed、3 warnings**。
- L2 缺少独立参考、L3 缺少分母/分子证据或观测数超过分母、L4 缺少版本化业务检查时，证据导入会拒绝。
- RT 状态仍只由人工维护权威台账；本轮没有执行任何真实数据 Smoke。


## Real-data evidence package integrity (report schema 1.3.0)

Evidence imported into the Catalog carries two separate verification results:

- `artifact_integrity_verification`: verifies SHA-256 and byte size for RAW, NORMALIZED and report artifacts, plus their evidence references and package-root boundaries.
- `artifact_manifest_verification`: verifies the versioned `manifest.json` digest and binds its RT test ID, run ID, provider/API, branch, commit, tested timestamp, bounded scope and artifact declarations to the evidence record.

New hashed Smoke packages emit a `manifest.json` (schema `1.0.0`). The manifest is not self-hashed; its SHA-256 is stored in `evidence.json` as `manifest_id` and `manifest_sha256`. Pre-manifest D3.7/D3.8 packages remain importable: artifact hashes are still checked, while their absent manifest is explicitly `legacy_unverified`. New Smoke packages set `manifest_required=true`; missing or invalid manifests are rejected.

The `real_data_validation.evidence_integrity_summary` section counts verified, legacy-unverified and missing artifact/manifest verification states. Per-record fields expose `artifact_integrity_status` and `manifest_status`. Importing evidence never changes the authoritative RT ledger status. Hashes and manifest consistency establish package integrity and identity linkage, not provider authenticity or data correctness.


The evidence import CLI accepts `--evidence-base-dir`; when omitted, it uses the directory containing the input `evidence.json` as the package root. This keeps the normal one-folder Smoke export/import flow usable without weakening the importer’s path-boundary check.
