import json

from scripts import smoke_daily_bars


def test_akshare_push2_rate_limit_is_reported_as_deferred_without_retry(monkeypatch, tmp_path, capsys):
    calls = []

    class Collector:
        def collect(self, request):
            calls.append(request)
            raise RuntimeError("AKShare daily-bars request failed: Push2RateLimitError")

    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(smoke_daily_bars, "akshare_collector", lambda: Collector())
    monkeypatch.setattr(smoke_daily_bars.sys, "argv", [
        "smoke_daily_bars.py", "--source", "akshare", "--security-code", "600000.SH",
        "--start-date", "2026-12-10", "--end-date", "2026-12-18",
    ])

    smoke_daily_bars.main()

    result = json.loads(capsys.readouterr().out)
    assert len(calls) == 1
    assert result["status"] == "deferred_rate_limited"
    assert result["live_validation"] == "not_completed"
    summary_text = summary.read_text(encoding="utf-8").lower()
    assert "not completed" in summary_text
    assert "no retry" in summary_text
