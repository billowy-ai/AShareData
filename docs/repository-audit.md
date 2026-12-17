# A1.1 仓库基线审计报告

- 审计日期：2026-12-18
- 仓库：`billowy-ai/AShareData`
- 审计分支：`future`
- 审计范围：Git tree、现有数据文件、采集脚本、校验脚本、数据文档、依赖和 Actions 工作流/近期运行记录
- 审计方式：GitHub 仓库只读检查；未运行外部数据采集；未触发 GitHub Actions

## 1. 仓库概况

- 默认分支：`main`
- 当前长期开发分支：`future`
- 分支列表：仅发现 `future`、`main`
- 仓库为私有仓库，当前连接具备读取和推送权限。
- `future` 分支审计时 HEAD：`cbc86fbf11cc61bca9b63f407b5d9c3d7df22ccb`
- Git tree 未被截断，当前共 24 个路径项（含目录）。
- 根目录没有 `README.md`。
- 未发现 `tests/`、`pyproject.toml`、`setup.cfg`、`pytest.ini`、锁文件或统一包结构。
- 现有依赖文件仅列出 BaoStock、AKShare、pandas。

## 2. 现有文件与数据资产

| 路径 | 当前用途 | 审计判断 |
|---|---|---|
| `collect_security_lifecycle.py` | BaoStock 证券基础/生命周期采集，AKShare 退市原始资料采集 | 已有初版，需修正和补充验证 |
| `collect_st_data.py` | 旧版 ST 日状态及退市资料采集 | 历史采集器，保留但需明确弃用/兼容策略 |
| `validate_st_data.py` | 当前生命周期 CSV 校验 | 有基础字段和日期检查，但不足以证明市场覆盖 |
| `scripts/prepare_d3_inputs.py` | 单证券 D3 有界输入准备 | 依赖旧 ST 日状态归档和外部接口；不属于通用数据框架 |
| `.github/workflows/collect-st-data.yml` | 手动生命周期采集工作流 | 目前 checkout `main` 并 push 到 `main`，与 future 开发分支不匹配 |
| `docs/data-collection.md` | 证券生命周期采集说明 | 有用的模块说明，需随实现更新 |
| `docs/data-roadmap.md` | 既有总体数据路线图 | 与新总体计划有部分重叠；后续应明确主文档关系 |
| `docs/overall-data-plan.md` | 新总体计划和逐步状态表 | 作为主执行计划与状态看板 |
| `requirements.txt` | 当前采集依赖 | 尚未包含 DuckDB、Polars、PyArrow、测试依赖 |
| `data/st/manifest.json` | 历史 ST/退市采集记录 | 记录 10 只证券的日状态采集及来源限制 |
| `data/st/quality_report.json` | 历史 ST 日状态质量报告 | 报告对象是 daily ST status，不是生命周期主表 |
| `data/st/normalized/daily_status.csv.gz` | 历史每日 ST 状态 | 50,761 行、10 只证券，保留为档案，不具备全市场覆盖 |
| `data/st/raw/baostock/stock_basic.csv` | BaoStock 原始证券列表 | manifest 记录 5,568 条可用证券；需核验证券类型和市场覆盖 |
| `data/st/normalized/delisted_baostock.csv` | BaoStock 退市资料 | 现有历史文件约 345 条，需按字段语义重新验收 |
| `data/st/raw/akshare/delisted_sh.csv` | 上交所退市原始资料 | 现有历史文件 163 条；尚未标准化融合 |
| `data/st/raw/akshare/` | AKShare 原始资料目录 | 当前树中仅看到上交所退市 CSV |
| `data/st/raw/baostock/` | BaoStock 原始资料目录 | 当前树中仅看到证券基础 CSV |

以上记录数来自仓库内 manifest/quality report 和文件清单，不代表本次重新采集或重新计算所得。

## 3. 代码与数据流程问题

### P0：必须在后续数据底座中解决

1. **质量报告路径语义冲突**：旧的 `data/st/quality_report.json` 描述 daily ST status；新的 `validate_st_data.py` 又把生命周期校验结果写到同一路径。两个不同数据集共享报告文件名，会造成报告覆盖和下游误读。
2. **D3 对质量报告缺少数据集身份校验**：`scripts/prepare_d3_inputs.py` 只检查报告中的 `passed`，没有确认报告对应 daily ST archive。生命周期报告可能被误当成 ST 快照报告。
3. **当前 validator 验收过弱**：只要主表非空、重复/日期错误为零就可能通过；没有强制检查交易所范围、证券类型、覆盖率、关键字段填充率、来源冲突、退市事件与主表一致性。事件文件缺失时也不会直接失败。
4. **工作流分支不符合开发约定**：当前 `collect-st-data.yml` 显式 checkout `main`，并将采集结果 push 到 `main`。不得从 future 分支运行后期待数据写回 future；在修正前不要触发该工作流。
5. **数据集覆盖不足**：现有 daily ST 快照只有 10 只证券。BaoStock 原始证券列表有 5,568 条记录，但这不代表已获取全市场历史 ST 或全市场日线。

### P1：进入对应模块前必须处理

1. `collect_security_lifecycle.py` 目前以 BaoStock 为标准化主表来源；AKShare 上交所/深交所退市接口只保存 raw 文件，没有字段映射、标准化合并、冲突对账和覆盖报告。
2. 证券交易所字段由 BaoStock code 前缀推导，必须核验输入代码格式和市场范围；不可默认覆盖北交所。
3. `list_status` 的 BaoStock `status` 映射需要对照当前接口文档和已知样本实证核验，不能仅靠字段名推断。
4. 目前 `delisting_events` 只是从主表中筛选有 `delist_date` 的记录，事件粒度和日期语义尚不足以区分最后交易日、终止上市日、摘牌日。
5. 生命周期采集器将 manifest 写入 `data/st/manifest.json`，与旧 ST 采集器使用同一路径；运行不同采集器可能覆盖对方的元数据。
6. 生命周期 validator 与旧 daily ST 报告共用 `quality_report.json`，应按数据集分开报告，例如 `quality_reports/security_lifecycle.json` 与 `quality_reports/daily_st_status.json`。
7. 当前工作流安装依赖后运行采集器；未拆分采集、标准化、校验、发布阶段，也未限制写入范围到 future 开发环境。
8. 没有统一 schema、数据源 registry、文件 manifest/校验和、版本目录或增量采集框架。
9. 没有自动化单元测试和集成测试目录；目前脚本主要依赖运行时接口和人工检查。
10. AKShare 数据源曾有连接重置/限流记录，接口可用性必须小样本复测；不能把接口函数存在等同于数据成功返回。

## 4. GitHub Actions 现状

- 工作流文件：`.github/workflows/collect-st-data.yml`
- 触发方式：仅 `workflow_dispatch`。
- 当前工作流设置 checkout `main`，并在有变更时 push 到 `main`。
- 查询到的最近 7 次运行全部来自 `main`：1 次成功、5 次失败、1 次取消。
- 其中最近一次失败运行的采集和校验步骤成功，失败发生在提交采集数据步骤；另一次运行的采集、校验和提交步骤成功。
- 这些运行属于 main 分支上的历史运行，不是本次 future 分支审计或验证结果。
- 本次没有启动任何 workflow。

## 5. 技术底座差距

当前仓库尚未形成计划中的 Parquet + DuckDB + Polars + PyArrow 基础设施：

- 未发现 DuckDB catalog。
- 未发现标准化 Parquet 数据集。
- 未发现统一 Schema/数据字典目录。
- 未发现 data source registry。
- 未发现通用 manifest/catalog 版本管理实现。
- 未发现统一 CLI 或可复用采集任务框架。
- 未发现自动化测试套件。
- 当前依赖仅为 `baostock`、`akshare`、`pandas`。

因此 A1.1 审计完成不代表 A1 数据基础设施完成。

## 6. 建议处理顺序

1. A1.2：先定 Schema、命名、主键、证券代码、日期/时区、金额/数量单位和数据集身份规范。
2. A1.3：建立 RAW/NORMALIZED/DERIVED 路径、分区和文件命名规范，同时为旧数据设计无损迁移映射。
3. A1.4–A1.5：接入 Parquet/Arrow、Polars 和 DuckDB，先用本地固定样例做读写一致性测试。
4. A1.6–A1.8：建立 registry、manifest、版本、质量报告和自动化测试。
5. A1.9：修订工作流触发/分支策略，确保文档变更不启动采集任务，数据任务明确指定目标分支和输出路径。
6. 在 A1 基础设施完成前，不做全市场数据采集，不覆盖现有 ST 归档和报告。

## 7. A1.1 验收结论

**结论：A1.1 仓库基线审计完成。**

完成依据：
- 已检查 future 分支完整 Git tree。
- 已读取主要采集器、校验器、D3 输入脚本、工作流、依赖文件、数据 manifest/quality report 和现有路线图。
- 已核对分支列表和最近 Actions 运行摘要。
- 已形成上述资产清单、风险清单和下一步建议。

未执行事项：
- 未安装依赖或运行 Python 测试。
- 未访问 BaoStock、AKShare、TQCenter 或巨潮资讯在线接口。
- 未触发 GitHub Actions。
- 未修改或重新生成任何历史数据文件。

下一任务：**A1.2 统一数据 Schema、命名、主键和时间/单位规范。**
