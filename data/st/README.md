# A股 ST 与退市数据

本目录用于保存 A 股当前及历史 ST、*ST、退市相关数据。

## 目录布局

```text
data/st/
├── README.md
├── manifest.json
├── quality_report.json
├── raw/
│   ├── baostock/stock_basic.csv
│   └── akshare/
│       ├── current_st.csv
│       ├── delisted_board.csv
│       ├── delisted_sh.csv
│       └── delisted_sz.csv
├── normalized/
│   ├── daily_status.csv.gz
│   ├── current_st.csv
│   └── delisted_baostock.csv
└── .cache/baostock/  # per-security resume cache
```

## 核心数据字段

### normalized/daily_status.csv.gz

| 字段 | 说明 |
|---|---|
| trade_date | 交易日期 |
| code | BaoStock 代码，如 sh.600000 |
| is_st | 1=ST，0=非ST，空值=未知 |
| source | 数据来源 |
| collected_at | 采集时间（UTC） |

### normalized/current_st.csv

| 字段 | 说明 |
|---|---|
| code | 股票代码（尽力标准化；原始字段在 raw 中保留） |
| name | 股票简称 |
| source | 数据来源 |
| collected_at | 采集时间（UTC） |

### normalized/delisted_baostock.csv

保留 BaoStock 证券基础字段：`code`、`code_name`、`ipoDate`、`outDate`、`type`、`status`，并增加来源与采集时间。退市记录筛选条件为 `type=1`、`status=0`、`outDate` 非空。

## 采集与校验

```bash
python -m pip install -r requirements.txt
python scripts/collect_st_data.py --start-date 1990-01-01
python scripts/validate_st_data.py --strict
```

默认断点续传。强制重新下载 BaoStock 历史状态：

```bash
python scripts/collect_st_data.py --start-date 1990-01-01 --no-resume
```

只更新 AKShare 快照：

```bash
python scripts/collect_st_data.py --providers akshare
```

## 口径和限制

1. BaoStock 日线 `isST` 是历史每日状态主来源；空值保留为未知。
2. BaoStock `query_stock_basic` 提供上市日期、退市日期和状态，不提供完整退市原因。
3. AKShare 退市板块不等于全部历史退市证券。
4. 当前 ST 名单绝不回填到历史日期。
5. 第一阶段不伪造 ST 公告日、实施日和撤销日；后续需从交易所/巨潮公告采集事件。
6. BaoStock 的 `isST` 是二值标记，不能单独区分 ST、*ST 和其他风险警示类型。
7. 未完成证券覆盖率、年份覆盖率和公告抽样校验前，不宣称全量完整。
