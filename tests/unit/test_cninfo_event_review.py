from datetime import date, datetime, timezone

import pytest

from ashare_data.collection.cninfo_event_review import approve_cninfo_event_candidates


def _candidates(*, claim_status="asserted", role="risk_warning_effective_date_candidate"):
    return {
        "announcement_id": "ann-001", "security_code": "600000.SH",
        "announcement_title": "关于实施其他风险警示的公告",
        "announcement_date": "2026-12-18",
        "announced_at": "2026-12-18T08:00:00+00:00",
        "source": "cninfo", "source_record_id": "source-001",
        "source_url": "https://www.cninfo.com.cn/new/disclosure/detail?announcementId=source-001",
        "document_sha256": "a" * 64, "document_text_sha256": "b" * 64,
        "document_text_status": "extracted", "document_text_truncated": False,
        "no_automatic_event_publish": True,
        "candidate_events": [{
            "candidate_id": "candidate-001", "event_type_candidate": "risk_warning_applied",
            "event_subtype_candidate": "other_risk", "claim_status": claim_status,
            "requires_manual_review": True,
        }],
        "date_evidence": [{
            "date_evidence_id": "date-001", "date_candidate": "2026-12-19",
            "date_roles": [role], "matched_text": "2026年12月19日",
            "context": "自2026年12月19日起实施其他风险警示",
            "requires_manual_review": True,
        }],
    }


def _review(*, decision="approve", confirm=False, evidence_id="date-001"):
    return {
        "review_schema_version": "1.0.0", "announcement_id": "ann-001",
        "security_code": "600000.SH", "document_sha256": "a" * 64,
        "document_text_sha256": "b" * 64, "reviewer": "reviewer-1",
        "reviewed_at": "2026-12-20T02:00:00+08:00",
        "decisions": [{
            "candidate_id": "candidate-001", "decision": decision,
            "effective_date_evidence_id": evidence_id if decision == "approve" else None,
            "reviewer_note": "已核对原始公告正文中的明确实施日期。",
            "confirm_conditional_claim": confirm,
        }],
    }


def test_manual_review_promotes_only_approved_candidate_to_normalized_event():
    result = approve_cninfo_event_candidates(_candidates(), _review())
    assert result["approved_event_count"] == 1
    assert result["published"] is False
    assert result["ready_for_catalog_import"] is True
    event = result["normalized_events"][0]
    assert event["event_type"] == "risk_warning_applied"
    assert event["event_subtype"] == "other_risk"
    assert event["effective_date"] == date(2026, 12, 19)
    assert event["announcement_date"] == date(2026, 12, 18)
    assert event["announced_at"] == datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
    assert event["source"] == "cninfo"
    assert event["source_record_id"] == "source-001"
    assert result["decisions"][0]["reviewer"] == "reviewer-1"
    assert result["event_provenance"][0]["event_id"] == event["event_id"]
    assert result["event_provenance"][0]["date_evidence_id"] == "date-001"
    assert result["event_provenance"][0]["document_sha256"] == "a" * 64
    assert result["event_provenance"][0]["document_text_sha256"] == "b" * 64
    assert result["event_provenance"][0]["review_id"] == result["review_id"]
    assert result["no_automatic_event_publish"] is True


def test_manual_review_rejects_date_evidence_with_wrong_semantic_role():
    with pytest.raises(ValueError, match="does not support"):
        approve_cninfo_event_candidates(
            _candidates(role="trading_suspension_date_candidate"), _review(),
        )


def test_manual_review_requires_explicit_confirmation_for_conditional_candidates():
    with pytest.raises(ValueError, match="conditional title candidate"):
        approve_cninfo_event_candidates(
            _candidates(claim_status="conditional"), _review(confirm=False),
        )
    result = approve_cninfo_event_candidates(
        _candidates(claim_status="conditional"), _review(confirm=True),
    )
    assert result["approved_event_count"] == 1


def test_manual_review_reject_and_defer_do_not_create_events():
    rejected = approve_cninfo_event_candidates(_candidates(), _review(decision="reject"))
    deferred = approve_cninfo_event_candidates(_candidates(), _review(decision="defer"))
    assert rejected["approved_event_count"] == 0
    assert deferred["approved_event_count"] == 0
    assert rejected["ready_for_catalog_import"] is False
    assert deferred["published"] is False


def test_manual_review_rejects_unknown_or_duplicate_candidates():
    unknown = _review()
    unknown["decisions"][0]["candidate_id"] = "not-found"
    with pytest.raises(ValueError, match="unknown candidate_id"):
        approve_cninfo_event_candidates(_candidates(), unknown)

    duplicate = _review()
    duplicate["decisions"].append(dict(duplicate["decisions"][0]))
    with pytest.raises(ValueError, match="duplicate review decision"):
        approve_cninfo_event_candidates(_candidates(), duplicate)


def test_manual_review_requires_document_hash_identity_and_timezone():
    candidates = _candidates()
    candidates["document_sha256"] = "not-a-hash"
    with pytest.raises(ValueError, match="document_sha256"):
        approve_cninfo_event_candidates(candidates, _review())

    review = _review()
    review["reviewed_at"] = "2026-12-20T02:00:00"
    with pytest.raises(ValueError, match="timezone"):
        approve_cninfo_event_candidates(_candidates(), review)


def test_manual_review_identity_and_review_notes_are_mandatory():
    review = _review()
    review["security_code"] = "000001.SZ"
    with pytest.raises(ValueError, match="identity"):
        approve_cninfo_event_candidates(_candidates(), review)

    review = _review()
    review["decisions"][0]["reviewer_note"] = " "
    with pytest.raises(ValueError, match="reviewer_note"):
        approve_cninfo_event_candidates(_candidates(), review)



def test_manual_review_rejects_document_hash_mismatch():
    review = _review()
    review["document_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="document_sha256"):
        approve_cninfo_event_candidates(_candidates(), review)



def test_manual_review_rejects_text_hash_mismatch_and_incomplete_extraction():
    review = _review()
    review["document_text_sha256"] = "c" * 64
    with pytest.raises(ValueError, match="document_text_sha256"):
        approve_cninfo_event_candidates(_candidates(), review)

    for status, truncated in (("ocr_required", False), ("extracted", True)):
        candidates = _candidates()
        candidates["document_text_status"] = status
        candidates["document_text_truncated"] = truncated
        with pytest.raises(ValueError, match="complete extracted text"):
            approve_cninfo_event_candidates(candidates, _review())
