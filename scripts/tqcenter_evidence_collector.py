"""Create a reproducible, bounded Windows TQCenter evidence pack.

The plan is declarative JSON: no eval, no dynamic imports, no implicit full-market
requests. Raw API return values are serialized without schema normalization.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import time
import traceback
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_ENDPOINTS = {
    "get_stock_list", "get_stock_info", "get_stock_info_batch",
    "get_market_data", "get_trading_dates", "get_divid_factors",
    "get_gb_info", "get_gb_info_by_date", "get_exday_data",
    "get_sector_list", "get_stock_list_in_sector", "get_financial_data",
    "get_zdt_data", "get_gpjy_value", "get_bkjy_value", "get_scjy_value",
    "get_version", "get_trackzs_etf_info", "get_kzz_info_batch",
}
MAX_CALLS = 100
MAX_REQUESTED_SECURITIES = 10
MAX_CALENDAR_DAYS = 15000
MAX_OUTPUT_BYTES = 250 * 1024 * 1024


def json_safe(value: Any) -> Any:
    """Convert pandas/numpy/date values while preserving DataFrame shape and dtypes."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item") and callable(value.item):
        try:
            return json_safe(value.item())
        except (ValueError, TypeError):
            pass
    if hasattr(value, "to_dict") and hasattr(value, "columns"):
        return {
            "__type__": "dataframe",
            "index_name": getattr(value.index, "name", None),
            "index": [json_safe(x) for x in value.index.tolist()],
            "columns": [str(x) for x in value.columns.tolist()],
            "dtypes": {str(k): str(v) for k, v in value.dtypes.items()},
            "records": json_safe(value.to_dict(orient="records")),
        }
    if hasattr(value, "to_dict") and hasattr(value, "index"):
        return {
            "__type__": "series",
            "name": str(getattr(value, "name", "")),
            "index_name": getattr(value.index, "name", None),
            "index": [json_safe(x) for x in value.index.tolist()],
            "dtype": str(getattr(value, "dtype", "")),
            "values": [json_safe(x) for x in value.tolist()],
        }
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if hasattr(value, "tolist"):
        try:
            return json_safe(value.tolist())
        except (ValueError, TypeError):
            pass
    return {"__type__": type(value).__name__, "__repr__": repr(value)}


def validate_plan(plan: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(plan, dict) or not isinstance(plan.get("calls"), list):
        raise ValueError("plan must be an object containing a calls array")
    calls = plan["calls"]
    if not 1 <= len(calls) <= MAX_CALLS:
        raise ValueError(f"calls must contain 1..{MAX_CALLS} entries")
    for i, call in enumerate(calls, 1):
        if not isinstance(call, dict):
            raise ValueError(f"calls[{i}] must be an object")
        endpoint = call.get("endpoint")
        if endpoint not in ALLOWED_ENDPOINTS:
            raise ValueError(f"calls[{i}] endpoint is not allowlisted: {endpoint!r}")
        if not isinstance(call.get("parameters", {}), dict):
            raise ValueError(f"calls[{i}].parameters must be an object")
        if not isinstance(call.get("args", []), list):
            raise ValueError(f"calls[{i}].args must be an array")
        params = call.get("parameters", {})
        for key in ("stock_list", "security_codes"):
            if key in params:
                codes = params[key]
                if not isinstance(codes, list) or not 1 <= len(codes) <= MAX_REQUESTED_SECURITIES:
                    raise ValueError(f"calls[{i}].{key} must contain 1..{MAX_REQUESTED_SECURITIES} explicit codes")
        start = params.get("start_time") or params.get("start_date")
        end = params.get("end_time") or params.get("end_date")
        if start and end:
            try:
                a = datetime.strptime(str(start)[:8], "%Y%m%d").date()
                b = datetime.strptime(str(end)[:8], "%Y%m%d").date()
            except ValueError as exc:
                raise ValueError(f"calls[{i}] dates must use YYYYMMDD") from exc
            if a > b or (b - a).days > MAX_CALENDAR_DAYS:
                raise ValueError(f"calls[{i}] date range invalid or exceeds {MAX_CALENDAR_DAYS} days")
    return calls


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_safe(payload), ensure_ascii=False, indent=2), encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True, help="JSON plan authored in the repository")
    parser.add_argument("--output", type=Path, default=Path("TQCenter-Evidence"))
    parser.add_argument("--initialize-path", type=Path, default=Path(__file__).resolve())
    parser.add_argument("--package-id", default=None)
    parser.add_argument("--zip", action="store_true", help="Also create a ZIP beside the evidence directory")
    args = parser.parse_args()

    plan_path = args.plan.resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    calls = validate_plan(plan)
    package_id = args.package_id or f"TQCenter-Evidence-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in package_id):
        raise SystemExit("package-id may contain only letters, digits, dash and underscore")
    output = args.output.resolve() / package_id
    output.mkdir(parents=True, exist_ok=False)

    environment = {
        "platform": platform.platform(),
        "windows_version": platform.version() if sys.platform == "win32" else None,
        "python_version": sys.version,
        "python_bits": platform.architecture()[0],
        "python_executable": sys.executable,
        "timezone_local": str(datetime.now().astimezone().tzinfo),
        "collected_at": datetime.now().astimezone().isoformat(),
        "tqcenter_initialize_path": str(args.initialize_path.resolve()),
        "plan_file": plan_path.name,
    }
    try:
        import pandas as pd
        environment["pandas_version"] = pd.__version__
    except Exception:
        environment["pandas_version"] = None

    write_json(output / "environment.json", environment)
    write_json(output / "plan.json", plan)
    try:
        from tqcenter import tq
        tq.initialize(str(args.initialize_path.resolve()))
        environment["tqcenter_client_version"] = str(getattr(tq, "__version__", "not_exposed_by_client"))
        write_json(output / "environment.json", environment)
    except Exception as exc:
        write_json(output / "initialization_error.json", {
            "error_type": type(exc).__name__, "error": str(exc),
            "traceback": traceback.format_exc(),
        })
        raise SystemExit(f"TQCenter initialization failed; evidence retained at {output}") from exc

    results, files, failed = [], [], 0
    for index, call in enumerate(calls, 1):
        endpoint = call["endpoint"]
        request_id = str(call.get("request_id") or f"req-{index:04d}")
        params = call.get("parameters", {})
        started = time.perf_counter()
        entry = {
            "request_id": request_id, "endpoint": endpoint,
            "request_time": datetime.now().astimezone().isoformat(),
            "parameters": params, "args": call.get("args", []),
        }
        try:
            method = getattr(tq, endpoint)
            if not callable(method):
                raise TypeError(f"{endpoint} is not callable")
            raw = method(*call.get("args", []), **params)
            serialized = json_safe(raw)
            raw_path = output / "responses" / f"{index:04d}-{endpoint}.json"
            write_json(raw_path, serialized)
            size = raw_path.stat().st_size
            if size > MAX_OUTPUT_BYTES:
                raw_path.unlink(missing_ok=True)
                raise ValueError(f"serialized response exceeds {MAX_OUTPUT_BYTES} bytes")
            if isinstance(serialized, list):
                row_count = len(serialized)
            elif isinstance(serialized, dict) and serialized.get("__type__") == "dataframe":
                row_count = len(serialized.get("records", []))
            elif isinstance(serialized, dict):
                row_count = len(serialized)
            else:
                row_count = None
            entry.update({
                "success": True, "response_type": type(raw).__name__,
                "row_count": row_count, "file": str(raw_path.relative_to(output)),
                "size_bytes": size, "sha256": sha256(raw_path),
            })
            files.append({
                "path": str(raw_path.relative_to(output)), "size_bytes": size,
                "sha256": entry["sha256"], "request_id": request_id,
            })
        except Exception as exc:
            failed += 1
            entry.update({
                "success": False, "error_type": type(exc).__name__,
                "error": str(exc), "traceback": traceback.format_exc(),
            })
            error_path = output / "errors" / f"{index:04d}-{endpoint}.json"
            write_json(error_path, entry)
            entry["error_file"] = str(error_path.relative_to(output))
        entry["duration_ms"] = round((time.perf_counter() - started) * 1000, 3)
        results.append(entry)
        write_json(output / "collection_summary.json", {
            "package_id": package_id, "total_calls": len(calls),
            "completed_calls": len(results), "failed_calls": failed,
            "requests": results,
        })

    manifest = {
        "package_id": package_id, "source": "tqcenter", "mode": "local_windows",
        "market": "CN", "timezone": "Asia/Shanghai",
        "collected_at": datetime.now().astimezone().isoformat(),
        "plan": "plan.json", "environment_file": "environment.json",
        "total_calls": len(calls), "failed_calls": failed,
        "files": files, "notes": plan.get("notes", []),
    }
    write_json(output / "manifest.json", manifest)
    if args.zip:
        archive = output.parent / f"{package_id}.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(output.rglob("*")):
                if file.is_file():
                    zf.write(file, file.relative_to(output.parent))
        print(json.dumps({
            "package_id": package_id, "directory": str(output),
            "zip": str(archive), "total_calls": len(calls),
            "failed_calls": failed, "manifest": str(output / "manifest.json"),
        }, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({
            "package_id": package_id, "directory": str(output),
            "total_calls": len(calls), "failed_calls": failed,
            "manifest": str(output / "manifest.json"),
        }, ensure_ascii=False, indent=2))
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
