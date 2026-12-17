# Parquet 存储基础模块

A1.4 提供 PyArrow 与 Polars 的轻量 Parquet 存储适配；A1.5 的 DuckDB 查询封装见 `docs/duckdb-catalog.md`。本模块不负责数据源采集、manifest、版本和血缘（A1.6）。

## API

```python
import pyarrow as pa
from ashare_data.storage import read_parquet, scan_parquet, validate_parquet, write_parquet

table = pa.table({
    "security_code": ["600000.SH"],
    "volume": pa.array([1000], type=pa.int64()),
})
path = write_parquet(table, "data/normalized/market/stock_daily/sample.parquet")
restored = read_parquet(path)
lazy = scan_parquet(path)
info = validate_parquet(path, expected_schema=table.schema)
```

## 约束

- 默认使用 ZSTD 压缩。
- 默认禁止覆盖已有文件；同名文件存在时抛出 `FileExistsError`。
- 先写同目录临时文件，再原子发布；显式 `overwrite=True` 才替换目标。
- `overwrite=False` 使用硬链接原子发布，因此目标文件系统必须支持硬链接。若文件系统不支持，写入会明确失败；不会降级为存在竞态的“先检查、再重命名”。
- `overwrite=True` 使用同目录 `os.replace` 原子替换。
- 只接受 PyArrow Table/RecordBatch，避免隐式猜测输入类型。
- `read_parquet` 返回 PyArrow Table；`columns=None` 读取全部列，显式列序列（包括空序列）会传递给 PyArrow。
- `scan_parquet` 返回 Polars LazyFrame，调用方显式 `.collect()` 执行。
- `validate_parquet` 可校验 Arrow schema，并返回行数、row groups、列名和压缩方式。
- Catalog、manifest、数据版本、目录分区编排尚未实现，不应把本模块当成完整数据底座。

## 本地测试

在仓库根目录执行：

```bash
python -m pip install -r requirements-dev.txt
PYTHONPATH=src python -m pytest tests/unit/test_parquet_storage.py -q
```

Windows PowerShell 可使用：

```powershell
python -m pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"
python -m pytest tests/unit/test_parquet_storage.py -q
```

当前测试覆盖读写往返、RecordBatch、非法输入、列选择、默认禁止覆盖、显式覆盖、Schema 不匹配和 Polars Lazy scan。代码提交或静态审查不等于测试通过；必须在已安装依赖的环境实际运行测试并保存结果。
