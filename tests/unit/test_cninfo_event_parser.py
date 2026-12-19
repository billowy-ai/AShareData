from datetime import date

import pytest

from ashare_data.collection.cninfo_event_parser import extract_cninfo_event_candidates


def _announcement(title):
    return {
        "announcement_id": "ann-hash-001", "security_code": "603378.SH",
        "announcement_title": title, "announcement_date": date(2026, 12, 18),
        "source_record_id": "1225272915",
        "source_url": "https://www.cninfo.com.cn/new/disclosure/detail?announcementId=1225272915",
        "document_sha256": "a" * 64,
    }


def test_cninfo_parser_extracts_multiple_event_candidates_and_explicit_date_evidence():
    announcement = _announcement("关于撤销退市风险警示、继续实施其他风险警示暨停复牌的公告")
    text = (
        "公司股票自2026年12月18日起停牌。自2026年12月19日起复牌，"
        "并自2026年12月19日起继续实施其他风险警示。"
    )
    result = extract_cninfo_event_candidates(announcement, text)
    candidates = {(row["event_type_candidate"], row["event_subtype_candidate"])
                  for row in result["candidate_events"]}
    assert ("risk_warning_removed", "delisting_risk") in candidates
    assert ("risk_warning_applied", "other_risk") in candidates
    assert ("trading_suspended", None) in candidates
    assert ("trading_resumed", None) in candidates
    assert result["classification_status"] == "candidate_only"
    assert result["requires_manual_review"] is True
    assert result["no_automatic_event_publish"] is True
    assert result["source_record_id"] == "1225272915"
    assert result["announcement_date"] == date(2026, 12, 18)
    assert result["source"] == "cninfo"
    assert result["document_sha256"] == "a" * 64
    assert any(row["date_candidate"] == "2026-12-18"
               and "trading_suspension_date_candidate" in row["date_roles"]
               and row["date_evidence_id"]
               for row in result["date_evidence"])
    assert any(row["date_candidate"] == "2026-12-19"
               and "trading_resumption_date_candidate" in row["date_roles"]
               and "risk_warning_effective_date_candidate" in row["date_roles"]
               for row in result["date_evidence"])
    assert "effective_date" not in result
    assert all("effective_date" not in row for row in result["candidate_events"])


def test_cninfo_parser_marks_possible_and_preliminary_delisting_as_conditional():
    announcement = _announcement("关于公司股票可能被实施退市风险警示的风险提示公告")
    result = extract_cninfo_event_candidates(announcement, "目前尚未明确实施日期。")
    candidate = next(row for row in result["candidate_events"]
                     if row["event_type_candidate"] == "risk_warning_applied")
    assert candidate["claim_status"] == "conditional"
    assert candidate["requires_manual_review"] is True


def test_cninfo_parser_does_not_create_candidates_from_generic_title_or_invalid_dates():
    announcement = _announcement("关于公司年度报告的提示性公告")
    result = extract_cninfo_event_candidates(announcement, "日期：2026年2月30日。")
    assert result["candidate_events"] == []
    assert result["date_evidence"] == []
    assert result["classification_status"] == "unclassified"
    assert result["no_automatic_event_publish"] is True


def test_cninfo_parser_validates_identity_text_and_context_limits():
    with pytest.raises(ValueError, match="required"):
        extract_cninfo_event_candidates({}, "")
    with pytest.raises(ValueError, match="context_chars"):
        extract_cninfo_event_candidates(_announcement("风险提示"), "", context_chars=500)
    with pytest.raises(ValueError, match="exceeds"):
        extract_cninfo_event_candidates(
            _announcement("风险提示"), "x" * 2_000_001,
        )
    with pytest.raises(TypeError, match="string"):
        extract_cninfo_event_candidates(_announcement("风险提示"), None)



def test_cninfo_parser_identifies_risk_type_change_and_delisting_arrangement_candidates():
    announcement = _announcement("关于风险警示类型调整并进入退市整理期的公告")
    result = extract_cninfo_event_candidates(announcement, "自2026年12月20日起进入退市整理期。")
    candidates = {(row["event_type_candidate"], row["event_subtype_candidate"])
                  for row in result["candidate_events"]}
    assert ("risk_warning_changed", "risk_warning_type_change") in candidates
    assert ("delisting_risk", "delisting_arrangement_period") in candidates
    assert any("delisting_arrangement_date_candidate" in row["date_roles"]
               for row in result["date_evidence"])
