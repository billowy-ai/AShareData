from datetime import date
import sys

import pytest

from scripts import smoke_index_daily


def test_index_smoke_rejects_ranges_over_ten_calendar_days(monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        "smoke_index_daily.py", "--index-code", "000001.SH",
        "--start-date", "2026-12-01", "--end-date", "2026-12-11",
    ])
    with pytest.raises(SystemExit, match="at most 10 calendar days"):
        smoke_index_daily.main()


def test_index_smoke_rejects_invalid_index_code(monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        "smoke_index_daily.py", "--index-code", "000001",
        "--start-date", "2026-12-10", "--end-date", "2026-12-18",
    ])
    with pytest.raises(SystemExit, match="index-code"):
        smoke_index_daily.main()
