# AShareData 数据采集方案

## 当前主目标：证券生命周期

本仓库的核心数据从“逐证券、逐交易日采集 ST 状态”调整为“全市场证券生命周期”。主要用于构建历史证券池、识别历史退市证券并避免幸存者偏差。

### 核心数据集

#### `normalized/security_master.csv`

每只证券一行，字段：

- `code`：证券代码（保留交易所后缀）
- `name`：证券简称
- `exchange`：交易所代码
- `list_date`：上市日期
- `delist_date`：退市日期；无退市日期时留空
- `list_status`：listed / delisted / unknown
- `security_type`：证券类型
- `delist_reason`：退市原因；没有明确来源时留空
- `source`、`collected_at`：来源与采集时间

#### `normalized/delisting_events.csv`

退市事件记录。当前 BaoStock 可提供退市日期，但不能提供可靠退市原因。交易所原始退市资料继续保存在 `raw/akshare/`，后续按各交易所实际字段映射和校验，不能仅凭文件存在就认为原因已补齐。

### 可选数据集

- `st_events`：ST、*ST 实施、变更、撤销事件。用于需要复现 ST 特殊交易规则的策略。
- 历史每日 ST 状态：不再作为主采集目标。已有 `daily_status.csv.gz` 保留为历史档案，不在新工作流中重复采集。

## 采集策略

1. BaoStock `query_stock_basic` 一次获取证券基础信息及 IPO / 退市日期。
2. AKShare 交易所退市接口作为补充原始来源；接口失败只记录 warning，不阻塞 BaoStock 主数据。
3. 原始来源文件保留，标准化文件统一证券代码和生命周期字段。
4. 同一证券以代码为键去重；不同来源冲突需要单独审计，不静默覆盖。
5. 退市原因只有在来源明确提供并通过字段映射验证后才填充。
6. 不因当前证券名单缺少已退市证券而推断其历史不存在；全市场覆盖仍需独立审计。

## 运行

```bash
pip install -r requirements.txt
python collect_security_lifecycle.py --providers baostock,akshare
python validate_st_data.py --strict
```

GitHub Actions 仅通过手动 workflow_dispatch 触发，避免每次代码变更自动消耗 Actions 配额。

## 现有数据迁移原则

- 保留 `data/st/normalized/daily_status.csv.gz`，不删除、不覆盖。
- 保留已有 BaoStock 证券列表和退市资料原始文件。
- 新的生命周期数据写入独立文件，不把旧日状态数据误当成完整生命周期数据。
- 在完成沪深历史证券覆盖审计前，不宣称全市场完整。
