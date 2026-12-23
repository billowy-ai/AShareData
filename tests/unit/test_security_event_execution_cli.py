import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from ashare_data.security_event_planning import plan_cninfo_announcement_queries


def load_event_plan_runner():
    root = Path(__file__).resolve().parents[2]
    path = root / "scripts" / "execute_security_event_announcement_plan.py"
    spec = importlib.util.spec_from_file_location("execute_security_event_announcement_plan_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_plan(tmp_path):
    plan = plan_cninfo_announcement_queries(
        ["600000.SH"], __import__("datetime").date(2026, 1, 1),
        __import__("datetime").date(2026, 1, 1), categories=["风险提示"],
    )
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return path


def test_event_plan_runner_checkpoints_and_skips_completed_requests(tmp_path, monkeypatch):
    module = load_event_plan_runner()
    plan = write_plan(tmp_path)
    checkpoint = tmp_path / "checkpoint.json"
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"truncated": False, "total_count": 0, "manifest_id": "m1"}),
            stderr="",
        )

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", [
        "execute_security_event_announcement_plan.py",
        "--plan", str(plan), "--checkpoint", str(checkpoint),
    ])
    assert module.main() == 0
    assert len(calls) == 1
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert len(saved["completed_request_ids"]) == 1

    monkeypatch.setattr(sys, "argv", [
        "execute_security_event_announcement_plan.py",
        "--plan", str(plan), "--checkpoint", str(checkpoint), "--resume",
    ])
    assert module.main() == 0
    assert len(calls) == 1


def test_event_plan_runner_stops_on_truncated_page_without_marking_complete(tmp_path, monkeypatch):
    module = load_event_plan_runner()
    plan = write_plan(tmp_path)
    checkpoint = tmp_path / "checkpoint.json"
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0,
        stdout=json.dumps({
            "truncated": True, "returned_count": 30, "total_count": 31,
            "manifest_id": "truncated-manifest",
        }),
        stderr="",
    ))
    monkeypatch.setattr(sys, "argv", [
        "execute_security_event_announcement_plan.py",
        "--plan", str(plan), "--checkpoint", str(checkpoint),
    ])

    assert module.main() == 3
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert saved["completed_request_ids"] == []
    assert saved["failed_request"]["truncated"] is True
    assert saved["failed_request"]["manifest_id"] == "truncated-manifest"
