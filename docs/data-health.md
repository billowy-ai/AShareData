# D1.9 全局数据健康度分析

## 目标和范围

D1.9 建立统一的 Data Health 入口，覆盖数据集、来源和仓库全局三个层次。首版只读取 DuckDB MetadataCatalog 中的来源、Manifest、文件登记和 lineage 元数据；不扫描 Parquet payload，不请求任何外部数据源。

六个维度：完整性（Manifest 行数/文件登记）、准确性（已存在的质量报告状态）、及时性（数据日期与可配置阈值）、一致性（来源登记和 Schema 版本证据）、可靠性（来源运行历史；首版没有运行历史时保持 unknown）、可追溯性（RAW/派生 Manifest 父级关系）。

## 状态与评分

状态包括 pass、fail、warning、partial、unknown、not_assessed。缺少证据时维持 unknown/not_assessed；不将未验证来源或缺失历史覆盖当作失败分数，也不当作通过。每项指标保留证据。未知维度不进入维度加权分；报告同时输出已评估数据集数和覆盖比例。全局分数仅对有可评分数据集取平均，必须连同覆盖率阅读，不能单独作为质量结论。

来源 registry 的 validated 是配置登记状态，不是运行成功率。采集引擎现在记录每次 success/failed/reused 尝试；近 30 日至少 5 次有效尝试且成功率不低于 99% 才标记 reliability pass，成功率低于 95% 标记 fail，其余为 warning。reused 幂等命中不计入成功率分母。无运行历史仍为 unknown。PIT 未来信息泄漏和 RT-001..RT-114 真实数据验收仍以专门检查及真实证据为准，本报告不会自动升级 RT 状态。

## 使用

```bash
PYTHONPATH=src python scripts/analyze_data_health.py \
  --catalog metadata/catalog.duckdb \
  --output metadata/health_reports/latest.json \
  --freshness-days 7
```

默认仅读取 DuckDB 元数据，成本与 Manifest 数量相关；不遍历数据文件。无 catalog/无数据集时返回 not_assessed，不创建虚假的健康分数。

## 当前边界与后续扩展

当前运行历史可计算采集成功/失败率和最近成功/失败时间；尚未单独统计每个内部重试次数，没有全量覆盖基准，因此历史覆盖率为 unknown；没有独立多源基准，因此准确性只反映已有质量报告；PIT 风险、行业/概念历史快照差异和真实数据验收需要专用检查器。后续应先建立可审计的运行事件表和数据域覆盖基准，再增加这些检查器。

### CLI 参数补充

- `--reliability-window-days 30`：来源运行成功率的滚动统计窗口。
- `--weights-json '{"completeness":1,"accuracy":1,"timeliness":1,"consistency":1,"reliability":1,"lineage":1}'`：可覆盖六维权重。
- 来源运行历史仅统计 CollectionEngine 已自动登记的尝试；幂等复用不进入成功率分母。
