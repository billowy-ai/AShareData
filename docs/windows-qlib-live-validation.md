# Windows 本机官方 Qlib CSV→BIN 端到端实测

测试日期：2026-12-27（Windows 本机时钟）。生产目录未写入，全部输入、输出与报告位于隔离目录 `D:/tmp/qlib-live-evidence/2026-12-27/`（原始证据受控引用，不入库）。

## 环境与链路

- 数据源：BaoStock `query_history_k_data_plus`（`adjustflag=3` 不复权），3 只证券 × 5 个交易日（2025-12-01 至 2025-12-05），共 15 行；CSV 列为 `date,open,high,low,close,volume,money,factor`，`price_mode=raw`，`factor=1`。
- CSV 输入：`SH600000.csv`、`SH600016.csv`、`SZ000001.csv`（3 个文件）及 `qlib_export_manifest.json`。
- 转换：`scripts/convert_qlib_csv_to_bin.py` 调用本机官方 Qlib `D:/workspaces/python3.7/qlib/scripts/dump_bin.py dump_all`，解释器 `D:/languages/anaconda3/envs/python12/python.exe`（qlib 0.9.8.dev31）。
- 读回：官方 `qlib.init(provider_uri=..., region='cn')` + `D.features(instruments, ['$open','$high','$low','$close','$volume','$money','$factor'], freq='day')`。

## 结果

| 项目 | 结果 |
|---|---|
| CSV 输入 | 3 证券 / 15 行，manifest 与逐文件 SHA-256 校验通过 |
| 官方 dump_bin | 成功生成 `calendars/day.txt`（5 行，SHA-256 `2d966898787efa5e72098b23d4898129f51e5460b560b1118a964e107e31865f`）、`instruments/all.txt`（3 行，SHA-256 `c18b422a010608ea2f3443aee9ff4841a5d5de4cf5701d139b3b3f68afe698bd`）、21 个 feature BIN |
| DataProvider 读回 | 15 行 × 7 字段与 CSV 全部对齐，0 项不匹配；最大绝对差 47.07（money 约 7.8 亿），最大相对差 `5.71e-8`，符合 Qlib BIN 的 float32 精度限制 |
| 转换清单 | `asharedata_conversion_manifest.json` 已生成，`status=completed` |

## 实测发现并修复的兼容性问题

1. 官方 `dump_bin.py` 将 `instruments/all.txt` 写为大写代码，但 `features/` 目录名为小写（如 `sh600000`）；原校验器要求目录名与 CSV 文件名大小写完全一致，导致 Windows 官方转换被误判失败。现按大小写不敏感匹配目录名，同时拒绝重复大小写目录（Windows 不区分大小写文件系统下无法共存，相关回归测试在非 Windows 平台运行）。
2. 官方 `dump_bin.py` 生成的 feature 文件名为 `close.day.bin` 等（无 `$` 前缀），`$close` 仅是 Qlib 表达式前缀；原校验器错误要求 `$close.day.bin`。现按官方命名校验，并同步更新回归测试与篡改检测用例。

全量单元测试：`846 passed, 9 skipped`（新增 2 项 Windows 官方命名兼容回归，其中大小写重复目录用例在 Windows 上跳过）。

## 覆盖边界

本项仅证明「有界真实 CSV → 官方 dump_bin → 官方 DataProvider 读回」链路在 Windows 本机可用，不构成全市场/全历史导出验收；QFQ 模式仍依赖公司行为与复权因子历史验收，Alpha158/Alpha191 与参考实现对齐亦未执行。对应 RT-109、RT-110 可升级为 L1/L2 部分通过，L3/L4 保持未验证。
