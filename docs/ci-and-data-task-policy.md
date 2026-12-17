# A1.9 CI 与手动数据任务策略

## 分支约定

- 日常开发和专项测试只针对 `future`。
- `main` 保留稳定版本；专项测试工作流不向仓库写入内容。
- 生命周期数据采集是独立的手动工作流，选择运行时必须明确选择 `future` 分支。
- 不创建 batch/临时分支，不通过 PR + push 对同一改动重复执行 CI。

## 专项测试策略

每个基础模块使用独立的 path-filtered workflow：

| 工作流 | 测试范围 | 触发路径 |
|---|---|---|
| A1.2-A1.3 | Schema Registry、Storage Layout | 对应配置、模块、测试、workflow |
| A1.4 | Parquet IO | Parquet 模块、测试、workflow |
| A1.5 | DuckDB Catalog | DuckDB 模块、测试、workflow |
| A1.6 | Source Registry、Manifest、Catalog | metadata 模块、测试、配置、workflow |
| A1.7 | Collector Engine | collection 模块、测试、来源配置、workflow |
| A1.8 | Quality Validator | quality/schema 模块、测试、规则配置、workflow |

约束：

1. 只监听 `future` 分支 push 和显式 `workflow_dispatch`；不配置 pull_request 触发，避免 PR + 合并 push 重复消耗 Actions。
2. 使用 paths 过滤；不相关模块改动不运行该专项测试。
3. 文档和路线图单独更新不触发代码测试；workflow 文件本身变更会触发对应专项测试。
4. 专项工作流只安装当前测试需要的最小依赖，不统一安装全部采集运行时依赖。
5. 每个工作流独立 concurrency group，`cancel-in-progress: true`；同一模块短时间连续 push 时，旧 run 可被新 run 取消，以最新分支状态为准。
6. 所有测试只读仓库，权限为 `contents: read`，报告 artifact 默认保留 14 天。
7. 全量测试只在需要时手动运行或后续 tag/release 验收，不在每个小改动上默认触发。

## 数据采集工作流

`.github/workflows/collect-st-data.yml` 是历史生命周期采集工作流，与 CI 分离：

- 仅 `workflow_dispatch`，不因 push 自动采集。
- 新增必选布尔输入 `confirm_collection`，默认 false；未明确确认时 job 不执行。
- 执行时 checkout `future`，只向 `future` 写回采集数据，不向 `main` 推送。
- 保留采集、严格校验和报告 artifact；不在本次开发中触发该工作流。
- 手动运行前，必须在 GitHub Actions 页面选择 `future` 分支，并显式勾选确认。
- 当前脚本仍是旧的生命周期采集实现，直接写入 `data/st/`；它尚未迁移到 A1.7 的 CollectorEngine，不应被当作新数据平台的通用采集入口。

## 不允许的默认行为

- 不在 CI 中自动运行全市场/长历史采集。
- 不在 push/PR 上自动写回数据文件或修改 `main`。
- 不因文档、路线图或无关数据域的代码变化运行全部测试。
- 不以 workflow 绿色替代真实数据覆盖、跨源核验或质量验收。

## 后续调整原则

当数据域采集器迁移到 A1.7 后，为每类有界数据任务提供单独的手动入口，要求明确 source、dataset、证券范围、起止日期、dry-run/确认标志和 run_id。默认只允许小样本；全量采集必须是独立、显式确认的任务，不与单元测试耦合。
