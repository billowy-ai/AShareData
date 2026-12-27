"""Run financial fact collection in deterministic, resumable security batches."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from ashare_data.financial_batch import (
    chunk_security_codes, normalize_security_codes, request_fingerprint,
    stable_batch_run_id, validate_financial_batch_checkpoint,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = {
    "tqcenter": "collect_tqcenter_financial_facts.py",
    "akshare": "collect_akshare_financial_facts.py",
    "baostock": "collect_baostock_financial_facts.py",
}


def _read_codes(path: Path) -> tuple[str, ...]:
    values = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            values.extend(part.strip() for part in line.split(",") if part.strip())
    return normalize_security_codes(values)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=tuple(SCRIPTS), required=True)
    parser.add_argument("--security-codes-file", type=Path, required=True)
    parser.add_argument("--fields", required=True)
    parser.add_argument("--field-map", type=Path, required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--run-id-prefix", required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--statement", choices=("balance", "income", "cashflow"))
    parser.add_argument("--statement-method", choices=(
        "query_profit_data", "query_operation_data", "query_growth_data",
        "query_balance_data", "query_cash_flow_data", "query_dupont_data",
    ))
    parser.add_argument("--report-type", choices=("announce_time", "tag_time"), default="announce_time")
    parser.add_argument("--tqcenter-callable")
    parser.add_argument("--tqcenter-initialize-path", type=Path, default=ROOT / "scripts" / "collect_tqcenter_financial_facts.py")
    parser.add_argument("--max-rows-per-security", type=int, default=10000)
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default="local")
    args = parser.parse_args()

    if args.source == "akshare" and not args.statement:
        parser.error("--statement is required for AKShare")
    if args.source == "baostock" and not args.statement_method:
        parser.error("--statement-method is required for BaoStock")
    if args.source == "tqcenter" and (args.statement or args.statement_method):
        parser.error("statement options are not used by TQCenter")
    codes = _read_codes(args.security_codes_file)
    default_batch_size = 10 if args.source == "tqcenter" else 50
    batch_size = default_batch_size if args.batch_size is None else args.batch_size
    if args.source == "tqcenter" and batch_size > 10:
        parser.error("TQCenter supports at most 10 securities per request")
    if args.max_rows_per_security < 1:
        parser.error("--max-rows-per-security must be positive")
    fields = tuple(dict.fromkeys(item.strip() for item in args.fields.split(",") if item.strip()))
    if not fields:
        parser.error("--fields must not be empty")
    batches = chunk_security_codes(codes, batch_size)
    fingerprint = request_fingerprint({
        "source": args.source, "security_codes": list(codes), "fields": list(fields),
        "field_map_sha256": _sha256(args.field_map),
        "start_date": args.start_date, "end_date": args.end_date,
        "statement": args.statement, "statement_method": args.statement_method,
        "report_type": args.report_type, "batch_size": batch_size,
        "max_rows_per_security": args.max_rows_per_security,
        "code_version": args.code_version,
        "tqcenter_callable": args.tqcenter_callable,
        "tqcenter_initialize_path": str(args.tqcenter_initialize_path.resolve()),
        "data_root": str(args.data_root.resolve()),
        "raw_root": str(args.raw_root.resolve()),
        "manifest_root": str(args.manifest_root.resolve()),
        "catalog_path": str(args.catalog_path.resolve()),
    })
    args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
    if args.checkpoint.exists():
        if not args.resume:
            raise SystemExit("checkpoint exists; pass --resume or choose a new checkpoint path")
        checkpoint = json.loads(args.checkpoint.read_text(encoding="utf-8"))
        validate_financial_batch_checkpoint(
            checkpoint, fingerprint=fingerprint, universe=codes,
        )
    else:
        if args.resume:
            raise SystemExit("--resume requested but checkpoint does not exist")
        checkpoint = {
            "version": 1, "request_fingerprint": fingerprint,
            "source": args.source, "batch_size": batch_size,
            "completed_batches": [], "completed_security_codes": [],
            "failed_batch": None,
        }

    completed = set(checkpoint["completed_security_codes"])
    for batch in batches:
        if set(batch).issubset(completed):
            continue
        if completed.intersection(batch):
            raise SystemExit("checkpoint contains a partially completed deterministic batch")
        batch_id = request_fingerprint({"request": fingerprint, "security_codes": list(batch)})[:16]
        run_id = stable_batch_run_id(args.run_id_prefix, fingerprint, batch)
        command = [
            sys.executable, str(ROOT / "scripts" / SCRIPTS[args.source]),
            "--security-codes", ",".join(batch), "--fields", ",".join(fields),
            "--field-map", str(args.field_map.resolve()),
            "--start-date", args.start_date, "--end-date", args.end_date,
            "--run-id", run_id, "--max-rows-per-security", str(args.max_rows_per_security),
            "--data-root", str(args.data_root.resolve()),
            "--raw-root", str(args.raw_root.resolve()),
            "--manifest-root", str(args.manifest_root.resolve()),
            "--catalog-path", str(args.catalog_path.resolve()),
            "--code-version", args.code_version,
        ]
        if args.source == "tqcenter":
            command += ["--report-type", args.report_type,
                        "--tqcenter-initialize-path", str(args.tqcenter_initialize_path.resolve())]
            if args.tqcenter_callable:
                command += ["--tqcenter-callable", args.tqcenter_callable]
        elif args.source == "akshare":
            command += ["--statement", args.statement]
        else:
            command += ["--statement-method", args.statement_method]

        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if result.returncode != 0:
            checkpoint["failed_batch"] = {
                "batch_id": batch_id, "security_codes": list(batch),
                "error": (result.stderr or result.stdout or f"exit code {result.returncode}")[-8000:],
                "exit_code": result.returncode,
            }
            args.checkpoint.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            print(json.dumps({
                "status": "failed", "failed_batch": batch_id,
                "security_codes": list(batch), "checkpoint": str(args.checkpoint),
                "error": checkpoint["failed_batch"]["error"],
            }, ensure_ascii=False, indent=2))
            return 2
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            checkpoint["failed_batch"] = {
                "batch_id": batch_id, "security_codes": list(batch),
                "error": f"child CLI returned invalid JSON: {exc}; stdout={result.stdout[-4000:]}",
                "exit_code": result.returncode,
            }
            args.checkpoint.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            return 2
        if payload.get("status") not in {"completed", "no_source_rows"}:
            checkpoint["failed_batch"] = {
                "batch_id": batch_id, "security_codes": list(batch),
                "error": f"unexpected child status: {payload.get('status')!r}",
                "exit_code": result.returncode,
            }
            args.checkpoint.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            return 2
        checkpoint["completed_batches"].append({
            "batch_id": batch_id, "security_codes": list(batch), "result": payload,
        })
        completed.update(batch)
        checkpoint["completed_security_codes"] = sorted(completed)
        checkpoint["failed_batch"] = None
        args.checkpoint.write_text(
            json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        print(json.dumps({
            "status": "batch_completed", "batch_id": batch_id,
            "security_codes": list(batch), "child_result": payload,
        }, ensure_ascii=False))

    summary = {
        "status": "completed", "source": args.source,
        "security_count": len(codes), "batch_count": len(batches),
        "completed_batch_count": len(checkpoint["completed_batches"]),
        "completed_security_count": len(completed),
        "checkpoint": str(args.checkpoint), "request_fingerprint": fingerprint,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
