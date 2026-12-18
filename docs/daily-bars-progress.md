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
- [ ] 将对账函数接入统一本地采集编排，自动发现本次 run 的多个来源产物并将报告登记到 Manifest/Catalog 血缘。
- [ ] 补齐三源相同样本的 RAW→NORMALIZED→Parquet→Manifest/Catalog 集成验收。
- [ ] 增加重复运行幂等性、跨来源补充和冲突回归测试。
- [ ] 使用有界真实数据分别验证 BaoStock、AKShare；TQCenter 继续用注入 fixture 验证接口契约。
- [ ] 与公司行为/复权因子链路进行日线级一致性核对。

## 当前代码提交
- `fe46b4d`：数值非有限值与采集时间戳校验。
- `c58a2c1`：对应边界测试。
- `6223732`：新增三源日线对账函数。
- `892f428`：新增对账匹配、冲突、单源、重复和非有限值测试。
- `e4edbbb`：新增本地 Parquet 对账 CLI。

以上提交均在 `future`；测试是否通过以对应 GitHub Actions 结果为准。当前对账函数尚未接入本地采集 CLI，因此不能将“对账编排完成”或“真实三源对账通过”标记为完成。
