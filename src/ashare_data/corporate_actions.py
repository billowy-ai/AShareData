"""Corporate-action normalization and reproducible adjustment-factor calculation."""
from __future__ import annotations
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import reduce
from operator import mul
from typing import Any, Iterable, Mapping
from .security_master import optional_date, security_code

def _decimal(value: Any, field: str, *, default: Decimal | None = None) -> Decimal | None:
    if value is None or str(value).strip() in {"", "--", "nan", "None"}:
        return default
    try: result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc: raise ValueError(f"{field} must be a decimal") from exc
    if not result.is_finite(): raise ValueError(f"{field} must be finite")
    return result

def normalize_corporate_actions(records: Iterable[Mapping[str, Any]], *, source: str,
    collected_at: datetime, start_date: date, end_date: date, max_rows: int | None = None) -> list[dict[str, Any]]:
    if start_date > end_date: raise ValueError("start_date cannot be later than end_date")
    if max_rows is not None and max_rows < 1: raise ValueError("max_rows must be positive when provided")
    if collected_at.tzinfo is None or collected_at.utcoffset() is None: raise ValueError("collected_at must be timezone aware")
    rows, seen = [], set()
    for raw in records:
        code = raw.get("security_code")
        if not isinstance(code, str) or "." not in code: raise ValueError("security_code is required")
        base, exchange = code.rsplit(".", 1); code = security_code(base, exchange)
        ex_date = optional_date(raw.get("ex_date"))
        # Some announced plans do not yet have an ex-date. Preserve them in
        # NORMALIZED; only DERIVED adjustment-factor calculation requires ex_date.
        if ex_date is not None and not start_date <= ex_date <= end_date:
            raise ValueError("corporate action ex_date is outside requested range")
        action_type = str(raw.get("action_type", "")).strip().lower()
        if not action_type: raise ValueError("action_type is required")
        revision_id = str(raw.get("revision_id", "")).strip()
        if not revision_id: raise ValueError("revision_id is required to preserve revisions")
        source_record_id = raw.get("source_record_id")
        action_id = str(raw.get("action_id") or "|".join((
            code, action_type, ex_date.isoformat() if ex_date else "",
            revision_id, str(source_record_id or "")
        )))
        if action_id in seen: raise ValueError(f"duplicate corporate action id: {action_id}")
        seen.add(action_id)
        row = {"action_id": action_id, "security_code": code, "action_type": action_type,
            "announcement_date": optional_date(raw.get("announcement_date")),
            "plan_announcement_date": optional_date(raw.get("plan_announcement_date")),
            "implementation_announcement_date": optional_date(raw.get("implementation_announcement_date")),
            "record_date": optional_date(raw.get("record_date")), "ex_date": ex_date,
            "pay_date": optional_date(raw.get("pay_date")),
            "share_credit_date": optional_date(raw.get("share_credit_date")),
            "bonus_share_listing_date": optional_date(raw.get("bonus_share_listing_date")),
            "revision_id": revision_id,
            "currency": raw.get("currency", "CNY"),
            "source": source,
            "source_ids_json": raw.get("source_ids_json"),
            "source_record_ids_json": raw.get("source_record_ids_json"),
            "reconciliation_status": raw.get("reconciliation_status"),
            "source_record_id": source_record_id,
            "collected_at": collected_at.astimezone(timezone.utc)}
        for field in ("cash_dividend_per_share","bonus_share_ratio","transfer_share_ratio","share_bonus_ratio","rights_issue_ratio","rights_issue_price"):
            # Unknown is null, never silently coerced to zero. Calculations treat
            # null as zero only when evaluating a known, effective action.
            row[field] = _decimal(raw.get(field), field, default=None)
        if row["rights_issue_price"] is not None and row["rights_issue_price"] < 0:
            raise ValueError("rights_issue_price cannot be negative")
        if ((row["cash_dividend_per_share"] is not None and row["cash_dividend_per_share"] < 0)
            or any(row[f] is not None and row[f] < 0
                   for f in ("bonus_share_ratio","transfer_share_ratio","share_bonus_ratio","rights_issue_ratio"))):
            raise ValueError("dividend and share ratios cannot be negative")
        if row["rights_issue_ratio"] and row["rights_issue_price"] is None:
            raise ValueError("rights_issue_price is required when rights_issue_ratio is positive")
        rows.append(row)
        if max_rows is not None and len(rows) > max_rows:
            raise ValueError(f"corporate-action sample exceeds max_rows={max_rows}")
    return sorted(rows, key=lambda r: (
        r["security_code"], r["ex_date"] or date.min, r["action_id"]
    ))

def calculate_adjustment_factors(actions: Iterable[Mapping[str, Any]], *,
    previous_closes: Mapping[tuple[str, date], Any], calculation_version: str = "1.0.0",
    source: str | None = None) -> list[dict[str, Any]]:
    """Calculate factors from canonical reconciled facts, never provider copies.

    The NORMALIZED corporate_actions dataset is a single-fact snapshot. Its
    source field identifies the reconciliation output; source_ids_json retains
    the corroborating providers and must never be expanded into extra actions.
    """
    grouped = defaultdict(list)
    for action in actions:
        if source is not None and action.get("source") != source:
            continue
        if action.get("ex_date") is None:
            raise ValueError("cannot calculate adjustment factor for action without ex_date")
        grouped[(action["security_code"], action["ex_date"])].append(action)
    results = []
    for (code, ex_date), group in sorted(grouped.items()):
        sources = {item.get("source") for item in group if item.get("source") is not None}
        if len(sources) > 1:
            raise ValueError(
                f"multiple corporate-action sources for {code} on {ex_date}; "
                "select one source or reconcile events before factor calculation"
            )
        previous = _decimal(previous_closes.get((code, ex_date)), "previous_close")
        if previous is None or previous <= 0: raise ValueError(f"positive previous close missing for {code} on {ex_date}")
        numeric_fields = (
            "cash_dividend_per_share", "bonus_share_ratio", "transfer_share_ratio",
            "share_bonus_ratio", "rights_issue_ratio",
        )
        if not any(a.get(field) is not None for a in group for field in numeric_fields):
            raise ValueError(
                f"corporate-action terms are unknown for {code} on {ex_date}; "
                "refuse to publish a neutral factor from missing source values"
            )
        cash = sum((_decimal(a.get("cash_dividend_per_share"),"cash_dividend_per_share",default=Decimal("0")) for a in group), Decimal("0"))
        bonus = sum((_decimal(a.get("bonus_share_ratio"),"bonus_share_ratio",default=Decimal("0")) for a in group), Decimal("0"))
        transfer = sum((_decimal(a.get("transfer_share_ratio"),"transfer_share_ratio",default=Decimal("0")) for a in group), Decimal("0"))
        share_bonus = sum((_decimal(a.get("share_bonus_ratio"),"share_bonus_ratio",default=Decimal("0")) for a in group), Decimal("0"))
        rights = sum((_decimal(a.get("rights_issue_ratio"),"rights_issue_ratio",default=Decimal("0")) for a in group), Decimal("0"))
        rights_value = sum((_decimal(a.get("rights_issue_ratio"),"rights_issue_ratio",default=Decimal("0")) * _decimal(a.get("rights_issue_price"),"rights_issue_price",default=Decimal("0")) for a in group), Decimal("0"))
        denominator = Decimal("1") + bonus + transfer + share_bonus + rights
        if denominator <= 0:
            raise ValueError(f"non-positive share conversion denominator for {code} on {ex_date}")
        theoretical = (previous - cash + rights_value) / denominator
        if not theoretical.is_finite() or theoretical <= 0:
            raise ValueError(f"non-positive or non-finite theoretical ex-right price for {code} on {ex_date}")
        factor = previous / theoretical
        if not factor.is_finite() or factor <= 0:
            raise ValueError(f"invalid adjustment factor for {code} on {ex_date}")
        results.append({"security_code":code,"ex_date":ex_date,"previous_close":previous,
            "theoretical_ex_price":theoretical,"adjustment_factor":factor,
            "source_action_ids":",".join(sorted(str(a["action_id"]) for a in group)),
            "calculation_version":calculation_version})
    return results

def adjustment_multiplier(security: str, bar_date: date, factors: Iterable[Mapping[str, Any]], *,
    mode: str, anchor_date: date | None = None, base_date: date | None = None) -> Decimal:
    mode = mode.lower()
    if mode not in {"qfq","hfq","dynamic"}: raise ValueError("mode must be qfq, hfq or dynamic")
    if mode in {"qfq","dynamic"} and anchor_date is None: raise ValueError("anchor_date is required for qfq/dynamic adjustment")
    if mode == "hfq" and base_date is None: raise ValueError("base_date is required for hfq adjustment")
    if mode == "hfq" and type(base_date) is date and type(bar_date) is date and base_date > bar_date:
        raise ValueError("base_date cannot be later than bar_date")
    if type(bar_date) is not date:
        raise TypeError("bar_date must be datetime.date")
    if anchor_date is not None and type(anchor_date) is not date:
        raise TypeError("anchor_date must be datetime.date")
    if base_date is not None and type(base_date) is not date:
        raise TypeError("base_date must be datetime.date")
    if mode in {"qfq", "dynamic"} and anchor_date < bar_date:
        raise ValueError("anchor_date cannot be earlier than bar_date")

    relevant = []
    seen_dates = set()
    for row in factors:
        if row.get("security_code") != security:
            continue
        ex_date = row.get("ex_date")
        if type(ex_date) is not date:
            raise ValueError("adjustment factor ex_date must be datetime.date")
        if ex_date in seen_dates:
            raise ValueError(
                f"duplicate adjustment factor for {security} on {ex_date}; "
                "reconcile factors before applying them"
            )
        seen_dates.add(ex_date)
        try:
            factor = _decimal(row.get("adjustment_factor"), "adjustment_factor")
        except ValueError as exc:
            raise ValueError(
                f"adjustment factor must be finite and positive for {security} on {ex_date}"
            ) from exc
        if factor is None or factor <= 0:
            raise ValueError(
                f"adjustment factor must be finite and positive for {security} on {ex_date}"
            )
        if mode in {"qfq", "dynamic"} and bar_date < ex_date <= anchor_date:
            relevant.append(Decimal("1") / factor)
        elif mode == "hfq" and base_date < ex_date <= bar_date:
            relevant.append(factor)
    return reduce(mul, relevant, Decimal("1"))

def adjust_price(raw_price: Any, security: str, bar_date: date,
    factors: Iterable[Mapping[str, Any]], **kwargs: Any) -> Decimal:
    price = _decimal(raw_price, "raw_price")
    if price is None: raise ValueError("raw_price is required")
    return (price * adjustment_multiplier(security, bar_date, factors, **kwargs)).quantize(Decimal("0.0000000001"))
