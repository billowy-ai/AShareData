# 个股日线行情数据底座进度

## 目标与约束
- 正式数据集为未复权 `stock_daily`，价格单位 CNY/share、成交量单位 share、成交额单位 CNY。
- 三个来源同步维护：BaoStock、AKShare、TQCenter。
- RAW 保留供应商原始字段；NORMALIZED 统一字段与单位；Parquet、Manifest、DuckDB Catalog 记录存储和血缘。
- GitHub Actions 只做 mock/fixture、CLI 检查和单只证券/短日期窗口真实接入 smoke；不做全市场或全历史采集。
- TQCenter 通过注入 callable 做契约测试；Windows 客户端原生验证不是 CI/release gate。

## 已有能力
- 三来源未复权日线适配器和 RAW collector。
- BaoStock 明确使用 `adjustflag=3`；AKShare 使用历史日线接口并传入 `adjust=""`；TQCenter 支持列名及 share/lot、CNY/万元映射配置。
- `scripts/collect_daily_bars.py` 支持本地完整范围采集，发布 RAW 和 NORMALIZED Parquet，并注册 Manifest/Catalog。
- NORMALIZED schema 定义主键 `(security_code, trade_date)` 和统一单位。

## 本轮集中开发
- [x] 数值质量边界：拒绝 NaN、正负 Infinity、布尔值伪装数值；校验 collected_at 必须为带时区 datetime。
- [x] 新增 `reconcile_stock_daily_sources()`：按证券和交易日比较三源已标准化数据；数值通过 Decimal 语义比较，避免二进制浮点表示误差。
- [x] 对账结果区分 `single_source`、`matched`、`mismatch`；冲突报告逐字段列出来源值，不自动选择赢家、不覆盖源数据。
- [x] 新增 `scripts/reconcile_daily_bars.py`，可读取本地多个来源的 NORMALIZED Parquet 并生成 JSON 对账报告；发现 mismatch 时以非零状态退出。
- [x] 对账 CLI 支持显式传入各输入 NORMALIZED Manifest ID，将 JSON 报告发布为 DERIVED Manifest 并写入 DuckDB Catalog lineage；输入 Manifest 由本地采集 run 提供，避免通过路径猜测血缘。
- [ ] 补齐三源相同样本的 RAW→NORMALIZED→Parquet→Manifest/Catalog 集成验收；DERIVED Manifest/lineage 发布已有独立 fixture 测试，待 CI 复验。
- [ ] 增加重复运行幂等性、跨来源补充和冲突回归测试。
- [ ] 使用有界真实数据分别验证 BaoStock、AKShare；TQCenter 继续用注入 fixture 验证接口契约。
- [ ] 与公司行为/复权因子链路进行日线级一致性核对。

## 本地多源对账用法
在分别完成各来源的 NORMALIZED 采集后，传入对应 Parquet 文件：
```bash
python scripts/reconcile_daily_bars.py \
  --input baostock=data/normalized/market/stock_daily/baostock/<run-id>.parquet \
  --input akshare=data/normalized/market/stock_daily/akshare/<run-id>.parquet \
  --input tqcenter=data/normalized/market/stock_daily/tqcenter/<run-id>.parquet \
  --output reports/daily-bars-reconciliation.json
```
CLI 可生成 JSON 差异报告；传入 `--data-root`、`--manifest-root`、`--catalog-path` 和每个输入的 `--parent-manifest` 后，会将报告登记为 DERIVED Manifest，并将输入 NORMALIZED Manifest 记录为 lineage parents。发现跨源差异时仍以非零状态退出，但报告和血缘先行落盘，便于审计。

## 当前代码提交
- `fe46b4d`：数值非有限值与采集时间戳校验。
- `c58a2c1`：对应边界测试。
- `6223732`：新增三源日线对账函数。
- `892f428`：新增对账匹配、冲突、单源、重复和非有限值测试。
- `e4edbbb`：新增本地 Parquet 对账 CLI。
- `ad9852c`：新增 Parquet 对账 CLI 集成测试。
- `8a6fd0c`：将对账模块和 CLI 纳入 A1.7 workflow 的路径触发、编译和帮助检查。

截至本次记录，56 项核心测试在 Run [50295927325](https://github.com/billowy-ai/AShareData/actions/runs/50295927325) 通过；该运行覆盖数值边界和对账函数测试。新增 CLI 集成测试提交晚于该次运行，尚未取得对应 CI 结果，不计入已通过数量。

以上提交均在 `future`；测试是否通过以对应 GitHub Actions 结果为准。当前对账函数尚未接入本地采集 CLI，因此不能将“对账编排完成”或“真实三源对账通过”标记为完成。


## 本轮迭代补强（2026-12-18）
- [x] 对账主键校验收紧：要求标准交易所后缀证券代码和严格的 `datetime.date`，拒绝字符串日期及 `datetime`，避免混合键类型排序异常。
- [ ] 本轮新增边界测试等待 GitHub Actions 验证。
- [ ] 对账结果登记 DERIVED Manifest/Catalog 血缘仍未完成；本轮不将其误报为完成。
- [ ] 三源同样本 RAW→NORMALIZED→Parquet 集成验收及复权因子联动仍待完成。


### DERIVED 对账报告发布示例
```bash
python scripts/reconcile_daily_bars.py \
  --input baostock=data/normalized/market/stock_daily/baostock/run.parquet \
  --input akshare=data/normalized/market/stock_daily/akshare/run.parquet \
  --output data/derived/market/daily_bars_reconciliation/report.json \
  --data-root data --manifest-root metadata/manifests \
  --catalog-path metadata/catalog.duckdb \
  --parent-manifest <baostock-normalized-manifest-id> \
  --parent-manifest <akshare-normalized-manifest-id> \
  --run-id daily-bars-audit-2026-12-18
```
