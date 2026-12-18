"""Source-specific corporate-action mappings into the canonical per-share model.

RAW provider records must be retained independently. These functions only map
verified source semantics; they never infer missing dates, amounts or ratios.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from .security_master import optional_date


def _value(payload: Mapping[str, Any], key: str) -> Any:
    value = payload.get(key)
    if value is None or str(value).strip() in {"", "--", "nan", "NaN", "None", "null"}:
        return None
    return value


def _decimal(value: Any, field: str) -> Decimal | None:
    if value is None:
        return None
    try:
        result = Decimal(str(value).replace(",", "").replace("%", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be numeric, got {value!r}") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return result


def _fingerprint(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _action_type(cash: Decimal | None, bonus: Decimal | None,
                 transfer: Decimal | None, rights: Decimal | None = None) -> str:
    present = [
        cash is not None and cash != 0,
        bonus is not None and bonus != 0,
        transfer is not None and transfer != 0,
        rights is not None and rights != 0,
    ]
    count = sum(present)
    if count == 0:
        return "unknown"
    if count > 1:
        return "combined"
    return ("cash_dividend" if present[0] else
            "bonus_share" if present[1] else
            "transfer_share" if present[2] else "rights_issue")


def map_akshare_cninfo_dividend_row(
    security_code: str, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Map CNINFO ratios stated per 10 shares to canonical per-share units."""
    if not isinstance(payload, Mapping):
        raise TypeError("AKShare CNINFO payload must be a mapping")
    cash_10 = _decimal(_value(payload, "派息比例"), "派息比例")
    bonus_10 = _decimal(_value(payload, "送股比例"), "送股比例")
    transfer_10 = _decimal(_value(payload, "转增比例"), "转增比例")
    cash = cash_10 / Decimal("10") if cash_10 is not None else None
    bonus = bonus_10 / Decimal("10") if bonus_10 is not None else None
    transfer = transfer_10 / Decimal("10") if transfer_10 is not None else None
    source_record_id = "akshare-cninfo:" + _fingerprint(payload)
    return {
        "security_code": security_code,
        "action_type": _action_type(cash, bonus, transfer),
        "announcement_date": optional_date(_value(payload, "实施方案公告日期")),
        "record_date": optional_date(_value(payload, "股权登记日")),
        "ex_date": optional_date(_value(payload, "除权日")),
        "pay_date": optional_date(_value(payload, "派息日")),
        "cash_dividend_per_share": cash,
        "bonus_share_ratio": bonus,
        "transfer_share_ratio": transfer,
        "rights_issue_ratio": None,
        "rights_issue_price": None,
        "currency": "CNY",
        "revision_id": _fingerprint(payload),
        "source_record_id": source_record_id,
    }


def map_baostock_dividend_row(
    security_code: str, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Map BaoStock's already-per-share dividend fields without rescaling."""
    if not isinstance(payload, Mapping):
        raise TypeError("BaoStock dividend payload must be a mapping")
    cash = _decimal(_value(payload, "dividCashPsBeforeTax"), "dividCashPsBeforeTax")
    bonus = _decimal(_value(payload, "dividStocksPs"), "dividStocksPs")
    transfer = _decimal(_value(payload, "dividReserveToStockPs"), "dividReserveToStockPs")
    source_record_id = "baostock-dividend:" + _fingerprint(payload)
    return {
        "security_code": security_code,
        "action_type": _action_type(cash, bonus, transfer),
        "announcement_date": optional_date(_value(payload, "dividPlanDate")),
        "record_date": optional_date(_value(payload, "dividRegistDate")),
        "ex_date": optional_date(_value(payload, "dividOperateDate")),
        "pay_date": optional_date(_value(payload, "dividPayDate")),
        "cash_dividend_per_share": cash,
        "bonus_share_ratio": bonus,
        "transfer_share_ratio": transfer,
        "rights_issue_ratio": None,
        "rights_issue_price": None,
        "currency": "CNY",
        "revision_id": _fingerprint(payload),
        "source_record_id": source_record_id,
    }


def map_akshare_cninfo_dividend_rows(
    records: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Map collector envelopes returned by AKShareDividendHistoryCollector."""
    output = []
    for row in records:
        payload = row.get("source_payload")
        if not isinstance(payload, Mapping):
            raise ValueError("AKShare collector row is missing source_payload")
        output.append(map_akshare_cninfo_dividend_row(row["security_code"], payload))
    return output


def map_baostock_dividend_rows(
    records: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Map BaoStock collector rows, excluding the envelope security_code."""
    output = []
    for row in records:
        payload = {key: value for key, value in row.items() if key != "security_code"}
        output.append(map_baostock_dividend_row(row["security_code"], payload))
    return output
