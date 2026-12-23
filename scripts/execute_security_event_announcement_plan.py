"""Execute a bounded CNINFO announcement plan with checkpointed resume."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from ashare_data.security_event_execution import (
    security_event_plan_fingerprint, validate_security_event_checkpoint,
)
from ashare_data.security_event_planning import validate_cninfo_announcement_plan

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--data-root", type=Path, default=ROOT / "data")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--manifest-root", type=Path, default=ROOT / "metadata" / "manifests")
    parser.add_argument("--catalog-path", type=Path, default=ROOT / "metadata" / "catalog.duckdb")
    parser.add_argument("--code-version", default="local")
    args = parser.parse_args()

    plan = validate_cninfo_announcement_plan(
        json.loads(args.plan.read_text(encoding="utf-8-sig"))
    )
    fingerprint = security_event_plan_fingerprint(plan)
    request_ids = [item["request_id"] for item in plan["requests"]]
    args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
    if args.checkpoint.exists():
        if not args.resume:
            raise SystemExit("checkpoint exists; pass --resume or choose a new checkpoint path")
        checkpoint = validate_security_event_checkpoint(
            json.loads(args.checkpoint.read_text(encoding="utf-8")),
            fingerprint=fingerprint, request_ids=request_ids,
        )
    else:
        if args.resume:
            raise SystemExit("--resume requested but checkpoint does not exist")
        checkpoint = {
            "version": 1, "plan_fingerprint": fingerprint,
            "completed_request_ids": [], "failed_request": None,
        }

    completed = set(checkpoint["completed_request_ids"])
    for item in plan["requests"]:
        request_id = item["request_id"]
        if request_id in completed:
            continue
        command = [
            sys.executable, str(ROOT / "scripts" / "collect_security_event_announcements.py"),
            "--security-code", item["security_code"],
            "--start-date", item["start_date"], "--end-date", item["end_date"],
            "--category", item["category"], "--max-rows", str(item["max_rows"]),
            "--run-id", item["run_id"],
            "--data-root", str(args.data_root.resolve()),
            "--raw-root", str(args.raw_root.resolve()),
            "--manifest-root", str(args.manifest_root.resolve()),
            "--catalog-path", str(args.catalog_path.resolve()),
            "--code-version", args.code_version,
        ]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if result.returncode != 0:
            checkpoint["failed_request"] = {
                "request_id": request_id,
                "error": (result.stderr or result.stdout or f"exit code {result.returncode}")[-8000:],
            }
            args.checkpoint.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            print(json.dumps({
                "status": "failed", "request_id": request_id,
                "checkpoint": str(args.checkpoint),
                "error": checkpoint["failed_request"]["error"],
            }, ensure_ascii=False, indent=2))
            return 2
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            checkpoint["failed_request"] = {
                "request_id": request_id,
                "error": f"collector returned invalid JSON: {exc}; stdout={result.stdout[-4000:]}",
            }
            args.checkpoint.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            return 2
        if payload.get("truncated"):
            checkpoint["failed_request"] = {
                "request_id": request_id,
                "error": (
                    f"CNINFO returned {payload.get('returned_count')} of "
                    f"{payload.get('total_count')} announcements. The normalized "
                    "candidate page is preserved, but this request is incomplete; "
                    "create a narrower plan window before continuing."
                ),
                "truncated": True,
                "manifest_id": payload.get("manifest_id"),
            }
            args.checkpoint.write_text(
                json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            print(json.dumps({
                "status": "truncated", "request_id": request_id,
                "checkpoint": str(args.checkpoint),
                "error": checkpoint["failed_request"]["error"],
            }, ensure_ascii=False, indent=2))
            return 3
        checkpoint["completed_request_ids"].append(request_id)
        checkpoint["failed_request"] = None
        completed.add(request_id)
        args.checkpoint.write_text(
            json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        print(json.dumps({
            "status": "request_completed", "request_id": request_id,
            "security_code": item["security_code"], "category": item["category"],
            "total_count": payload.get("total_count"),
            "manifest_id": payload.get("manifest_id"),
        }, ensure_ascii=False))

    summary = {
        "status": "completed", "request_count": len(request_ids),
        "completed_request_count": len(completed),
        "coverage_complete": False,
        "coverage_note": "query plan execution does not prove CNINFO historical completeness",
        "checkpoint": str(args.checkpoint),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
