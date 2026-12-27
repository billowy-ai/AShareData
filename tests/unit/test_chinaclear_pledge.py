from datetime import date
from io import BytesIO

import pandas as pd

from ashare_data.collection.chinaclear_pledge import (
    _canonical_code, _parse_chinaclear_export, fetch_chinaclear_pledge_rows,
)


def test_export_with_spacer_row_and_bse_code():
    rows = [
        ["单一股票质押比例"],
        [],
        ["", "统计日期", "证券代码", "证券简称", "质押笔数(笔)", "无限售股份质押数量(万)",
         "有限售股份质押数量(万)", "A股总股本(万)", "质押比例（%）"],
        ["", "20251205", "920000", "北交所样本", 2, 3, 4, 100, 7],
        ["", "20251205", "000001", "平安银行", 1, 2, 3, 100, 5],
    ]
    buffer = BytesIO()
    pd.DataFrame(rows).to_excel(buffer, index=False, header=False)
    frame = _parse_chinaclear_export(buffer.getvalue())
    assert list(frame["股票代码"]) == ["920000", "000001"]
    assert frame.iloc[0]["统计日期"] == date(2025, 12, 5)
    assert _canonical_code("920000") == "920000.BJ"

    class API:
        def stock_gpzy_pledge_ratio_chinaclear(self, *, date):
            return frame

    result = fetch_chinaclear_pledge_rows(API(), [date(2025, 12, 5)])
    assert [row["security_code"] for row in result] == ["920000.BJ", "000001.SZ"]
