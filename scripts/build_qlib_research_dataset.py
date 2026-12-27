#!/usr/bin/env python3
"""Checkpointed orchestration for the D09 Qlib research-data delivery pipeline.

Provider coverage evidence is never auto-attested. The prepare phase creates
reviewable templates; audit/export phases require the user to verify them.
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_no_symlink_components(path: Path) -> None:
    """Keep the original evidence path visible for later integrity checks."""
    absolute = Path(os.path.abspath(path))
    for candidate in (absolute, *absolute.parents):
        if candidate.is_symlink():
            raise ValueError(f"symlink path component is not allowed: {candidate}")


def _write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def _load_state(path: Path, fingerprint: str) -> dict:
    if not path.exists():
        return {
            "state_version": "1.0.0",
            "config_fingerprint": fingerprint,
            "status": "initialized",
            "completed_phases": [],
            "phase_records": {},
        }
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("state_version") != "1.0.0":
        raise ValueError("unsupported Qlib pipeline state version")
    if state.get("config_fingerprint") != fingerprint:
        raise ValueError("pipeline inputs changed; use a new run directory instead of resuming")
    if not isinstance(state.get("completed_phases"), list) or not isinstance(state.get("phase_records"), dict):
        raise ValueError("pipeline state is malformed")
    return state


def _verify_record(record: dict) -> None:
    for label, item in record.get("outputs", {}).items():
        path = Path(item["path"])
        if not path.is_file() or _sha256(path) != item["sha256"]:
            raise ValueError(f"completed phase output changed or missing: {label} ({path})")


def _ensure_phase_outputs_absent(name: str, outputs: list[Path]) -> None:
    """Fail closed when an incomplete phase left files in its output location."""
    for path in outputs:
        _assert_no_symlink_components(path)
        if path.exists() or path.is_symlink():
            raise ValueError(
                f"incomplete phase {name} has a pre-existing output: {path}; "
                "inspect the partial run and use a new run directory"
            )
    if name in {"export", "convert"} and outputs:
        output_dir = outputs[0].parent
        if output_dir.exists() and any(output_dir.iterdir()):
            raise ValueError(
                f"incomplete phase {name} has files in its output directory: {output_dir}; "
                "inspect the partial run and use a new run directory"
            )


def _execute_phase(name: str, command: list[str], outputs: list[Path], *,
                   cwd: Path, state: dict, state_path: Path) -> None:
    if name in state["completed_phases"]:
        _verify_record(state["phase_records"].get(name, {}))
        return
    _ensure_phase_outputs_absent(name, outputs)
    state["status"] = f"running:{name}"
    state["current_phase"] = name
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)
    result = subprocess.run(command, cwd=cwd, check=False)
    if result.returncode:
        state["status"] = f"failed:{name}"
        state["last_exit_code"] = result.returncode
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_state(state_path, state)
        raise SystemExit(result.returncode)

    recorded = {}
    phase_outputs = list(outputs)
    if name == "export":
        manifest_path = outputs[0]
        export_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        phase_outputs.extend(manifest_path.parent / item["file"] for item in export_manifest.get("files", []))
    elif name == "convert":
        manifest_path = outputs[0]
        conversion = json.loads(manifest_path.read_text(encoding="utf-8"))
        output_audit = conversion.get("output_audit", {})
        phase_outputs.extend([
            manifest_path.parent / "calendars" / "day.txt",
            manifest_path.parent / "instruments" / "all.txt",
        ])
        phase_outputs.extend(
            manifest_path.parent / item["file"]
            for item in output_audit.get("feature_files", [])
        )
    for path in phase_outputs:
        _assert_no_symlink_components(path)
        if not path.is_file():
            raise RuntimeError(f"{name} completed but expected output is missing: {path}")
        # Absolute-path keys avoid collisions such as features/SH600000/open.day.bin
        # and features/SZ000001/open.day.bin, which share the same basename.
        recorded[path.resolve().as_posix()] = {"path": str(path.resolve()), "sha256": _sha256(path)}
    state["phase_records"][name] = {
        "command": command,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "outputs": recorded,
    }
    state["completed_phases"].append(name)
    state["status"] = "in_progress"
    state.pop("current_phase", None)
    state.pop("last_exit_code", None)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)


def _phase_order(args) -> list[str]:
    order = ["plan", "prepare", "lifecycle-audit"]
    if args.price_mode == "qfq":
        order.append("adjustment-audit")
    if any((args.financial_manifest, args.shareholder_activity_manifest, args.pledge_manifest)):
        order.append("pit-audit")
    return order + ["export", "convert", "readback", "finalize"]


def _commands(args, root: Path) -> tuple[list[str], dict[str, list[str]], dict[str, list[Path]]]:
    plan = root / "plan" / "qlib_export_plan.json"
    inputs = root / "audit-inputs"
    audits = root / "audits"
    csv_dir = root / "csv"
    bin_dir = root / "bin"
    lifecycle_json = inputs / "security_lifecycle.jsonl"
    lifecycle_evidence = inputs / "lifecycle-source-coverage-evidence.json"
    lifecycle_audit = audits / "lifecycle-coverage.json"
    adjustment_json = inputs / "adjustment_factors.jsonl"
    adjustment_evidence = inputs / "adjustment-source-coverage-evidence.json"
    adjustment_audit = audits / "adjustment-coverage.json"
    export_manifest = csv_dir / "qlib_export_manifest.json"
    conversion_manifest = bin_dir / "asharedata_conversion_manifest.json"
    readback = bin_dir / "qlib_provider_readback.json"
    pit_report = audits / "pit-inputs.json"
    py = args.python or sys.executable

    commands = {
        "plan": [
            py, "scripts/plan_qlib_export.py",
            "--stock-daily-manifest", args.stock_daily_manifest,
            "--catalog-path", str(args.catalog_path),
            "--data-root", str(args.data_root),
            "--output", str(plan),
        ],
        "prepare": [
            py, "scripts/prepare_qlib_audit_inputs.py",
            "--csv-manifest", str(plan),
            "--lifecycle-events-manifest", args.lifecycle_events_manifest,
            "--catalog-path", str(args.catalog_path),
            "--schema-registry", str(args.schema_registry),
            "--manifest-root", str(args.manifest_root),
            "--data-root", str(args.data_root),
            "--output-dir", str(inputs),
        ],
        "lifecycle-audit": [
            py, "scripts/audit_qlib_lifecycle_coverage.py",
            "--csv-manifest", str(plan), "--lifecycle-jsonl", str(lifecycle_json),
            "--source-evidence-json", str(lifecycle_evidence),
            "--catalog-path", str(args.catalog_path),
            "--source-manifest-dataset", "security_lifecycle_intervals",
            "--output", str(lifecycle_audit),
        ],
        "export": [
            py, "scripts/export_qlib_csv.py",
            "--stock-daily-manifest", args.stock_daily_manifest,
            "--export-plan-json", str(plan),
            "--coverage-audit-json", str(args.coverage_audit_json),
            "--lifecycle-audit-json", str(lifecycle_audit),
            "--price-mode", args.price_mode,
            "--data-root", str(args.data_root),
            "--catalog-path", str(args.catalog_path),
            "--output-dir", str(csv_dir),
        ],
        "convert": [
            py, "scripts/convert_qlib_csv_to_bin.py",
            "--qlib-root", str(args.qlib_root),
            "--csv-dir", str(csv_dir), "--qlib-dir", str(bin_dir),
            "--python", py,
        ],
        "readback": [
            py, "scripts/validate_qlib_provider.py",
            "--qlib-dir", str(bin_dir), "--csv-dir", str(csv_dir),
            "--output", str(readback),
        ],
    }
    if args.start_date:
        commands["plan"] += ["--start-date", args.start_date]
    if args.end_date:
        commands["plan"] += ["--end-date", args.end_date]
    if args.allow_conflicts:
        commands["plan"].append("--allow-conflicts")
        commands["export"].append("--allow-conflicts")
    if args.code_version:
        commands["prepare"] += ["--code-version", args.code_version]
        commands["export"] += ["--code-version", args.code_version]
    if args.adjustment_manifest:
        commands["prepare"] += ["--adjustment-manifest", args.adjustment_manifest]
    pit_args = []
    if args.financial_manifest:
        pit_args += ["--financial-manifest", args.financial_manifest]
    if args.shareholder_activity_manifest:
        pit_args += ["--shareholder-activity-manifest", args.shareholder_activity_manifest]
    if args.pledge_manifest:
        pit_args += ["--pledge-manifest", args.pledge_manifest]
    if pit_args:
        commands["pit-audit"] = [
            py, "scripts/audit_qlib_pit_inputs.py",
            "--catalog-path", str(args.catalog_path),
            "--data-root", str(args.data_root),
            *pit_args,
            "--output", str(pit_report),
        ]
    release_manifest = root / "research_dataset_manifest.json"
    commands["finalize"] = [
        py, "scripts/finalize_qlib_research_dataset.py",
        "--run-dir", str(root),
        "--state", str(root / "pipeline-state.json"),
        "--output", str(release_manifest),
    ]

    if args.price_mode == "qfq":
        if not args.adjustment_manifest:
            raise ValueError("qfq mode requires --adjustment-manifest")
        commands["adjustment-audit"] = [
            py, "scripts/audit_qlib_adjustment_coverage.py",
            "--csv-manifest", str(plan), "--factor-jsonl", str(adjustment_json),
            "--source-evidence-json", str(adjustment_evidence),
            "--catalog-path", str(args.catalog_path),
            "--source-manifest-dataset", "adjustment_factors",
            "--output", str(adjustment_audit),
        ]
        commands["export"] += [
            "--adjustment-manifest", args.adjustment_manifest,
            "--adjustment-audit-json", str(adjustment_audit),
            "--factor-coverage-verified",
        ]
    if args.start_date:
        commands["export"] += ["--start-date", args.start_date]
    if args.end_date:
        commands["export"] += ["--end-date", args.end_date]

    outputs = {
        "plan": [plan],
        "prepare": [lifecycle_json, inputs / "security_lifecycle_intervals.parquet"],
        "lifecycle-audit": [lifecycle_audit],
        "export": [export_manifest],
        "convert": [conversion_manifest],
        "readback": [readback],
        "finalize": [release_manifest],
    }
    if args.price_mode == "qfq":
        outputs["prepare"] += [adjustment_json]
        outputs["adjustment-audit"] = [adjustment_audit]
    if pit_args:
        outputs["pit-audit"] = [pit_report]
    order = _phase_order(args)
    return order, commands, outputs


def run_pipeline(args) -> dict:
    root = args.run_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    coverage_path = Path(os.path.abspath(args.coverage_audit_json))
    _assert_no_symlink_components(coverage_path)
    config = {
        "stock_daily_manifest": args.stock_daily_manifest,
        "lifecycle_events_manifest": args.lifecycle_events_manifest,
        "adjustment_manifest": args.adjustment_manifest,
        "financial_manifest": args.financial_manifest,
        "shareholder_activity_manifest": args.shareholder_activity_manifest,
        "pledge_manifest": args.pledge_manifest,
        "price_mode": args.price_mode,
        "start_date": args.start_date,
        "end_date": args.end_date,
        "allow_conflicts": args.allow_conflicts,
        "coverage_audit_json": str(coverage_path),
        "coverage_audit_sha256": _sha256(coverage_path),
        "catalog_path": str(args.catalog_path.resolve()),
        "data_root": str(args.data_root.resolve()),
        "schema_registry": str(args.schema_registry.resolve()),
        "manifest_root": str(args.manifest_root.resolve()),
        "qlib_root": str(args.qlib_root.resolve()) if args.qlib_root else None,
        "code_version": args.code_version or os.environ.get("ASHAREDATA_CODE_VERSION"),
    }
    # Qlib checkout is only needed at conversion time. Exclude it from the
    # immutable source-data fingerprint so prepare/audit can run before the
    # local Qlib path is supplied; once conversion has completed it is locked.
    fingerprint_config = {key: value for key, value in config.items() if key != "qlib_root"}
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_config, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    state_path = root / "pipeline-state.json"
    state = _load_state(state_path, fingerprint)
    prior_qlib_root = state.get("runtime_config", {}).get("qlib_root")
    current_qlib_root = config["qlib_root"]
    if ({"convert", "readback"} & set(state["completed_phases"])
            and prior_qlib_root != current_qlib_root):
        raise ValueError("Qlib checkout path cannot change after conversion has completed")
    state["runtime_config"] = {"qlib_root": current_qlib_root}
    order, commands, outputs = _commands(args, root)
    state["input_config"] = config
    _write_state(state_path, state)

    requested = order if args.phase == "all" else [args.phase]
    for phase in requested:
        prerequisites = order[:order.index(phase)]
        missing = [item for item in prerequisites if item not in state["completed_phases"]]
        if missing:
            raise ValueError(f"cannot run {phase}; prerequisite phases are incomplete: {', '.join(missing)}")
        _execute_phase(phase, commands[phase], outputs[phase], cwd=Path.cwd(),
                       state=state, state_path=state_path)
    if all(phase in state["completed_phases"] for phase in order):
        state["status"] = "completed"
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_state(state_path, state)
    return state


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", default="all",
                        help="plan, prepare, lifecycle-audit, adjustment-audit (qfq only), pit-audit (when PIT manifests are supplied), export, convert, readback, finalize, or all")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--stock-daily-manifest", required=True)
    parser.add_argument("--lifecycle-events-manifest", required=True)
    parser.add_argument("--adjustment-manifest")
    parser.add_argument("--financial-manifest")
    parser.add_argument("--shareholder-activity-manifest")
    parser.add_argument("--pledge-manifest")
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

    order = _phase_order(args)
    if args.phase == "pit-audit" and "pit-audit" not in order:
        parser.error("pit-audit requires at least one PIT manifest")
    if args.phase not in {*order, "all"}:
        parser.error(f"--phase must be one of: {', '.join([*order, 'all'])}")
    if args.price_mode == "qfq" and not args.adjustment_manifest:
        parser.error("qfq mode requires --adjustment-manifest")
    if args.price_mode == "raw" and args.adjustment_manifest:
        parser.error("--adjustment-manifest is only valid with --price-mode qfq")
    if args.phase in {"convert", "readback", "all"} and not args.qlib_root:
        parser.error("--qlib-root is required for convert/readback/all phases")
    if not args.coverage_audit_json.is_file():
        parser.error("--coverage-audit-json must exist before starting the pipeline")
    state = run_pipeline(args)
    print(json.dumps(state, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
