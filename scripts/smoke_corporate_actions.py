"""Bounded live smoke for one-security corporate-action discovery.

This script is intended for an explicitly triggered GitHub Actions run or local
verification. It never enumerates securities and never writes collected data.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from ashare_data.corporate_actions_mapping import (
    CORPORATE_ACTION_MAPPING_VERSION,
    normalize_corporate_action_source_rows,
)
from ashare_data.collection.corporate_actions import (
    fetch_akshare_dividend_history,
    fetch_baostock_dividend_year,
)


_CODE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")


_DATE_FIELDS = ("实施方案公告日期", "股权登记日", "除权日", "派息日", "股份到账日")
_LABEL_FIELDS = ("报告时间", "分红类型", "实施方案分红说明")
_RATIO_FIELDS = ("派息比例", "送股比例", "转增比例")


def _is_blank(value: object) -> bool:
    return value is None or str(value).strip() in {"", "--", "-", "nan", "NaN", "None"}


def _valid_source_date(value: object) -> bool:
    text = str(value).strip()
    if _is_blank(value):
        return True
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            # A-share companies did not exist in 1970; epoch dates often mean
            # a source-side timestamp conversion defect, not a real event date.
            return parsed.year >= 1990
        except ValueError:
            pass
    return False


def _valid_ratio(value: object) -> bool:
    if _is_blank(value):
        return True
    text = str(value).strip().replace(",", "").replace("%", "")
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        return False
    return number.is_finite() and number >= 0


def audit_cninfo_dividend_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    """Audit source-native CNINFO rows without guessing units or rewriting values."""
    payloads = [row.get("source_payload") or {} for row in rows]
    present_fields = sorted({key for payload in payloads for key in payload})
    date_checks = {
        field: {
            "present": sum(field in payload for payload in payloads),
            "non_empty": sum(field in payload and not _is_blank(payload.get(field)) for payload in payloads),
            "invalid": sum(field in payload and not _valid_source_date(payload.get(field)) for payload in payloads),
        }
        for field in _DATE_FIELDS
    }
    label_checks = {
        field: {
            "present": sum(field in payload for payload in payloads),
            "non_empty": sum(field in payload and not _is_blank(payload.get(field)) for payload in payloads),
        }
        for field in _LABEL_FIELDS
    }
    ratio_checks = {
        field: {
            "present": sum(field in payload for payload in payloads),
            "non_empty": sum(field in payload and not _is_blank(payload.get(field)) for payload in payloads),
            "invalid": sum(field in payload and not _valid_ratio(payload.get(field)) for payload in payloads),
        }
        for field in _RATIO_FIELDS
    }
    serialized = [json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str) for payload in payloads]
    duplicate_count = len(serialized) - len(set(serialized))
    invalid_count = sum(item["invalid"] for item in date_checks.values()) + sum(
        item["invalid"] for item in ratio_checks.values()
    )
    return {
        "rows": len(rows),
        "unique_source_rows": len(set(serialized)),
        "duplicate_source_rows": duplicate_count,
        "source_fields": present_fields,
        "date_field_checks": date_checks,
        "label_field_checks": label_checks,
        "ratio_field_checks": ratio_checks,
        "invalid_non_empty_values": invalid_count,
        "quality_status": "pass" if invalid_count == 0 and duplicate_count == 0 else "fail",
        "unit_interpretation": "not_performed_source_values_preserved",
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("akshare", "baostock"), required=True)
    parser.add_argument("--security-code", required=True)
    parser.add_argument("--year", type=int, help="Required for BaoStock annual query")
    args = parser.parse_args()
    if not _CODE.fullmatch(args.security_code):
        parser.error("--security-code must be one code in NNNNNN.SH/SZ/BJ format")
    if args.source == "baostock" and args.year is None:
        parser.error("--year is required for BaoStock (the provider endpoint is annual)")
    if args.source == "akshare" and args.year is not None:
        parser.error("--year is not supported by the CNINFO history endpoint")
    if args.year is not None and not 1990 <= args.year <= date.today().year:
        parser.error("--year must be between 1990 and the current year")
    return args


def main() -> int:
    args = parse_args()
    if args.source == "akshare":
        rows = fetch_akshare_dividend_history(args.security_code)
        endpoint = "stock_dividend_cninfo"
    else:
        rows = fetch_baostock_dividend_year(args.security_code, args.year)
        endpoint = "query_dividend_data"
    # Run the exact source mapping and canonical normalizer on this bounded live
    # sample. No source payloads or data files are written.
    normalized_rows = normalize_corporate_action_source_rows(
        args.source, rows, collected_at=datetime.now(timezone.utc),
        start_date=date(1900, 1, 1), end_date=date(2100, 12, 31),
    )
    normalized_sample = [{
        key: str(row.get(key)) if row.get(key) is not None else None
        for key in (
            "action_type", "announcement_date", "record_date", "ex_date",
            "pay_date", "cash_dividend_per_share", "bonus_share_ratio",
            "transfer_share_ratio", "share_bonus_ratio", "rights_issue_ratio",
            "rights_issue_price",
        )
    } for row in normalized_rows[:10]]
    # Do not print source payloads: report bounded request metadata, shape and
    # a small canonical-value sample after unit conversion.
    fields = sorted({key for row in rows for key in row})
    audit = audit_cninfo_dividend_rows(rows) if args.source == "akshare" else None
    payload_fields = sorted({
        key
        for row in rows
        for key in (row.get("source_payload") or row).keys()
        if isinstance(row.get("source_payload") or row, dict)
    })
    print(json.dumps({
        "status": "success",
        "source": args.source,
        "endpoint": endpoint,
        "security_code": args.security_code,
        "year": args.year,
        "rows": len(rows),
        "normalized_rows": len(normalized_rows),
        "mapping_version": CORPORATE_ACTION_MAPPING_VERSION,
        "normalized_sample": normalized_sample,
        "record_fields": fields,
        "source_payload_fields": payload_fields,
        "data_written": False,
        "scope": "one security only",
        "data_quality_audit": audit,
    }, ensure_ascii=False, indent=2))
    return 0 if audit is None or audit["quality_status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
