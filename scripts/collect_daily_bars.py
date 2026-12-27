"""Local full-scope daily-bars collection with recoverable RAW/NORMALIZED batches.

This is a local production entry point, not a CI smoke. It bounds memory by
publishing deterministic security batches and isolates failed securities.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from ashare_data.calendar import optional_date
from ashare_data.collection.daily_bars import (
    akshare_collector,
    baostock_collector,
    fetch_akshare_daily_bars,
    fetch_baostock_daily_bars,
    fetch_tqcenter_daily_bars,
    raw_akshare_collector,
    raw_baostock_collector,
    raw_tqcenter_collector,
)
from ashare_data.collection.engine import CollectionEngine
from ashare_data.collection.protocol import CollectionRequest, CollectorRegistry
from ashare_data.dataset_pipeline import build_dataset_table, publish_dataset
from ashare_data.market_data import normalize_stock_daily
from ashare_data.metadata import MetadataCatalog, read_manifest
from ashare_data.quality.validator import QualityValidator, write_quality_report

ROOT = Path(__file__).resolve().parents[1]


def _load_callable(spec: str) -> Callable[..., Any]:
    if ":" not in spec:
        raise ValueError("callable must use module.path:attribute format")
    module_name, attribute = spec.split(":", 1)
    if not module_name or not attribute:
        raise ValueError("callable must use module.path:attribute format")
    value: Any = importlib.import_module(module_name)
    for part in attribute.split("."):
        value = getattr(value, part)
    if not callable(value):
        raise TypeError(f"{spec} is not callable")
    return value


def _parse_columns(value: str) -> Mapping[str, str]:
    parsed = json.loads(value)
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("tqcenter-columns must be a non-empty JSON object")
    if any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in parsed.items()):
        raise ValueError("tqcenter-columns must map non-empty strings to strings")
    required = {"trade_date", "open", "high", "low", "close", "volume", "turnover"}
    if not required.issubset(parsed):
        raise ValueError(f"tqcenter-columns missing keys: {sorted(required - set(parsed))}")
    return parsed


def _source_config(args):
    if args.source == "baostock":
        return (
            raw_baostock_collector(),
            {"trade_date": "date", "open": "open", "high": "high", "low": "low",
             "close": "close", "volume": "volume", "turnover": "amount"},
            "share", "CNY",
        )
    if args.source == "akshare":
        return (
            raw_akshare_collector(),
            {"trade_date": "日期", "open": "开盘", "high": "最高", "low": "最低",
             "close": "收盘", "volume": "成交量", "turnover": "成交额"},
            "lot", "CNY",
        )
    if args.tqcenter_callable and (not args.tqcenter_volume_unit or not args.tqcenter_turnover_unit):
        raise ValueError("TQCenter requires explicit volume and turnover units confirmed for the installed client")
    if args.tqcenter_callable:
        if not args.tqcenter_columns:
            raise ValueError("custom TQCenter callable requires --tqcenter-columns JSON mapping")
        columns = _parse_columns(args.tqcenter_columns)
        fetch_one = _load_callable(args.tqcenter_callable)
        provider = raw_tqcenter_collector(fetch_one, date_column=columns["trade_date"])
    else:
        columns = {
            "trade_date": "trade_date", "open": "open", "high": "high",
            "low": "low", "close": "close", "volume": "volume",
            "turnover": "turnover",
        }
        fetch_one = lambda code, start, end: fetch_tqcenter_daily_bars(
            code, start, end, initialize_path=args.tqcenter_initialize_path,
        )
        provider = raw_tqcenter_collector(fetch_one, date_column="trade_date")
    return provider, columns, args.tqcenter_volume_unit or "share", args.tqcenter_turnover_unit or "10k_CNY"


def _parse_security_codes(inline: str | None, file_path: str | None) -> tuple[str, ...]:
    """Load a deterministic security universe from CLI text or a UTF-8 file.

    Files accept one code per line or comma-separated codes; blank lines and
    trailing # comments are ignored. Duplicate codes are rejected rather than
    silently causing duplicate provider calls or duplicate daily bars.
    """
    if bool(inline) == bool(file_path):
        raise ValueError("provide exactly one of --security-codes or --security-codes-file")
    if file_path:
        content = Path(file_path).read_text(encoding="utf-8-sig")
        tokens = []
        for line in content.splitlines():
            tokens.extend(line.split("#", 1)[0].replace(",", " ").split())
    else:
        tokens = [item.strip() for item in inline.split(",") if item.strip()]
    codes = tuple(item.strip().upper() for item in tokens if item.strip())
    if not codes:
        raise ValueError("security-code input contains no securities")
    if len(codes) != len(set(codes)):
        raise ValueError("security-code input contains duplicate securities")
    return codes



def _batches(values: tuple[str, ...], size: int) -> tuple[tuple[str, ...], ...]:
    if size < 1:
        raise ValueError("batch-size must be positive")
    return tuple(values[index:index + size] for index in range(0, len(values), size))


def _checkpoint_fingerprint(*, source: str, codes: tuple[str, ...], start: date,
                            end: date, columns: Mapping[str, str], volume_unit: str,
                            turnover_unit: str, code_version: str,
                            provider_identity: str = "native", max_rows: int | None = None) -> str:
    payload = {
        "source": source, "codes": list(codes), "start_date": start.isoformat(),
        "end_date": end.isoformat(), "columns": dict(columns),
        "volume_unit": volume_unit, "turnover_unit": turnover_unit,
        "code_version": code_version, "provider_identity": provider_identity,
        "max_rows": max_rows, "adjustment": "none",
    }
    return __import__("hashlib").sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _write_checkpoint(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    encoded = json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2)
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _load_checkpoint(path: Path, *, resume: bool, fingerprint: str,
                     codes: tuple[str, ...]) -> dict[str, Any]:
    if path.exists():
        if not resume:
            raise ValueError(f"checkpoint already exists; pass --resume to continue: {path}")
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("fingerprint") != fingerprint or state.get("security_codes") != list(codes):
            raise ValueError("checkpoint does not match this source/universe/date/unit request")
        if state.get("version") != 1:
            raise ValueError("checkpoint has an unsupported version")
        completed_codes = state.get("completed_codes")
        failed_codes = state.get("failed_codes")
        published_batches = state.get("published_batches")
        attempts = state.get("attempts")
        if (
            not isinstance(completed_codes, list)
            or any(not isinstance(code, str) for code in completed_codes)
            or len(completed_codes) != len(set(completed_codes))
            or not isinstance(failed_codes, dict)
            or not isinstance(published_batches, list)
            or not isinstance(attempts, list)
        ):
            raise ValueError("checkpoint has an invalid state structure")
        allowed = set(codes)
        completed_set = set(completed_codes)
        failed_set = set(failed_codes)
        if not completed_set.issubset(allowed) or not failed_set.issubset(allowed):
            raise ValueError("checkpoint contains securities outside the requested universe")
        if completed_set & failed_set:
            raise ValueError("checkpoint marks a security both completed and failed")
        for code, failure in failed_codes.items():
            if not isinstance(failure, dict) or not isinstance(failure.get("error_type"), str) or not isinstance(failure.get("error"), str):
                raise ValueError(f"checkpoint has an invalid failure record for {code}")
        published_codes = []
        for batch in published_batches:
            if (
                not isinstance(batch, dict)
                or not isinstance(batch.get("run_id"), str)
                or not isinstance(batch.get("security_codes"), list)
                or not batch["security_codes"]
                or any(not isinstance(code, str) for code in batch["security_codes"])
                or not isinstance(batch.get("quality_passed"), bool)
            ):
                raise ValueError("checkpoint has an invalid published batch record")
            published_codes.extend(batch["security_codes"])
        if len(published_codes) != len(set(published_codes)):
            raise ValueError("checkpoint contains duplicate published securities")
        if not set(published_codes).issubset(allowed) or set(published_codes) != completed_set:
            raise ValueError("checkpoint published batches do not match completed securities")
        if any(not isinstance(item, dict) for item in attempts):
            raise ValueError("checkpoint has invalid attempt records")
        return state
    if resume:
        raise ValueError(f"--resume requested but checkpoint does not exist: {path}")
    return {
        "version": 1, "fingerprint": fingerprint, "security_codes": list(codes),
        "completed_codes": [], "failed_codes": {}, "published_batches": [],
        "attempts": [],
    }


def _batch_run_id(base: str, codes: tuple[str, ...]) -> str:
    identity = f"{base}|{','.join(codes)}"
    digest = __import__("hashlib").sha256(identity.encode("utf-8")).hexdigest()[:10]
    return f"{base[:68]}-{digest}"

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect unadjusted daily bars locally; publish RAW and NORMALIZED Parquet."
    )
    parser.add_argument("--source", choices=("baostock", "akshare", "tqcenter"), default="tqcenter")
    parser.add_argument("--security-codes", help="Comma-separated CODE.SH/CODE.SZ/CODE.BJ")
    parser.add_argument("--security-codes-file", help="UTF-8 file: one code per line or comma-separated; # comments supported")
    parser.add_argument("--start-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Inclusive YYYY-MM-DD")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--manifest-root", default="manifests")
    parser.add_argument("--catalog-path", default="catalog.duckdb")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", "local"))
    parser.add_argument("--max-rows", type=int, default=None,
                        help="Optional normalized-row safety cap applied per published batch")
    parser.add_argument("--batch-size", type=int, default=50,
                        help="Maximum securities per RAW/NORMALIZED batch; failed batches are split automatically")
    parser.add_argument("--checkpoint-path",
                        help="Resume checkpoint JSON path (defaults under data/checkpoints)")
    parser.add_argument("--resume", action="store_true",
                        help="Resume from an existing, request-matched checkpoint; failed securities are retried")
    parser.add_argument("--tqcenter-callable",
                        help="Optional custom module.path:callable; native Windows client is used by default")
    parser.add_argument("--tqcenter-initialize-path", default=str(Path(__file__).resolve()))
    parser.add_argument("--tqcenter-columns",
                        help='Required only with a custom callable; JSON map of provider columns')
    parser.add_argument("--tqcenter-volume-unit", choices=("share", "lot"),
                        help="Native TQCenter defaults to share; required for a custom callable")
    parser.add_argument("--tqcenter-turnover-unit", choices=("CNY", "10k_CNY"),
                        help="Native TQCenter defaults to 10k_CNY; required for a custom callable")
    args = parser.parse_args()

    try:
        codes = _parse_security_codes(args.security_codes, args.security_codes_file)
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    if start > end:
        raise SystemExit("--start-date cannot be later than --end-date")
    if args.max_rows is not None and args.max_rows < 1:
        raise SystemExit("--max-rows must be positive")

    if args.batch_size < 1:
        raise SystemExit("--batch-size must be positive")
    collector, columns, volume_unit, turnover_unit = _source_config(args)
    provider_identity = args.tqcenter_callable or "native-tqcenter"
    request_parameters = {
        "adjustment": "none", "collection_mode": "local",
        "provider_identity": provider_identity,
        "provider_initialize_path": args.tqcenter_initialize_path if args.source == "tqcenter" else None,
        "column_mapping": dict(columns),
        "volume_unit": volume_unit, "turnover_unit": turnover_unit,
        "max_rows": args.max_rows,
    }
    registry = CollectorRegistry()
    registry.register(collector)

    data_root = Path(args.data_root).resolve()
    manifest_root = Path(args.manifest_root).resolve()
    catalog_path = Path(args.catalog_path).resolve()
    raw_root = data_root / "raw"
    fingerprint = _checkpoint_fingerprint(
        source=args.source, codes=codes, start=start, end=end, columns=columns,
        volume_unit=volume_unit, turnover_unit=turnover_unit,
        code_version=args.code_version,
        provider_identity=provider_identity,
        max_rows=args.max_rows,
    )
    checkpoint_path = (
        Path(args.checkpoint_path).resolve() if args.checkpoint_path else
        data_root / "checkpoints" / "stock_daily" / args.source / f"{args.run_id}.json"
    )
    try:
        checkpoint = _load_checkpoint(
            checkpoint_path, resume=args.resume, fingerprint=fingerprint, codes=codes,
        )
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc

    completed = set(checkpoint["completed_codes"])
    if not completed.issubset(set(codes)):
        raise SystemExit("checkpoint contains securities outside the requested universe")
    total_raw_rows = 0
    total_normalized_rows = 0
    published = []
    failed = dict(checkpoint["failed_codes"])

    with MetadataCatalog(catalog_path) as catalog:
        engine = CollectionEngine(
            registry_path=ROOT / "configs/sources/registry.yaml",
            raw_root=raw_root,
            manifest_root=manifest_root,
            catalog=catalog,
            collectors=registry,
            code_version=args.code_version,
        )
        def collect_and_publish(batch_codes: tuple[str, ...]) -> None:
            nonlocal total_raw_rows, total_normalized_rows
            pending = tuple(code for code in batch_codes if code not in completed)
            if not pending:
                return
            batch_run_id = _batch_run_id(args.run_id, pending)
            normalized_target = (
                data_root / "normalized" / "market" / "stock_daily"
                / args.source / f"{batch_run_id}.parquet"
            )
            request = CollectionRequest(
                source_id=args.source,
                dataset_name="stock_daily",
                run_id=batch_run_id,
                start_date=start,
                end_date=end,
                security_codes=pending,
                parameters={**request_parameters, "batch_size": len(pending)},
            )
            try:
                raw_result = engine.run(request)
                # Use the immutable RAW manifest timestamp so a resumed
                # process rebuilds byte-for-byte equivalent normalized rows.
                batch_collected_at = read_manifest(raw_result.manifest_path).collected_at
                raw_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
                with raw_result.raw_file.open("r", encoding="utf-8") as stream:
                    for line in stream:
                        if line.strip():
                            record = json.loads(line)
                            raw_by_code[record["security_code"]].append(record)
                missing = [code for code in pending if not raw_by_code.get(code)]
                if missing:
                    raise ValueError(f"RAW collection has no rows for securities: {missing}")
                normalized = []
                for code in pending:
                    normalized.extend(normalize_stock_daily(
                        raw_by_code[code], security=code, source=args.source,
                        collected_at=batch_collected_at, start_date=start, end_date=end,
                        columns=columns, volume_unit=volume_unit,
                        turnover_unit=turnover_unit, adjustment="none",
                    ))
                if not normalized:
                    raise ValueError("batch produced no normalized daily bars")

                validator = QualityValidator(
                    ROOT / "configs/schemas/registry.yaml",
                    ROOT / "configs/quality/rules.yaml",
                )
                table, report = build_dataset_table(
                    normalized, dataset_name="stock_daily",
                    registry_path=ROOT / "configs/schemas/registry.yaml",
                    validator=validator, run_id=batch_run_id,
                    max_rows=args.max_rows, expected_start_date=start,
                    expected_end_date=end,
                )
                if not report.passed:
                    # Failed quality results are evidence too. Preserve the
                    # immutable report before the batch is isolated/retried.
                    write_quality_report(report, data_root / "quality_reports")
                relative_path = Path("normalized/market/stock_daily") / args.source / f"{batch_run_id}.parquet"
                manifest, manifest_path = publish_dataset(
                    table, dataset_name="stock_daily", path=data_root / relative_path,
                    data_root=data_root, manifest_root=manifest_root, catalog=catalog,
                    source_id=args.source, run_id=batch_run_id, dataset_version="1.0.0",
                    schema_registry_path=ROOT / "configs/schemas/registry.yaml",
                    code_version=args.code_version, quality_report=report,
                    parent_manifest_ids=(raw_result.manifest_id,),
                    min_date=min(row["trade_date"] for row in normalized),
                    max_date=max(row["trade_date"] for row in normalized),
                    parameters={
                        **request_parameters, "security_codes": list(pending),
                        "security_code_count": len(pending),
                        "requested_start_date": start.isoformat(),
                        "requested_end_date": end.isoformat(),
                        "raw_manifest_id": raw_result.manifest_id,
                        "max_rows": args.max_rows,
                        "batch_run_id": batch_run_id,
                    },
                )
                registered = catalog.list_manifests("stock_daily")
                if not any(item["manifest_id"] == manifest.manifest_id for item in registered):
                    raise RuntimeError("published stock_daily manifest was not registered in DuckDB")
                completed.update(pending)
                for code in pending:
                    failed.pop(code, None)
                checkpoint["completed_codes"] = sorted(completed)
                checkpoint["failed_codes"] = failed
                checkpoint["published_batches"].append({
                    "run_id": batch_run_id, "security_codes": list(pending),
                    "raw_manifest_id": raw_result.manifest_id,
                    "normalized_manifest_id": manifest.manifest_id,
                    "normalized_manifest_path": str(manifest_path),
                    "normalized_data_path": str(normalized_target),
                    "raw_row_count": raw_result.row_count,
                    "normalized_row_count": table.num_rows,
                    "quality_passed": report.passed,
                })
                checkpoint["attempts"].append({
                    "run_id": batch_run_id, "security_codes": list(pending), "status": "published",
                })
                _write_checkpoint(checkpoint_path, checkpoint)
                total_raw_rows += raw_result.row_count
                total_normalized_rows += table.num_rows
                published.append(manifest.manifest_id)
            except Exception as exc:
                checkpoint["attempts"].append({
                    "run_id": batch_run_id, "security_codes": list(pending),
                    "status": "failed", "error_type": type(exc).__name__,
                    "error": str(exc),
                })
                if normalized_target.exists():
                    # Once a normalized artifact exists, this is a publication
                    # recovery problem, not a provider batch-isolation problem.
                    # Keep the original batch identity intact for --resume.
                    for code in pending:
                        failed[code] = {
                            "error_type": type(exc).__name__,
                            "error": str(exc),
                            "stage": "publication_recovery",
                        }
                    checkpoint["failed_codes"] = failed
                    checkpoint["completed_codes"] = sorted(completed)
                    checkpoint["attempts"][-1]["status"] = "publication_incomplete"
                    _write_checkpoint(checkpoint_path, checkpoint)
                    return
                if len(pending) > 1:
                    midpoint = len(pending) // 2
                    _write_checkpoint(checkpoint_path, checkpoint)
                    collect_and_publish(pending[:midpoint])
                    collect_and_publish(pending[midpoint:])
                    return
                code = pending[0]
                failed[code] = {"error_type": type(exc).__name__, "error": str(exc)}
                checkpoint["failed_codes"] = failed
                checkpoint["completed_codes"] = sorted(completed)
                _write_checkpoint(checkpoint_path, checkpoint)

        for batch in _batches(codes, args.batch_size):
            collect_and_publish(batch)

    quality_failed_batch_count = sum(
        1 for item in checkpoint["published_batches"] if not item.get("quality_passed", False)
    )
    # Aggregate row counts from the durable checkpoint, not only this
    # process invocation. A resumed run may publish earlier batches in a
    # previous process; omitting them would make the final summary incomplete.
    raw_row_count = sum(
        int(item.get("raw_row_count", 0)) for item in checkpoint["published_batches"]
    )
    normalized_row_count = sum(
        int(item.get("normalized_row_count", 0)) for item in checkpoint["published_batches"]
    )
    published_batches = checkpoint["published_batches"]
    normalized_manifest_ids = [
        item["normalized_manifest_id"] for item in published_batches
        if isinstance(item.get("normalized_manifest_id"), str)
    ]
    normalized_manifest_paths = [
        item["normalized_manifest_path"] for item in published_batches
        if isinstance(item.get("normalized_manifest_path"), str)
    ]
    normalized_data_paths = [
        item.get("normalized_data_path") or str(
            data_root / "normalized" / "market" / "stock_daily"
            / args.source / f"{item['run_id']}.parquet"
        )
        for item in published_batches
    ]
    summary = {
        "source": args.source, "security_count": len(codes),
        "completed_security_count": len(completed),
        "failed_security_count": len(failed),
        "failed_securities": failed,
        # True only when every requested security was collected and every
        # published batch passed validation; partial runs are not a pass.
        "quality_passed": not failed and len(completed) == len(codes) and quality_failed_batch_count == 0,
        "quality_failed_batch_count": quality_failed_batch_count,
        "raw_row_count": raw_row_count,
        "normalized_row_count": normalized_row_count,
        "raw_row_count_this_invocation": total_raw_rows,
        "normalized_row_count_this_invocation": total_normalized_rows,
        "published_manifest_ids_this_invocation": published,
        # Durable publication references include batches completed by earlier
        # invocations, so callers can consume every output after --resume.
        "normalized_manifest_ids": normalized_manifest_ids,
        "normalized_manifest_paths": normalized_manifest_paths,
        "normalized_data_paths": normalized_data_paths,
        # Preserve the legacy singular fields for the common one-batch case.
        # Multi-batch runs must use the plural fields to avoid implying that
        # the entire universe lives in one Parquet file or manifest.
        **({
            "normalized_manifest_id": normalized_manifest_ids[0],
            "normalized_manifest_path": normalized_manifest_paths[0],
        } if len(normalized_manifest_ids) == 1 and len(normalized_manifest_paths) == 1 else {}),
        **({
            "normalized_data_path": normalized_data_paths[0],
        } if len(normalized_data_paths) == 1 else {}),
        "checkpoint_path": str(checkpoint_path),
        "resume_enabled": args.resume,
        "adjustment": "none",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if failed:
        raise SystemExit(f"{len(failed)} securities failed; rerun with --resume after reviewing failures")
    if summary["quality_failed_batch_count"]:
        raise SystemExit("one or more batches were published with failed quality validation; inspect their reports")



if __name__ == "__main__":
    main()
