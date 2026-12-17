# Parquet 存储基础模块

A1.4 提供 PyArrow 与 Polars 的轻量存储适配，不负责数据源采集、manifest/catalog 或 DuckDB 查询（分别属于 A1.6/A1.7 和 A1.5）。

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
- 先写同目录临时文件，再原子发布；显式 `overwrite=True` 才替换目标文件。
- 只接受 PyArrow Table/RecordBatch，避免隐式猜测输入类型。
- `read_parquet` 返回 PyArrow Table；`scan_parquet` 返回 Polars LazyFrame，调用方显式 `.collect()` 执行。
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

当前提交只建立实现和测试用例；只有在安装依赖并实际运行测试后，才能记录通过结果。
