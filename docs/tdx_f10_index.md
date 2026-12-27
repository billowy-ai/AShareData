# 通达信 F10 指数补充数据

适配公开指数 F10 网关，无需启动 TQCenter。该网关与 TQCenter 同属通达信，交叉核验时不能视为独立来源。网关使用 HTTP，数据来源和完整性仍需核验。

## 数据与日期

- `index_constituent_snapshots` 支持 `tdx_f10`，仅可采集上海时区当天的名单。原始记录保留参考日期和标志。参考日期不作为快照日期或已确认的更新时间。
- `index_constituent_adjustments` 保存接口返回的证券、调入日期、调出日期和原始标志。调出日期为空时存为 NULL。标志含义和日期边界尚未独立确认，不能据此直接生成完整的有效区间或 PIT 数据。原始行保存在 RAW 层。
- `index_valuation_daily` 合并通达信估值走势的 PE、PCF 和单独的 PE TTM 序列。各列保持来源口径，缺失值为 NULL，允许负值。日期按来源交易日保存。

接口分页会校验总数、重复行和空页。接口覆盖范围与历史起点取决于指数；历史调整数据不保证覆盖指数成立以来的每一次调整。建议与 BaoStock 的同日快照核对。

## 采集示例

在项目根目录运行，使用新的 `run-id`。默认写入项目的 data、manifests 和 catalog.duckdb。

```powershell
python scripts/collect_tdx_f10_index.py --dataset adjustments --index-codes 000016.SH 000300.SH 000905.SH --run-id tdx-f10-adjustments-001
python scripts/collect_tdx_f10_index.py --dataset valuation --index-codes 000300.SH --start-date 2024-01-01 --end-date 2024-12-31 --period all --run-id tdx-f10-valuation-001
python scripts/collect_index_constituent_snapshots.py --source tdx_f10 --index-codes 000300.SH --snapshot-date (Get-Date -Format yyyy-MM-dd) --run-id tdx-f10-snapshot-001
```

估值接口按时段返回序列，程序再按请求日期过滤。`1y` 等时段以服务端当前时间为基准，采集较早日期应使用 `all`。运行需要网络和项目依赖。重复运行相同批次时应保留原始请求参数。
