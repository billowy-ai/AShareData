# 交易日历开发进度

## 设计约定
- 市场字段 market；中国市场统一标识 CN。
- 沪深北 A 股共用一份 CN 日历，不按交易所拆分。
- 主键 (market, trade_date)。
- BaoStock 为主来源，提供明确开市/休市状态；AKShare、TQCenter 仅补充已观察到的开市日。
- 未返回日期不推断为休市。补充源与主源冲突时保留主源状态并记录告警。
- 个股停牌、复牌继续由 trading_status_events 独立管理。

## 本阶段代码
- 市场级 Schema 已升级到 1.4.0。
- 新增市场日历标准化、查询和多源合并函数。
- 新增 scripts/collect_trade_calendar.py，复用 CollectionEngine 和通用 Dataset Pipeline，形成 RAW -> NORMALIZED Parquet -> Manifest/Catalog 血缘。
- TQCenter 通过注入 callable 接入；CI 不启动 Windows 客户端。
- GitHub Actions 仅运行 mock/fixture 和 CLI 编译/帮助检查，不执行真实全量采集。

## 本地使用
```bash
python scripts/collect_trade_calendar.py --market CN --start-date 2020-01-01 --end-date 2026-12-31 --sources baostock,akshare --run-id cn-calendar-2020-2026
```
加入 TQCenter 时增加 `--sources baostock,akshare,tqcenter --tqcenter-callable package.module:function`。

## 验收状态
- [x] Schema 和市场级标准化
- [x] 三来源合并语义与冲突告警
- [x] 本地正式采集 CLI
- [x] Mock/fixture 测试（集中 CI Run 50291391846：39 passed；新增三源 RAW→NORMALIZED E2E 正在修复日期告警 JSON 序列化边界）
- [x] 集中 CI 验收：Run [50291878781](https://github.com/billowy-ai/AShareData/actions/runs/50291878781)，40 passed in 2.93s；CLI 编译与 --help 检查通过
- [x] AKShare 旧接口更名适配：切换至 index_zh_hist_em，单元测试覆盖当前接口名及有界参数
- [ ] BaoStock/AKShare 有界真实样本核验（前次 Run 50292878145 因 AKShare 旧接口名失败；修复后等待重跑）
- [x] TQCenter 注入接口契约验证：三源 RAW → 统一 NORMALIZED → Parquet → Manifest/Catalog E2E fixture 已通过；Windows 客户端现场验证为可选项
