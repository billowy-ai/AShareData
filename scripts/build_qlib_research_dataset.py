#!/usr/bin/env python3
"""Checkpointed orchestration for the D09 Qlib research-data delivery pipeline.

The prepare phase creates evidence templates and deliberately stops short of
attesting provider coverage. Audit/export phases can be resumed only after a
human has reviewed and completed those templates.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PHASES = ("prepare", "audit", "export", "convert", "readback")
STATE_VERSION = "1.0.0"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def _load_state(path: Path, fingerprint: str) -> dict:
    if not path.exists():
        return {
            "state_version": STATE_VERSION,
            "config_fingerprint": fingerprint,
            "status": "initialized",
            "completed_phases": [],
            "phase_records": {},
        }
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("state_version") != STATE_VERSION:
        raise ValueError("unsupported Qlib pipeline state version")
    if state.get("config_fingerprint") != fingerprint:
        raise ValueError("pipeline inputs changed; use a new run directory instead of resuming")
    if not isinstance(state.get("completed_phases"), list) or not isinstance(state.get("phase_records"), dict):
        raise ValueError("pipeline state is malformed")
    return state


def _run_phase(name: str, command: list[str], *, cwd: Path,
               state: dict, state_path: Path) -> None:
    if name in state["completed_phases"]:
        record = state["phase_records"].get(name, {})
        outputs = record.get("outputs", {})
        for label, item in outputs.items():
            path = Path(item["path"])
            if not path.is_file() or _sha256(path) != item["sha256"]:
                raise ValueError(f"completed phase output changed or missing: {label} ({path})")
        return

    state["status"] = f"running:{name}"
    state["current_phase"] = name
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)
    completed = subprocess.run(command, cwd=cwd, check=False)
    if completed.returncode:
        state["status"] = f"failed:{name}"
        state["last_exit_code"] = completed.returncode
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_state(state_path, state)
        raise SystemExit(completed.returncode)

    outputs = {}
    for candidate in _phase_outputs(name, state):
        path = Path(candidate)
        if path.is_file():
            outputs[path.name] = {"path": str(path.resolve()), "sha256": _sha256(path)}
    state["phase_records"][name] = {
        "command": command,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "outputs": outputs,
    }
    state["completed_phases"].append(name)
    state["status"] = "in_progress"
    state.pop("current_phase", None)
    state.pop("last_exit_code", None)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)


def _phase_outputs(name: str, state: dict) -> list[str]:
    paths = state.get("expected_outputs", {}).get(name, [])
    return paths


def build_commands(args, root: Path) -> tuple[dict, dict]:
    plan = root / "plan" / "qlib_export_plan.json"
    audit_inputs = root / "audit-inputs"
    audits = root / "audits"
    csv_dir = root / "csv"
    bin_dir = root / "bin"
    lifecycle_json = audit_inputs / "security_lifecycle.jsonl"
    lifecycle_evidence = audit_inputs / "lifecycle-source-coverage-evidence.json"
    lifecycle_audit = audits / "lifecycle-coverage.json"
    adjustment_json = audit_inputs / "adjustment_factors.jsonl"
    adjustment_evidence = audit_inputs / "adjustment-source-coverage-evidence.json"
    adjustment_audit = audits / "adjustment-coverage.json"
    export_manifest = csv_dir / "qlib_export_manifest.json"
    conversion_manifest = bin_dir / "asharedata_conversion_manifest.json"
    readback = bin_dir / "qlib_provider_readback.json"

    py = args.python or sys.executable
    common_catalog = ["--catalog-path", str(args.catalog_path), "--data-root", str(args.data_root)]
    commands = {}
    commands["prepare"] = [
        py, "scripts/plan_qlib_export.py",
        "--stock-daily-manifest", args.stock_daily_manifest,
        "--catalog-path", str(args.catalog_path), "--data-root", str(args.data_root),
        "--output", str(plan),
    ]
    if args.start_date:
        commands["prepare"] += ["--start-date", args.start_date]
    if args.end_date:
        commands["prepare"] += ["--end-date", args.end_date]
    if args.allow_conflicts:
        commands["prepare"].append("--allow-conflicts")
    prepare = [
        py, "scripts/prepare_qlib_audit_inputs.py",
        "--csv-manifest", str(plan),
        "--lifecycle-events-manifest", args.lifecycle_events_manifest,
        "--catalog-path", str(args.catalog_path),
        "--schema-registry", str(args.schema_registry),
        "--manifest-root", str(args.manifest_root),
        "--data-root", str(args.data_root),
        "--output-dir", str(audit_inputs),
    ]
    if args.adjustment_manifest:
        prepare += ["--adjustment-manifest", args.adjustment_manifest]
    if args.code_version:
        prepare += ["--code-version", args.code_version]
    commands["prepare"].append("--")
    commands["prepare"].extend(prepare)

    commands["audit"] = [
        py, "scripts/audit_qlib_lifecycle_coverage.py",
        "--csv-manifest", str(plan), "--lifecycle-jsonl", str(lifecycle_json),
        "--source-evidence-json", str(lifecycle_evidence),
        "--catalog-path", str(args.catalog_path),
        "--source-manifest-dataset", "security_lifecycle_intervals",
        "--output", str(lifecycle_audit),
    ]
    if args.price_mode == "qfq":
        if not args.adjustment_manifest:
            raise ValueError("qfq mode requires --adjustment-manifest")
        commands["audit"] += [
            "&&", py, "scripts/audit_qlib_adjustment_coverage.py",
            "--csv-manifest", str(plan), "--factor-jsonl", str(adjustment_json),
            "--source-evidence-json", str(adjustment_evidence),
            "--catalog-path", str(args.catalog_path),
            "--source-manifest-dataset", "adjustment_factors",
            "--output", str(adjustment_audit),
        ]

    commands["export"] = [
        py, "scripts/export_qlib_csv.py",
        "--stock-daily-manifest", args.stock_daily_manifest,
        "--export-plan-json", str(plan),
        "--coverage-audit-json", str(args.coverage_audit_json),
        "--lifecycle-audit-json", str(lifecycle_audit),
        "--price-mode", args.price_mode,
        "--start-date", args.start_date or json.loads(plan.read_text(encoding="utf-8")).get("start_date", ""),
        "--end-date", args.end_date or json.loads(plan.read_text(encoding="utf-8")).get("end_date", ""),
        "--data-root", str(args.data_root), "--catalog-path", str(args.catalog_path),
        "--output-dir", str(csv_dir),
    ]
    if args.code_version:
        commands["export"] += ["--code-version", args.code_version]
    if args.allow_conflicts:
        commands["export"].append("--allow-conflicts")
    if args.price_mode == "qfq":
        commands["export"] += [
            "--adjustment-manifest", args.adjustment_manifest,
            "--adjustment-audit-json", str(adjustment_audit),
            "--factor-coverage-verified",
        ]

    commands["convert"] = [
        py, "scripts/convert_qlib_csv_to_bin.py",
        "--qlib-root", str(args.qlib_root), "--csv-dir", str(csv_dir),
        "--qlib-dir", str(bin_dir), "--python", py,
    ]
    commands["readback"] = [
        py, "scripts/validate_qlib_provider.py",
        "--qlib-dir", str(bin_dir), "--csv-dir", str(csv_dir),
        "--output", str(readback),
    ]
    expected = {
        "prepare": [str(plan), str(lifecycle_json), str(lifecycle_evidence),
                    str(audit_inputs / "security_lifecycle_intervals.parquet")],
        "audit": [str(lifecycle_audit)] + ([str(adjustment_audit)] if args.price_mode == "qfq" else []),
        "export": [str(export_manifest)],
        "convert": [str(conversion_manifest)],
        "readback": [str(readback)],
    }
    return commands, expected


def run_pipeline(args) -> dict:
    root = args.run_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    config = {
        "stock_daily_manifest": args.stock_daily_manifest,
        "lifecycle_events_manifest": args.lifecycle_events_manifest,
        "adjustment_manifest": args.adjustment_manifest,
        "price_mode": args.price_mode,
        "start_date": args.start_date,
        "end_date": args.end_date,
        "allow_conflicts": args.allow_conflicts,
        "coverage_audit_json": str(args.coverage_audit_json.resolve()),
        "catalog_path": str(args.catalog_path.resolve()),
        "data_root": str(args.data_root.resolve()),
        "schema_registry": str(args.schema_registry.resolve()),
        "manifest_root": str(args.manifest_root.resolve()),
        "qlib_root": str(args.qlib_root.resolve()) if args.qlib_root else None,
        "code_version": args.code_version or os.environ.get("ASHAREDATA_CODE_VERSION"),
    }
    fingerprint = hashlib.sha256(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()
    state_path = root / "pipeline-state.json"
    state = _load_state(state_path, fingerprint)
    commands, expected = build_commands(args, root)
    state["expected_outputs"] = expected
    state["input_config"] = config
    _write_state(state_path, state)

    requested = PHASES if args.phase == "all" else (args.phase,)
    # Phases are strictly ordered. A later phase cannot run while a prerequisite
    # has not completed in this run state.
    for name in requested:
        prior = PHASES[:PHASES.index(name)]
        missing = [item for item in prior if item not in state["completed_phases"]]
        if missing:
            raise ValueError(f"cannot run {name}; prerequisite phases are incomplete: {', '.join(missing)}")
        command = commands[name]
        if name == "prepare":
            # Two scripts are run sequentially; do not use shell chaining.
            first = command[:command.index("--")]
            second = command[command.index("--") + 1:]
            _run_phase("prepare-plan", first, cwd=Path.cwd(), state=state, state_path=state_path)
            # prepare is recorded only after both immutable outputs exist.
            if not plan_is_present(root):
                raise RuntimeError("Qlib export plan was not created")
            _run_subcommand(second, cwd=Path.cwd(), phase="prepare-inputs",
                            state=state, state_path=state_path)
            state["completed_phases"].append("prepare")
            state["phase_records"]["prepare"] = {
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "outputs": {Path(p).name: {"path": str(Path(p).resolve()), "sha256": _sha256(Path(p))}
                            for p in expected["prepare"] if Path(p).is_file()},
            }
            state["status"] = "in_progress"
            _write_state(state_path, state)
        elif name == "audit":
            if args.price_mode == "qfq":
                # Execute the two audit programs separately to preserve clear failure attribution.
                _run_subcommand(command[:command.index("&&")], cwd=Path.cwd(),
                                phase="audit-lifecycle", state=state, state_path=state_path)
                _run_subcommand(command[command.index("&&") + 1:], cwd=Path.cwd(),
                                phase="audit-adjustment", state=state, state_path=state_path)
            else:
                _run_phase(name, command, cwd=Path.cwd(), state=state, state_path=state_path)
            state["completed_phases"].append(name)
            state["phase_records"][name] = {
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "outputs": {Path(p).name: {"path": str(Path(p).resolve()), "sha256": _sha256(Path(p))}
                            for p in expected[name] if Path(p).is_file()},
            }
            _write_state(state_path, state)
        else:
            _run_phase(name, command, cwd=Path.cwd(), state=state, state_path=state_path)

    if all(item in state["completed_phases"] for item in PHASES):
        state["status"] = "completed"
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)
    return state


def plan_is_present(root: Path) -> bool:
    return (root / "plan" / "qlib_export_plan.json").is_file()


def _run_subcommand(command, *, cwd, phase, state, state_path):
    state["status"] = f"running:{phase}"
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)
    result = subprocess.run(command, cwd=cwd, check=False)
    if result.returncode:
        state["status"] = f"failed:{phase}"
        state["last_exit_code"] = result.returncode
        _write_state(state_path, state)
        raise SystemExit(result.returncode)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=(*PHASES, "all"), default="all")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--stock-daily-manifest", required=True)
    parser.add_argument("--lifecycle-events-manifest", required=True)
    parser.add_argument("--adjustment-manifest")
    parser.add_argument("--price-mode", choices=("raw", "qfq"), default="raw")
    parser.add_argument("--coverage-audit-json", type=Path, required=True)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--allow-conflicts", action="store_true")
    parser.add_argument("--catalog-path", type=Path, default=Path("metadata/catalog.duckdb"))
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--schema-registry", type=Path, default=Path("configs/schemas/registry.yaml"))
    parser.add_argument("--manifest-root", type=Path, default=Path("metadata/manifests"))
    parser.add_argument("--qlib-root", type=Path)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--code-version")
    args = parser.parse_args()
    if args.price_mode == "qfq" and not args.adjustment_manifest:
        parser.error("qfq mode requires --adjustment-manifest")
    if args.phase in {"convert", "readback", "all"} and not args.qlib_root:
        parser.error("--qlib-root is required for convert/readback/all phases")
    if not args.coverage_audit_json.is_file() and args.phase in {"export", "all"}:
        parser.error("--coverage-audit-json must exist before export")
    state = run_pipeline(args)
    print(json.dumps(state, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
