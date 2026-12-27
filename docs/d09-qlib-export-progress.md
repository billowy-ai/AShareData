# D09 — Qlib 研究数据出口进度

## 本轮交付范围

D09 当前执行口径为 Qlib 数据出口闭环：从已发布的 `stock_daily_preferred` Parquet manifest 导出按证券拆分的 Qlib CSV，再调用用户本机 Qlib 仓库中的官方 `scripts/dump_bin.py` 转换为 BIN。此任务不把 Alpha158/191 因子计算、财务/股东/行业因子研究算法提前混入数据出口；这些属于后续研究数据生产任务，必须建立在相应上游数据和 PIT 口径验收之后。

## 已有能力

- CSV 导出仅读取质量状态为 `passed` 的 preferred daily manifest；读取时校验 Catalog 记录的每个 Parquet 文件 SHA-256、路径必须位于 data root 内，且总行数必须与 Manifest 一致。
- 要求提供完整的行情覆盖审计；范围内冲突默认阻断，显式 override 时在导出 manifest 留痕。
- 支持 raw 和 qfq 两种导出口径；qfq 必须提供 adjustment manifest，并显式声明复权因子历史覆盖已经核验。
- CSV 按 Qlib CN 命名规则生成 `SH600000/SZ000001/BJ...` 文件。
- 官方 Qlib `dump_bin.py` 包装器，不复制或重写 Qlib 转换逻辑。

## 本轮强化

1. 修复 QFQ 历史窗口边界：复权因子计算保留导出起始日之后的全部公司行为，包括导出结束日之后的除权事件。历史 QFQ 价格需要后续公司行为信息，不能只截取导出区间内的事件。
2. CSV manifest 增加版本号、UTC 生成时间、代码版本、输入 manifest ID、覆盖审计 SHA-256、公司行为行数、证券/行数和逐文件 SHA-256。
3. BIN 转换前验证 CSV 列、证券代码、日期顺序、OHLC 关系、数值有限性、成交量/金额非负、factor 正值。
4. 若 CSV 目录含导出 manifest，转换前逐文件校验 SHA-256、行数、证券集合、日期范围及总行数，防止 CSV 被修改后继续转换。
5. BIN 转换后验证 calendar 日期与 CSV 日期并集一致、`instruments/all.txt` 与输入证券集合一致、每只证券恰好具备 7 个日频字段 BIN，并检查二进制文件尺寸、起始索引和 SHA-256。
6. 生成转换 manifest，记录输入审计、输出审计、Qlib 路径、转换脚本路径、生成时间和 BIN 文件校验值。

## BIN 一致性门禁补强（本轮）

- CSV 输入审计为每只证券记录首末交易日和行数。
- BIN 验收逐证券检查 `instruments/all.txt` 的起止区间是否与 CSV 完全一致。
- 每个日频字段 BIN 的字节数必须严格等于 `(CSV 行数 + 1) × 4`；首个 float32 必须等于该证券首个交易日在 Qlib 全局日历中的零基索引。
- 因此，BIN 截断、额外尾部数据、错误起始偏移和证券有效区间错位都会阻断验收，而不再只检查“文件存在且非空”。
- 新增离线回归用例覆盖 BIN 截断和 instrument 区间错配。该批次尚未触发 Actions，测试结果以集中 CI 为准。

## 使用方式

D09 采用“先计划、再审计、最后导出”的顺序，解决审计报告必须绑定导出证券集合、但导出又必须先通过审计的循环依赖。计划文件会固定证券集合、逐证券首末日期和行数；最终导出会重新读取原始行情并逐项比对计划，同时验证生命周期/QFQ 审计报告引用的计划 SHA-256。

**1. 先生成精确行情覆盖审计**，覆盖审计日期范围必须与后续计划一致：

```powershell
$env:PYTHONPATH = "src"
# 在此执行现有 D03 preferred daily coverage audit，输出 exact-range-market-daily-coverage-audit.json
```

**2. 生成不可覆盖的 Qlib 导出计划：**

```powershell
python scripts/plan_qlib_export.py `
  --stock-daily-manifest <quality-passed-stock-daily-preferred-manifest-id> `
  --start-date 2015-01-01 --end-date 2026-12-31 `
  --catalog-path metadata/catalog.duckdb `
  --data-root data `
  --output data/derived/qlib/plans/v1/qlib_export_plan.json
```

**3. 从 Catalog 生成生命周期区间和复权审计输入：**

```powershell
python scripts/prepare_qlib_audit_inputs.py `
  --csv-manifest data/derived/qlib/plans/v1/qlib_export_plan.json `
  --lifecycle-events-manifest <quality-passed-security_lifecycle_events-manifest-id> `
  --adjustment-manifest <quality-passed-adjustment_factors-manifest-id> `
  --catalog-path metadata/catalog.duckdb `
  --data-root data `
  --output-dir data/derived/qlib/audit-inputs/v1
```

**4. 审阅来源覆盖证据后生成门禁报告。** evidence 模板默认未验证，不能直接改成 true；必须先证明导出证券全集、历史区间，以及没有因子的证券确实经过完整公司行为检查。

```powershell
python scripts/audit_qlib_lifecycle_coverage.py `
  --csv-manifest data/derived/qlib/plans/v1/qlib_export_plan.json `
  --lifecycle-jsonl data/derived/qlib/audit-inputs/v1/security_lifecycle.jsonl `
  --source-evidence-json data/derived/qlib/audit-inputs/v1/lifecycle-source-coverage-evidence.json `
  --catalog-path metadata/catalog.duckdb `
  --source-manifest-dataset security_lifecycle_intervals `
  --output data/derived/qlib/audits/v1/lifecycle-coverage.json

python scripts/audit_qlib_adjustment_coverage.py `
  --csv-manifest data/derived/qlib/plans/v1/qlib_export_plan.json `
  --factor-jsonl data/derived/qlib/audit-inputs/v1/adjustment_factors.jsonl `
  --source-evidence-json data/derived/qlib/audit-inputs/v1/adjustment-source-coverage-evidence.json `
  --catalog-path metadata/catalog.duckdb `
  --source-manifest-dataset adjustment_factors `
  --output data/derived/qlib/audits/v1/adjustment-coverage.json
```

raw 模式不需要执行复权审计，也不传 adjustment manifest；qfq 模式必须执行并通过复权审计。

**5. 最后导出 CSV。** 导出命令必须引用同一个计划文件，且计划 SHA、证券集合、日期边界和逐证券行数必须全部一致：

```powershell
python scripts/export_qlib_csv.py `
  --stock-daily-manifest <quality-passed-stock-daily-preferred-manifest-id> `
  --export-plan-json data/derived/qlib/plans/v1/qlib_export_plan.json `
  --coverage-audit-json <exact-range-market-daily-coverage-audit.json> `
  --lifecycle-audit-json data/derived/qlib/audits/v1/lifecycle-coverage.json `
  --price-mode raw `
  --start-date 2015-01-01 --end-date 2026-12-31 `
  --output-dir data/derived/qlib/csv/v1
```

qfq 模式额外传入 `--adjustment-manifest`、`--adjustment-audit-json` 和
`--factor-coverage-verified`。所有输出目录均使用独立版本目录，禁止覆盖已有版本。

再指定本机 Qlib checkout 执行官方 BIN 转换：

```powershell
python scripts/convert_qlib_csv_to_bin.py `
  --qlib-root D:\\workspace\\qlib `
  --csv-dir data/derived/qlib/csv/v1 `
  --qlib-dir data/derived/qlib/bin/v1
```


BIN 结构检查通过后，使用同一 Python 环境从 Qlib DataProvider 读回，并与 CSV 的日期和 7 个字段逐项比较：

```powershell
python scripts/validate_qlib_provider.py `
  --qlib-dir data/derived/qlib/bin/v1 `
  --csv-dir data/derived/qlib/csv/v1 `
  --output data/derived/qlib/bin/v1/qlib_provider_readback.json
```

默认数值容差为绝对误差 `1e-5`、相对误差 `1e-6`；日期集合必须完全一致，任何字段缺失、空值或超差都会失败。读回前还会校验 CSV 导出 manifest 与 BIN 转换 manifest 的 SHA-256 绑定，并重新核验 calendar、instruments 和每个 feature BIN 文件，避免拿旧 BIN 或被修改的 BIN 对账。该脚本需要在已安装 Qlib 的 Python 环境执行。

每次导出使用全新的版本目录；脚本拒绝覆盖非空目录。生产导出建议传入 `--code-version`，或设置 `ASHAREDATA_CODE_VERSION` 为不可变 Git SHA/构建版本。

## 复权因子审计 JSON 契约

QFQ 导出还必须传入 `--adjustment-audit-json`。报告要求 `status=complete`、`source_coverage_verified=true`，`expected_start_date` 与导出起始日一致，`covered_through_date` 不早于导出结束日，`covered_symbols` 与导出证券集合完全一致，并且 `missing_security_count`、`missing_factor_count`、`conflict_count`、`unknown_terms_count` 均为 0。该报告必须由复权因子上游覆盖审计生成；单独传入 `--factor-coverage-verified` 不再足以绕过缺失报告。

## 生命周期审计 JSON 契约

Qlib CSV 导出必须传入 `--lifecycle-audit-json`。报告必须针对相同的导出起止日期和完全相同的 Qlib 证券代码集合，并包含：`status=complete`、`source_coverage_verified=true`、`missing_security_count=0`、`conflict_count=0`、`unknown_interval_count=0`、`covered_symbols`。`covered_symbols` 使用 `SH600000/SZ000001/BJ...` 格式，必须与 CSV 文件名证券集合完全一致。来源覆盖声明应来自已经核验的生命周期来源范围；不能因未观察到退市事件就推断证券在整个区间持续有效。

## 验收边界

| 项目 | 状态 | 说明 |
|---|---|---|
| CSV 导出代码 | 已实现 | 依赖 quality-passed preferred manifest、行情覆盖审计和生命周期审计；逐证券 manifest 记录首末日期 |
| 生命周期覆盖报告生成器 | 已实现，待真实来源证据 | 从 security_lifecycle JSONL 与来源覆盖证据生成精确证券范围报告 |
| 复权覆盖报告生成器 | 已实现，待真实来源证据 | 从 adjustment_factors JSONL 与公司行为覆盖证据生成 QFQ 门禁报告 |
| QFQ 历史窗口处理 | 已实现，待真实样本核验 | 要求独立复权覆盖审计；因子方向与统一 adjustment_multiplier 口径一致 |
| CSV 输入审计 | 已实现 | 含 manifest 哈希核验 |
| 官方 BIN 转换入口 | 已实现 | 调用用户本机 Qlib 官方脚本 |
| BIN 输出结构审计 | 已实现 | calendar、instruments、7 个 feature bins、hash |
| 自动化离线测试 | 本轮加入 | 生命周期报告范围/证券集合/来源核验门禁已加入，待集中 CI |
| Windows CSV→BIN 实际转换 | 待用户本机验证 | ChatGPT 环境无法启动用户 Windows Qlib |
| Qlib DataProvider 实际读取/数值对齐 | 校验脚本已实现，待用户本机验证 | `validate_qlib_provider.py` 逐证券/日期/字段对账 |
| Alpha158/191 与扩展因子计算 | 不属于本轮 Qlib 出口 | 后续研究数据生产阶段单独建设 |

## Windows 最小验收数据包

先用 2–3 只证券覆盖沪市、深市、北交所（若当前数据范围含北交所），选择至少 20 个交易日，并尽量包含一次除权事件。交付：

- `qlib_export_manifest.json`
- 2–3 个证券 CSV
- `asharedata_conversion_manifest.json`
- Qlib 的 `calendars/day.txt`、`instruments/all.txt`
- 任意一只证券 7 个 `*.day.bin` 文件
- `qlib_provider_readback.json`（open/high/low/close/volume/money/factor 全字段读回对账）

真实覆盖、复权因子完整性和 Qlib 读取数值一致性，必须以该数据包验收；代码通过 CI 不等同于这些外部验收已完成。


## 本轮补强：调整因子范围与端到端制品血缘

- 调整因子 manifest 按市场全量存储是允许的；Qlib 导出计算只取本次 CSV 中实际出现的 `security_code`，避免无关证券的重复记录或异常记录阻断局部导出。
- 导出证券自身仍执行 ex-date 唯一性、因子有限且为正的校验。
- DataProvider readback 不再只对比 CSV 与 Qlib 查询结果：先重新执行 CSV 输入审计（逐文件核对导出 manifest 哈希、行数和证券集合），再验证转换 manifest 引用的 CSV export manifest SHA-256、输入证券/行数，以及转换 manifest 中记录的 calendar、`instruments/all.txt` 和完整 7×证券数 feature BIN 文件哈希/尺寸。
- 因此，readback 报告现在会附带 conversion manifest 与 export manifest 的 SHA-256、证券数、日历日期数和 BIN 数量。该链路仍需在 Windows + 官方 Qlib 环境执行真实验收。


## 审计输入自动准备（本轮新增）

现有生命周期采集入口发布的是 `security_lifecycle_events` 事件表。新增准备脚本从 Catalog 中读取质量通过的事件
Manifest，投影为正式的 `security_lifecycle_intervals` NORMALIZED 数据集，并把明确的 listing/delisting/termination 事件转换为审计器所需的
`[valid_from, valid_to)` JSONL 区间：上市区间的 `valid_to` 仅在存在唯一明确
退市/终止日期时才会设置；终止事件另保留为首个无效日。`last_trade` 不会被
擅自当成退市日，也不会推算有效区间终点。多个来源给出互相矛盾的终止日期时，
投影不选择其中任何一个，后续审计会 fail-closed。
同时可从质量通过的 `adjustment_factors` Manifest 导出复权因子 JSONL。

```powershell
python scripts/prepare_qlib_audit_inputs.py `
  --csv-manifest data/derived/qlib/plans/v1/qlib_export_plan.json `
  --lifecycle-events-manifest <security_lifecycle_events-manifest-id> `
  --adjustment-manifest <adjustment_factors-manifest-id> `
  --catalog-path metadata/catalog.duckdb `
  --data-root data `
  --output-dir data/derived/qlib/audit-inputs/v1
```

该脚本生成生命周期/复权 JSONL、正式生命周期 Parquet + Catalog Manifest 和两份 evidence 模板。生命周期 Manifest 通过父子血缘关联原始 `security_lifecycle_events` Manifest。模板默认
`source_coverage_verified=false`，只能作为人工核验起点，不能直接放行 Qlib
导出。必须先核对完整证券全集、时间覆盖、冲突和“无公司行为”证券，再按证据
修改模板。输出目录必须为空，建议每次使用新的版本目录。

## 生命周期与复权覆盖审计报告生成器（本轮新增）

CSV 导出 manifest 现在逐证券记录 `first_date/last_date`。两个报告生成器直接读取该 manifest，报告与当前导出证券集合、日期区间和输入文件 SHA-256 绑定。

生命周期审计输入：
- `security_lifecycle_intervals` NORMALIZED JSONL/Parquet，字段按 registry：`security_code/lifecycle_type/valid_from/valid_to/source/source_record_id`。
- 来源覆盖证据 JSON 必须包含 `source_coverage_verified=true`、非空 `source_manifest_ids` 和与 CSV 完全一致的 `covered_symbols`。
- `delisting/termination` 的 `valid_from` 是退市/终止状态生效边界；由于区间采用 `[valid_from, valid_to)`，若该边界不晚于该证券最后一根导出日线，则报告为冲突。
- 不能只凭“没有退市事件”证明完整覆盖；来源覆盖证据仍必须由上游采集覆盖审计提供。

```powershell
python scripts/audit_qlib_lifecycle_coverage.py `
  --csv-manifest data/derived/qlib/plans/v1/qlib_export_plan.json `
  --lifecycle-jsonl data/derived/qlib/audit-inputs/v1/security_lifecycle.jsonl `
  --source-evidence-json data/derived/qlib/audit-inputs/v1/lifecycle-source-coverage-evidence.json `
  --catalog-path metadata/catalog.duckdb `
  --source-manifest-dataset security_lifecycle_intervals `
  --output data/derived/qlib/audits/v1/lifecycle-coverage.json
```

复权审计输入：
- `adjustment_factors` DERIVED JSONL，字段按 registry：`security_code/ex_date/adjustment_factor`。
- 来源覆盖证据 JSON 必须包含 `source_coverage_verified=true`、非空 `source_manifest_ids`、与 CSV 完全一致的 `covered_symbols`、`expected_start_date`、`coverage_as_of_date`、`covered_through_date`，以及 `conflict_count/unknown_terms_count`。`coverage_as_of_date` 必须不早于导出结束日，`covered_through_date` 必须至少覆盖该 as-of 日期；历史 QFQ 导出因此必须包含导出结束日之后直到核验时点的公司行为。
- 因子记录必须唯一且为有限正数。没有公司行为的证券允许零条因子记录，但必须由来源覆盖证据明确证明该证券在相应区间已被完整检查；不能把“无记录”自动解释成“无公司行为”。

```powershell
python scripts/audit_qlib_adjustment_coverage.py `
  --csv-manifest data/derived/qlib/plans/v1/qlib_export_plan.json `
  --factor-jsonl data/derived/qlib/audit-inputs/v1/adjustment_factors.jsonl `
  --source-evidence-json data/derived/qlib/audit-inputs/v1/adjustment-source-coverage-evidence.json `
  --catalog-path metadata/catalog.duckdb `
  --source-manifest-dataset adjustment_factors `
  --output data/derived/qlib/audits/v1/adjustment-coverage.json
```

两个命令在报告非 `complete` 时以非零退出码结束。生成器校验结构、证券范围、日期范围、重复记录和文件哈希；`source_coverage_verified` 是上游证据声明，不由脚本凭空推断。Windows 真实数据的来源完整性仍须单独验收。


## 来源 Manifest 真实性门禁（本轮新增）

两个覆盖审计命令现在都必须连接本地 `MetadataCatalog`，并通过一个或多个
`--source-manifest-dataset` 指定允许的来源数据集。证据 JSON 中的每个
`source_manifest_ids` 必须真实存在于指定数据集，且对应 manifest 的
`quality_status=passed`；未注册、质量失败、重复 ID 或不在允许数据集中的
Manifest 都会阻断审计。审计报告记录已核验的 Manifest ID、数据集、行数和代码版本。

该门禁验证的是来源制品存在性和质量状态，不会把 manifest 注册成功等同于
历史覆盖完整。只有上游证据本身明确证明证券全集、时间范围和无记录证券的
“已检查无公司行为”结论时，`source_coverage_verified=true` 才有意义。


当前生命周期事件采集器只发布 `security_lifecycle_events`，本轮新增的是供审计使用的保守投影文件，并未声称已建立覆盖完整的 `security_lifecycle_intervals` 正式区间数据集。后续仍需补正式区间数据集发布/质量规则，以及由上游覆盖审计自动生成来源完整性证据；在这两项完成前，生命周期门禁应保持 fail-closed。


本轮还为审计输入读取增加了 Catalog Parquet 文件 SHA-256 校验、Manifest `row_count` 校验和数据根目录路径越界防护。所有请求的来源 Manifest 均在创建输出目录前完成读取和校验，避免因第二个来源文件损坏而留下半套审计输入。


`security_lifecycle_intervals` 已纳入 schema registry 1.18.0，主键为原始生命周期 `event_id`，区间采用 `[valid_from, valid_to)`。上市区间的 `valid_to` 同时保存全部匹配终止事件的来源记录 JSON，避免把跨来源的日期推导伪装成单一来源事实。发布前执行 Arrow schema、非空和事件 ID 唯一性检查，发布 Manifest 的 `quality_status=passed`，并记录父 Manifest 血缘。


## 本轮来源文件完整性补强

Qlib 计划阶段和最终导出阶段共用同一套 preferred daily manifest 读取逻辑。读取所有 Parquet 文件时都会校验 SHA-256、data-root 路径边界和 Catalog Manifest 总行数；文件被替换、路径越界或数据行数不符时，计划和最终导出均会失败，不会产生一个看似有效的 Qlib 数据集。


## QFQ 复权历史窗口门禁补强

QFQ 历史价格不仅依赖导出区间内的除权事件：如果导出区间截止于历史日期，截止日之后、数据核验时点之前发生的公司行为仍会改变历史复权结果。本轮将 `coverage_as_of_date` 纳入复权审计证据，要求 `coverage_as_of_date >= export_end_date` 且 `covered_through_date >= coverage_as_of_date`。只覆盖到导出结束日、但未覆盖核验时点的因子数据不能通过 QFQ 门禁。证据模板默认 `coverage_as_of_date=null`，必须根据实际来源覆盖核验填写。


## D09 一键编排与断点恢复

新增 `scripts/build_qlib_research_dataset.py`，将计划、审计输入准备、覆盖审计、CSV 导出、官方 BIN 转换和 DataProvider 读回串成有序流水线。每个阶段成功后写入 `pipeline-state.json`，记录输入配置指纹、阶段命令、完成时间和关键输出 SHA-256。

建议先运行准备阶段：

```powershell
$env:PYTHONPATH = "src"
python scripts/build_qlib_research_dataset.py `
  --phase prepare `
  --run-dir data/derived/qlib/runs/v1 `
  --stock-daily-manifest <preferred-daily-manifest-id> `
  --lifecycle-events-manifest <lifecycle-events-manifest-id> `
  --coverage-audit-json <exact-range-market-daily-coverage-audit.json> `
  --start-date 2015-01-01 --end-date 2026-12-31
```

准备阶段只生成计划、生命周期区间数据和未验证的证据模板。人工核验后，编辑：
- `audit-inputs/lifecycle-source-coverage-evidence.json`
- QFQ 模式还需编辑 `audit-inputs/adjustment-source-coverage-evidence.json`

然后执行 `--phase all`，或逐阶段执行 `lifecycle-audit`、`adjustment-audit`（仅 QFQ）、`export`、`convert`、`readback`。QFQ 还需传入 `--price-mode qfq --adjustment-manifest <manifest-id>`；转换及读回阶段需传入 `--qlib-root <本机 Qlib 仓库路径>`。

断点恢复规则：
- 已完成阶段会先校验关键产物 SHA-256；产物被修改或丢失时拒绝继续。
- 证据模板是有意留给人工补充的输入，不作为不可变产物哈希，因此修改证据后可以从失败的审计阶段继续。
- 输入 manifest、日期范围、价格模式、目录或代码版本变化会改变配置指纹；必须新建 run-dir，不允许在旧运行目录中混用数据版本。
- 阶段严格按依赖顺序执行；缺少前置阶段时拒绝跳步。
- 失败阶段不会记为完成。若外部进程中断导致某个不可变输出已生成但状态未落盘，流水线保持 fail-closed；不要覆盖旧运行目录，检查产物后使用新的 run-dir 重新执行。
- `all` 不会替用户把 `source_coverage_verified` 改为 true；证据不完整时审计会失败并停止后续导出。

当前编排器属于代码级自动化，尚未在 Windows/TQCenter 实际数据和本机 Qlib 环境完成端到端验收。


## 财务与股东数据 PIT 可用性审计

新增 `scripts/audit_qlib_pit_inputs.py`，对已发布的 NORMALIZED 数据做逐行 PIT 准入检查：

- `financial_facts`：要求公告日期和带时区的 `available_at`；检查可用时间不能早于公告日期（按上海本地日期比较），也不能晚于采集时间。
- `shareholder_market_activity`：缺公告日期或 `available_at` 的记录不进入 PIT 可用集合；不使用报告期/生效日期替代公告可见时间。
- `shareholder_pledge`：必须同时满足来源显式声明 `pit_usable=true`、存在 `available_at` 和 `source_record_id`。观察日期不能代替信息公开时间；当前无法证明公告时间的质押快照应保持 `pit_usable=false`。

示例：

```powershell
python scripts/audit_qlib_pit_inputs.py `
  --catalog-path metadata/catalog.duckdb `
  --data-root data `
  --financial-manifest <financial_facts-manifest-id> `
  --shareholder-activity-manifest <shareholder_market_activity-manifest-id> `
  --pledge-manifest <shareholder_pledge-manifest-id> `
  --output data/derived/qlib/audits/pit-inputs.json
```

参数按实际拥有的数据集选择，不需要的 manifest 可省略。审计会校验 Catalog 中 Parquet 文件的质量状态、路径、SHA-256 和行数，并输出逐数据集可用/排除数量及排除原因。报告中的 `coverage_claim=false` 是有意设计：它只说明已提供记录的 PIT 字段是否足够，不证明来源历史覆盖完整，也不把日期末估算的 `available_at` 宣称为精确公告发布时间。当前 Qlib 日线出口尚不消费这些财务/股东字段，因此该审计不会错误地阻断纯行情 CSV/BIN 导出。


## D09 Loop 补强：PIT 审计纳入可选编排阶段

一键构建器新增三个可选输入参数：--financial-manifest、--shareholder-activity-manifest、--pledge-manifest。只要至少提供一个，就会在生命周期审计之后、价格 CSV 导出之前插入 pit-audit 阶段，并将报告写入本次 run-dir 的 audits/pit-inputs.json。

示例（PowerShell）：

    python scripts/build_qlib_research_dataset.py --phase all --run-dir data/derived/qlib/runs/v2 --stock-daily-manifest <daily-manifest-id> --lifecycle-events-manifest <lifecycle-manifest-id> --coverage-audit-json <coverage-audit.json> --financial-manifest <financial-manifest-id> --shareholder-activity-manifest <activity-manifest-id> --pledge-manifest <pledge-manifest-id> --qlib-root D:\workspace\qlib

PIT manifest ID 进入 pipeline 配置指纹；断点恢复时更换任一 PIT 输入必须使用新 run-dir。若没有提供 PIT manifest，阶段完全省略，纯行情 CSV/BIN 流水线保持原行为。显式提供 PIT manifest 后，审计失败会阻断本次 all 流水线，但不会改变或污染独立的价格事实数据。报告只审计已提供行的 PIT 字段可用性，coverage_claim=false 仍然成立；它不证明财务/股东历史覆盖完整，也不把质押观察日期升级为公告时间。


## D09 Loop 补强：最终研究数据集发布清单

一键编排流水线在 DataProvider 读回通过后自动执行 finalize 阶段，生成 run-dir 根目录下的 research_dataset_manifest.json。该清单不是新的行情数据副本，而是当前 Qlib CSV/BIN 制品的发布索引，汇总：

- 本次不可变输入配置与配置指纹；
- 实际执行的阶段顺序（QFQ 与可选 PIT 阶段按配置变化）；
- 每个阶段的输出路径、SHA-256 和文件大小；
- 行情覆盖、生命周期、复权（如适用）、PIT（如显式提供）审计状态；
- Qlib DataProvider 读回状态、证券数、行数和字段；
- CSV 导出区间、证券数、行数及 BIN feature 数量。

finalize 会重新验证阶段产物哈希、行情覆盖审计文件哈希、审计状态、CSV 导出模式、BIN 转换状态和 DataProvider readback 状态。任一文件被替换、审计不完整或读回未通过，均不会生成成功发布清单。PIT 阶段只有显式传入财务/股东/质押 manifest 时才纳入；纯行情数据集不依赖这些可选数据。

独立执行方式（正常情况下由 build 脚本自动调用）：

    python scripts/finalize_qlib_research_dataset.py --run-dir data/derived/qlib/runs/v2

最终清单是可归档和交付的版本索引，但不代表供应商全历史覆盖已得到证明，也不替代 Windows TQCenter 和本机 Qlib 的真实数据验收。


## D09 发布制品完整性复核

最终发布阶段进一步执行三类一致性门禁：

- 所有阶段输出路径必须位于本次 run-dir 内；状态文件中不能登记 run-dir 外部文件作为阶段产物。
- CSV 导出 Manifest、BIN 转换 input/output audit、DataProvider readback 的证券数和行数必须完全一致；7 个字段的读回顺序也必须一致。
- 每个证券目录下同名的 Qlib feature BIN 文件分别登记哈希，不能因文件 basename 相同而互相覆盖；finalize 会验证阶段登记的每个 BIN 文件哈希。

这些检查强化的是本次交付制品的内部一致性，不会替代来源覆盖证据或真实行情准确性验收。


Qlib DataProvider readback 还会拒绝转换 Manifest 中越出 provider 目录的 feature BIN 路径，避免通过篡改相对路径将目录外文件纳入哈希核验。


## D09 Loop 补强：可迁移发布包独立校验

最终发布清单中的制品路径改为相对于 run-dir 的 POSIX 路径，不再绑定生成机器的绝对目录。这样完整复制 run-dir 后，可以在另一台 Windows/Linux 主机上独立核对 CSV、审计报告、转换清单、BIN 文件和 DataProvider 读回报告的 SHA-256 与文件尺寸。

新增 `scripts/verify_qlib_release_bundle.py`：

```powershell
python scripts/verify_qlib_release_bundle.py --run-dir data/derived/qlib/runs/v2
```

校验器拒绝绝对路径、目录穿越、符号链接逃逸、重复制品路径、缺失文件、哈希/尺寸不符和制品数量不一致。它只证明发布包内登记制品未损坏；不会在缺少原始数据目录/MetadataCatalog 的情况下重新证明供应商覆盖、行情真实性或 PIT 证据。迁移时应完整复制 run-dir，不能只复制最终 JSON。

发布清单 schema 已升至 1.2.0，并显式声明 `artifact_path_format=run_dir_relative_posix`；旧版绝对路径清单不会被新迁移校验器误判为可移植包。


### Windows 真实环境验收的发布包交付步骤

最小验收样本跑完 `--phase all` 并生成 `research_dataset_manifest.json` 后，先在 Windows 本机执行：

```powershell
python scripts/verify_qlib_release_bundle.py --run-dir data/derived/qlib/runs/v2
```

预期输出 `status=verified`。然后将整个 `runs/v2` 目录作为一个完整目录交付（至少包含最终清单及其登记的全部 artifacts），不要只上传 CSV 或单独的 JSON。目录可改名、可复制到其他机器；相对路径和 SHA-256 不依赖原始绝对路径。

验收时分开记录三种结果：
1. **Bundle integrity**：迁移后的发布包文件哈希/尺寸一致。
2. **Provider readback**：官方 Qlib DataProvider 对 CSV 的逐证券、逐日期、逐字段读回通过。
3. **Source/data acceptance**：TQCenter 接口字段、单位、历史覆盖、复权与生命周期来源证据经 Windows 实际数据核验。

独立 bundle verifier 只覆盖第 1 项；不能替代第 2、3 项，也不会把 CI 通过标记成真实数据验收通过。


## D09 Loop 补强：市场覆盖审计随发布包迁移

发布清单升至 1.2.0。finalize 会在校验外部市场覆盖审计 SHA-256 后，将原始 JSON 原样快照到 `audits/market-daily-coverage.json`，并把该文件作为正式 artifact 登记（相对路径、SHA-256、字节数和源文件 SHA-256）。重复 finalize 不会覆盖已有快照；若快照已被修改、源文件哈希变化、来源路径包含符号链接或临时快照残留，发布会 fail-closed。

Bundle verifier 继续兼容 1.1.0 旧包；对 1.2.0 新包，额外要求 `audit_summary.market_daily_coverage.path` 指向 artifact inventory 中真实存在且哈希/尺寸验证通过的覆盖审计文件。完整迁移 run-dir 后，市场覆盖审计不再依赖生成机器上的外部绝对路径。此改动只保证审计文件随包保存且未损坏，不会把上游覆盖声明升级为已独立验证的真实历史覆盖。


## D09 Loop 补强：发布清单绑定来源血缘

finalize 不再只汇总审计状态，还会将 Qlib 导出 Manifest 与本次流水线配置、随包审计文件做交叉校验：preferred daily Manifest ID 必须与 pipeline 输入一致；市场覆盖审计 SHA-256 必须与初始化时锁定的外部证据一致；生命周期审计 SHA-256 必须与导出 Manifest 记录一致；QFQ 模式还会校验 adjustment Manifest ID 和 adjustment audit SHA-256。发布清单新增 `source_lineage`，明确列出行情源 Manifest、生命周期审计核验过的来源 Manifest、复权来源 Manifest，以及显式提供的 PIT 数据集 Manifest ID。

阶段输出的路径校验同时拒绝符号链接组件，避免通过 run-dir 内部 symlink 将外部文件伪装成阶段产物。上述 lineage 是 ID/哈希绑定，不会虚构 Catalog 中不存在的 Manifest 文件哈希；真实来源数据内容仍需依赖 Catalog 与原始审计环境核验。


## D09 Loop 补强：部分产物恢复保护

编排器在启动任何未完成阶段前，会先检查该阶段预期输出是否已经存在；export/convert 还会检查 CSV/BIN 输出目录是否残留其他文件。若上一次运行失败或进程中断留下了部分计划、CSV、BIN、Manifest 或读回报告，恢复操作会明确拒绝覆盖，并提示检查残留目录后使用新的 run-dir。已完成阶段仍按记录的 SHA-256 校验并跳过，不受该规则影响。

这是一种保守恢复策略：不自动删除、不猜测哪些残留文件可复用，也不把部分生成的 CSV/BIN 当作成功阶段。回归测试覆盖 plan 单文件残留和 CSV 目录部分写入两种失败恢复路径。
