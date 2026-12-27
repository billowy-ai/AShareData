"""Schema-aware dataset quality checks for Arrow tables and Parquet files."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from ashare_data.schema import SchemaRegistryError, load_registry, validate_table


@dataclass(frozen=True)
class QualityCheck:
    check_id: str
    passed: bool
    violations: int
    message: str
    samples: tuple[str, ...] = ()


@dataclass(frozen=True)
class QualityReport:
    dataset_name: str
    run_id: str
    checked_at: datetime
    row_count: int
    passed: bool
    checks: tuple[QualityCheck, ...]
    quality_rules_version: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_name": self.dataset_name,
            "run_id": self.run_id,
            "checked_at": self.checked_at.astimezone(timezone.utc).isoformat(),
            "row_count": self.row_count,
            "passed": self.passed,
            "quality_rules_version": self.quality_rules_version,
            "checks": [asdict(item) for item in self.checks],
        }


class QualityValidator:
    """Run configured schema, key, range, date and cross-field checks."""

    def __init__(self, schema_registry_path: str | Path, rules_path: str | Path) -> None:
        self.registry = load_registry(schema_registry_path)
        try:
            with Path(rules_path).open("r", encoding="utf-8") as stream:
                self.rules = yaml.safe_load(stream)
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(f"Cannot load quality rules: {exc}") from exc
        if not isinstance(self.rules, dict) or not isinstance(self.rules.get("quality_rules_version"), str):
            raise ValueError("quality rules must declare quality_rules_version")
        datasets = self.rules.get("datasets")
        if not isinstance(datasets, dict):
            raise ValueError("quality rules datasets must be a mapping")
        for name, rule in datasets.items():
            if name not in self.registry["datasets"]:
                raise ValueError(f"quality rules reference unknown schema dataset: {name}")
            if not isinstance(rule, dict):
                raise ValueError(f"quality rules for {name} must be a mapping")
            numeric = rule.get("numeric_ranges", {})
            if not isinstance(numeric, dict):
                raise ValueError(f"{name}.numeric_ranges must be a mapping")
            for field_name, bounds in numeric.items():
                if not isinstance(bounds, dict) or not any(key in bounds for key in ("min", "max")):
                    raise ValueError(f"{name}.numeric_ranges.{field_name} must declare min and/or max")

    def validate_table(
        self,
        dataset_name: str,
        table: pa.Table,
        *,
        run_id: str,
        expected_start_date: date | None = None,
        expected_end_date: date | None = None,
    ) -> QualityReport:
        if not isinstance(table, pa.Table):
            raise TypeError("table must be a pyarrow.Table")
        if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
            raise ValueError("run_id must be a safe non-empty identifier")
        dataset = self.registry["datasets"].get(dataset_name)
        if dataset is None:
            raise KeyError(f"Unknown schema dataset: {dataset_name}")
        if expected_start_date and expected_end_date and expected_start_date > expected_end_date:
            raise ValueError("expected_start_date cannot be later than expected_end_date")

        checks: list[QualityCheck] = []
        try:
            validate_table(table, self.registry, dataset_name)
            checks.append(QualityCheck("schema_contract", True, 0, "Schema, types, nullability and enums match"))
        except (SchemaRegistryError, TypeError) as exc:
            checks.append(QualityCheck("schema_contract", False, 1, str(exc)))

        row_count = table.num_rows
        allow_empty = self.rules["datasets"].get(dataset_name, {}).get("allow_empty", False)
        checks.append(QualityCheck(
            "non_empty", allow_empty or row_count > 0, 0 if allow_empty or row_count > 0 else 1,
            "Dataset contains rows" if row_count else ("Empty dataset is allowed" if allow_empty else "Dataset is empty"),
        ))

        primary_key = dataset["primary_key"]
        missing_keys = [key for key in primary_key if key not in table.column_names]
        if missing_keys:
            checks.append(QualityCheck("primary_key_unique", False, 1, f"Primary-key columns missing: {missing_keys}"))
        else:
            seen: set[tuple[Any, ...]] = set()
            duplicates: list[str] = []
            for row in zip(*(table[key].to_pylist() for key in primary_key)):
                if row in seen and len(duplicates) < 5:
                    duplicates.append(repr(row))
                seen.add(row)
            duplicate_count = 0
            if row_count:
                duplicate_count = row_count - len(seen)
            checks.append(QualityCheck(
                "primary_key_unique", duplicate_count == 0, duplicate_count,
                "Primary key is unique" if duplicate_count == 0 else "Duplicate primary-key values found",
                tuple(duplicates),
            ))

        rule = self.rules["datasets"].get(dataset_name, {})
        for field_name, bounds in rule.get("numeric_ranges", {}).items():
            if field_name not in table.column_names:
                checks.append(QualityCheck(f"range:{field_name}", False, 1, f"Range field missing: {field_name}"))
                continue
            field_type = table.schema.field(field_name).type
            if not (pa.types.is_integer(field_type) or pa.types.is_floating(field_type) or pa.types.is_decimal(field_type)):
                checks.append(QualityCheck(f"range:{field_name}", False, 1, f"Range field is not numeric: {field_name}"))
                continue
            invalid = []
            for index, value in enumerate(table[field_name].to_pylist()):
                if value is None:
                    continue
                if ("min" in bounds and value < bounds["min"]) or ("max" in bounds and value > bounds["max"]):
                    if len(invalid) < 5:
                        invalid.append(f"row={index}, value={value}")
            # Count all violations, not only the bounded sample.
            violations = sum(
                1 for value in table[field_name].to_pylist() if value is not None
                and (("min" in bounds and value < bounds["min"]) or ("max" in bounds and value > bounds["max"]))
            )
            checks.append(QualityCheck(
                f"range:{field_name}", violations == 0, violations,
                f"{field_name} is within configured bounds" if violations == 0 else f"{field_name} has out-of-range values",
                tuple(invalid),
            ))

        date_field = rule.get("date_field")
        if date_field:
            if date_field not in table.column_names:
                checks.append(QualityCheck("date_range", False, 1, f"Date field missing: {date_field}"))
            else:
                date_type = table.schema.field(date_field).type
                if not (pa.types.is_date(date_type) or pa.types.is_timestamp(date_type)):
                    checks.append(QualityCheck("date_range", False, 1, f"Date field has unsupported type: {date_type}"))
                else:
                    invalid = []
                    violations = 0
                    for index, value in enumerate(table[date_field].to_pylist()):
                        if value is None:
                            continue
                        if isinstance(value, datetime):
                            value = value.date()
                        if ((expected_start_date and value < expected_start_date)
                                or (expected_end_date and value > expected_end_date)):
                            violations += 1
                            if len(invalid) < 5:
                                invalid.append(f"row={index}, value={value}")
                    checks.append(QualityCheck(
                        "date_range", violations == 0, violations,
                        "Dates are within requested range" if violations == 0 else "Dates fall outside requested range",
                        tuple(invalid),
                    ))

        if rule.get("ohlc_consistency"):
            fields = ("open", "high", "low", "close")
            if not all(field in table.column_names for field in fields):
                checks.append(QualityCheck("ohlc_consistency", False, 1, "OHLC fields are incomplete"))
            else:
                field_types = [table.schema.field(field).type for field in fields]
                if not all(pa.types.is_integer(t) or pa.types.is_floating(t) or pa.types.is_decimal(t) for t in field_types):
                    checks.append(QualityCheck("ohlc_consistency", False, 1, "OHLC fields must be numeric"))
                else:
                    samples = []
                    violation_count = 0
                    values = [table[field].to_pylist() for field in fields]
                    for index, (open_, high, low, close) in enumerate(zip(*values)):
                        if any(value is None for value in (open_, high, low, close)):
                            continue
                        if high < low or high < open_ or high < close or low > open_ or low > close:
                            violation_count += 1
                            if len(samples) < 5:
                                samples.append(f"row={index}, open={open_}, high={high}, low={low}, close={close}")
                    checks.append(QualityCheck(
                        "ohlc_consistency", violation_count == 0, violation_count,
                        "OHLC relationships are valid" if violation_count == 0 else "OHLC high/low relationships are inconsistent",
                        tuple(samples),
                    ))

        return QualityReport(
            dataset_name=dataset_name,
            run_id=run_id,
            checked_at=datetime.now(timezone.utc),
            row_count=row_count,
            passed=all(item.passed for item in checks),
            checks=tuple(checks),
            quality_rules_version=self.rules["quality_rules_version"],
        )

    def validate_parquet(
        self,
        dataset_name: str,
        path: str | Path,
        *,
        run_id: str,
        expected_start_date: date | None = None,
        expected_end_date: date | None = None,
    ) -> QualityReport:
        table = pq.read_table(Path(path))
        return self.validate_table(
            dataset_name, table, run_id=run_id,
            expected_start_date=expected_start_date, expected_end_date=expected_end_date,
        )


def write_quality_report(report: QualityReport, root: str | Path) -> Path:
    """Publish an immutable JSON quality report without overwriting an existing run."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", report.run_id):
        raise ValueError("report run_id must be a safe non-empty identifier")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", report.dataset_name):
        raise ValueError("report dataset_name must be a safe identifier")
    target = Path(root) / report.dataset_name / f"{report.run_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(report.to_dict(), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    fd, temp_name = tempfile.mkstemp(prefix=".quality.", suffix=".tmp", dir=target.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp_path, target)
        except FileExistsError:
            try:
                existing = json.loads(target.read_text(encoding="utf-8"))
                # Round-trip through JSON so tuples (for example check.samples)
                # use the same canonical list representation as the persisted
                # report. Without this, equivalent reports compare unequal.
                requested = json.loads(json.dumps(
                    report.to_dict(), ensure_ascii=False, sort_keys=True,
                ))
                # checked_at is execution metadata; the report is reusable
                # only when every substantive validation result is identical.
                existing.pop("checked_at", None)
                requested.pop("checked_at", None)
            except (OSError, json.JSONDecodeError, AttributeError) as exc:
                raise FileExistsError(f"existing quality report is unreadable: {target}") from exc
            if existing != requested:
                raise FileExistsError(f"quality report already exists with different validation results: {target}")
    finally:
        temp_path.unlink(missing_ok=True)
    return target
