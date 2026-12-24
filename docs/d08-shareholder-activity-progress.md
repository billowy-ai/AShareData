# D08 股东与资金行为数据进度

状态：D08 代码批次已集中实现；等待本轮 CI 与真实数据验收。

## 范围与已实现能力
- 股东增减持：plan / progress / completed / cancelled / not_implemented 生命周期；必须显式 parent_event_id 才关联，不能按名称或日期猜测。
- 股东人数：AKShare RAW 与 PIT 标准化链路已存在。
- 前十大股东、流通股东、限售解禁、大宗交易：AKShare RAW collector → NORMALIZED Schema/Builder → Manifest/Catalog 发布链路。
- 股权质押：ChinaClear 周度快照标准化；由于源数据没有可靠公告发布时间，available_at=null、pit_usable=false。
- TQCenter GPJY：RAW 原值数组和显式 field-map 标准化已存在；示例字段映射仍是占位模板，未经过 Windows 真实字段/单位审查，不允许声称生产字段映射已验收。

## 本批修复与补齐
1. 恢复并完善 shareholder_market_activity Schema 1.17.0，补齐来源端点、上游提供方、单位字段、修订指纹和原始 payload。
2. 修正持股快照的时间语义：report_period 不再错误写入 effective_date；available_at 仅由 announcement_date 推导。
3. 数量/金额字段记录来源单位；没有明确单位时标记 provider_native，不擅自转换。比例仅在明确百分号时转为 fraction。
4. AKShare CLI 完成 RAW → NORMALIZED → QualityValidator → Manifest/Catalog 的一体化发布，保留 RAW parent manifest。
5. 增减持状态增加 not_implemented，区别于 cancelled；计划量不等于成交量。
6. 新增 D08 质量审计：显式预期股票/类型/日期网格、缺失键、PIT 缺失、重复 ID、来源血缘、同上游非独立重叠和独立来源冲突。无预期全集时 coverage_ratio=null、coverage_complete=false。
7. AKShare/Eastmoney 明确标记为同一上游，不将其重复接口当作独立交叉验证。

## 验收边界
- BaoStock 未证实覆盖主要股东行为类别，不为三源齐全而造适配器。
- ChinaClear 质押周快照不具备公告时点 PIT 可用性。
- GPJY field-map 的字段码、数组顺序、单位和历史修订必须通过 Windows 本地样本/文档验收；当前仅有结构化接口与原始值采集。
- AKShare/Eastmoney 历史覆盖、端点字段变动和真实单位尚未验收；CI fixture 不代表供应商覆盖率。
- D08 本批完成的是代码与离线质量规则，不等于全市场历史数据已采集或 PIT 完整。

## 本地真实数据验收清单
- TQCenter：GP01、GP35 等已配置字段的原始返回、组件顺序、单位、空值语义、历史修订。
- AKShare：四类活动端点的字段列表、报告期/公告日/发生日、持股/解禁/大宗交易单位。
- ChinaClear：按周末交易日抽样，确认万股/股、百分比/比例转换。
- 全链路：单股小窗口 RAW manifest、NORMALIZED manifest、parent lineage、质量报告、重复重跑幂等性。
