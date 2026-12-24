# D08 股东与资金行为数据进度

状态：集中 Loop 第一批已实现；CI 与真实数据验收待后续批次。

## 已有能力盘点
- 股东增减持计划/进展/完成/取消：已有事件模型、PIT 生命周期重建和人工审核公告证据绑定。
- TQCenter GPJY：已有 RAW 采集、显式字段映射及标准化指标发布；字段码含义和单位必须经本地证据审核，示例映射不能直接用于生产。
- AKShare 股东户数：已有 RAW 采集和公告日期 PIT 标准化。
- ChinaClear 质押比例：已有按交易周最后交易日采集和 NORMALIZED 发布；来源不提供公告时间，pit_usable=false。
- AKShare 前十大股东、流通股东、限售解禁、大宗交易：已有 RAW collector。本轮新增统一保守 NORMALIZED schema、标准化器、质量构建入口和带 RAW parent lineage 的发布入口。

## 本轮新增
- Schema Registry 升级到 1.17.0，新增 shareholder_market_activity。
- 区分报告期、公告日期、实际发生日期；持股快照要求报告期，解禁/大宗交易要求实际发生日期。
- available_at 只根据公告日按中国时区当日 23:59:59 形成；缺公告日期保持 null，不伪造 PIT。
- 数量、比例、价格、金额使用 Decimal 校验；比例转为 fraction；完整保留 source_payload_json、source_record_id 和 revision_id。
- 新增单元测试覆盖日期语义、必需字段、未知字段保留、重复记录和比例边界。

## 下一轮待完成
1. 将 builder/publisher 接入现有 AKShare collector CLI，完成单命令 RAW → NORMALIZED。
2. 审核四类 endpoint 的实际字段名、单位和口径；当前别名是保守首批，不宣称完整映射。
3. 增加股东快照跨源对账、修订追加和冲突隔离；AKShare 与 Eastmoney 不能视为独立来源。
4. 完善解禁和大宗交易字段：交易双方、折溢价、成交数量/金额单位及业务校验。
5. TQCenter GPJY Windows 样本核验字段码与单位。
6. 完成增减持事件历史证据、股东人数覆盖率和 D08 综合质量报告。
7. 汇总本批后集中触发 CI；Actions 不执行全市场采集。

## 数据边界
BaoStock 未确认覆盖上述主要股东行为类别，不为凑齐三源而虚构适配器。ChinaClear 质押观察日不是公告可用日。fixture 测试只证明代码规则，不代表供应商历史覆盖完整。
