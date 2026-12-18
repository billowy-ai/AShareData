# 数据源接入与 GitHub 测试边界

## 统一原则

所有数据源、所有数据域遵循同一边界：GitHub 仓库用于实现适配器、标准化、质量规则、存储发布逻辑和自动化测试；GitHub Actions 只允许受限的接口接入验证，不承担全市场或全历史数据采集。完整数据下载由用户在本地环境执行。

## GitHub Actions 允许范围

- 单只证券，或明确限定的小样本实体集合。
- 历史行情/事件必须显式传入开始、结束日期，live smoke 最多 10 个自然日。
- 每次请求必须验证返回证券代码与请求一致，校验日期边界、重复数据、单位、复权方式和最大行数。
- 输出写入 runner 临时目录；不提交数据、不上传全量数据 artifact。
- 普通单元测试和 schema/quality 测试使用 mock，不访问外部数据源。
- live smoke 仅验证该接口和该样本，不代表数据源完整覆盖或长期可用。

## 本地全量采集

- 本地运行时才允许按用户配置的证券范围和历史区间采集。
- 本地采集应保留 RAW 响应、NORMALIZED Parquet、manifest、质量报告和 DuckDB catalog。
- 全量任务必须有断点续传、限速、重试、失败隔离和覆盖率审计；不得把 GitHub Actions 当作长期采集服务器。

## 数据源特殊约束

- TQCenter 是 Windows 桌面程序：仓库只实现可注入的接口映射层与 mock 测试；GitHub Actions 不启动或连接 TQCenter。
- BaoStock、AKShare 等 Python 库可在 Actions 中运行单标的、短日期范围 smoke。
- 数据源接口、字段单位和复权参数必须显式声明；不允许通过猜测自动推断单位。
- AKShare 与 efinance 可能共享 Eastmoney 上游，不视为独立数据源交叉验证。
