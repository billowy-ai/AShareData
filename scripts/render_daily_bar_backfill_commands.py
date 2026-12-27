"""Render reviewed Windows PowerShell commands for an approved daily-bar backfill plan.

This creates commands only. It never launches a provider or executes collection.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

try:
    from scripts.audit_daily_bar_backfill import _validate_plan
except ModuleNotFoundError:
    from audit_daily_bar_backfill import _validate_plan


def _ps(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_daily_bar_backfill_commands(
    plan_path: Path,
    *,
    python_executable: str = "python",
    collector_script: str = "scripts/collect_daily_bars.py",
) -> dict[str, Any]:
    raw = plan_path.read_bytes()
    plan = json.loads(raw.decode("utf-8"))
    domain, _ = _validate_plan(plan)
    if domain != "stock":
        raise ValueError("daily stock collector can execute stock-domain plans only")
    if not plan["tasks"]:
        return {
            "render_version": "1.0.0",
            "plan_sha256": hashlib.sha256(raw).hexdigest(),
            "status": "no_commands_required",
            "command_count": 0,
            "commands": [],
            "execution": {"performed": False},
        }

    commands = []
    plan_hash = hashlib.sha256(raw).hexdigest()[:10]
    for task in plan["tasks"]:
        code = task["security_code"]
        for index, date_range in enumerate(task["date_ranges"]):
            start, end = date_range["start_date"], date_range["end_date"]
            identity = f"{plan_hash}|{code}|{start}|{end}"
            run_id = "bf-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            base = [
                python_executable, collector_script,
                "--security-codes", code,
                "--start-date", start,
                "--end-date", end,
                "--run-id", run_id,
                "--source",
            ]
            commands.append({
                "security_code": code,
                "start_date": start,
                "end_date": end,
                "run_id": run_id,
                "preferred_source": task["preferred_source"],
                "fallback_sources": task["fallback_sources"],
                "preferred_command": base + [task["preferred_source"]],
                "fallback_commands": [
                    base + [source] for source in task["fallback_sources"]
                ],
                "exact_missing_dates": task["missing_dates"],
                "note": "Run preferred source first; use a fallback only after reviewing its failure and coverage semantics.",
            })
    return {
        "render_version": "1.0.0",
        "plan_sha256": hashlib.sha256(raw).hexdigest(),
        "status": "review_required",
        "command_count": len(commands),
        "commands": commands,
        "execution": {
            "performed": False,
            "requires_human_review": True,
            "note": "Commands are rendered for manual execution on the Windows machine with TQCenter installed.",
        },
    }


def _powershell(payload: dict[str, Any], *, python_executable: str, collector_script: str) -> str:
    lines = [
        "# Generated from a SHA-256-pinned backfill plan. Review before execution.",
        "$ErrorActionPreference = 'Stop'",
        "",
    ]
    for item in payload["commands"]:
        lines.append(f"# {item['security_code']} {item['start_date']} .. {item['end_date']}")
        args = item["preferred_command"]
        lines.append("& " + " ".join(_ps(value) for value in args))
        lines.append("if ($LASTEXITCODE -ne 0) { throw 'Preferred source collection failed; inspect its checkpoint and evidence before fallback.' }")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--powershell-output", type=Path, required=True)
    parser.add_argument("--python", default="python")
    parser.add_argument("--collector-script", default="scripts/collect_daily_bars.py")
    args = parser.parse_args()
    try:
        result = render_daily_bar_backfill_commands(
            args.plan, python_executable=args.python, collector_script=args.collector_script
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.powershell_output.parent.mkdir(parents=True, exist_ok=True)
    args.powershell_output.write_text(
        _powershell(result, python_executable=args.python, collector_script=args.collector_script) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
