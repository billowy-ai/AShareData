from datetime import date, datetime, timezone

import pytest

from ashare_data.membership import members_known_as_of, normalize_industry_members


def test_industry_membership_versions_are_isolated_and_pit_visibility_is_preserved():
    rows = normalize_industry_members([
        {"classification_system":"sw","classification_version":"2021","industry_code":"801010",
         "member_code":"600000.SH","valid_from":date(2020,1,1),"valid_to":None,
         "announcement_date":date(2019,12,20)},
        {"classification_system":"sw","classification_version":"2022","industry_code":"801020",
         "member_code":"600000.SH","valid_from":date(2022,1,1),"valid_to":None,
         "announcement_date":date(2021,12,20)},
        {"classification_system":"citics","classification_version":"2022","industry_code":"CI005001",
         "member_code":"600000.SH","valid_from":date(2022,1,1),"valid_to":None,
         "announcement_date":date(2021,12,20)},
    ], source="official")
    assert len(rows)==3 and rows[0]["pit_usable"] is True
    cutoff=datetime(2022,1,1,tzinfo=timezone.utc)
    assert members_known_as_of(rows,as_of=date(2022,6,1),knowledge_cutoff=cutoff,
        group_field="industry_code",group_value="801020")==["600000.SH"]


def test_industry_membership_rejects_overlapping_assignments_within_taxonomy_version():
    with pytest.raises(ValueError,match="overlapping"):
        normalize_industry_members([
            {"classification_system":"sw","classification_version":"2021","industry_code":"801010",
             "member_code":"600000.SH","valid_from":date(2020,1,1),"announcement_date":date(2019,12,20)},
            {"classification_system":"sw","classification_version":"2021","industry_code":"801020",
             "member_code":"600000.SH","valid_from":date(2020,1,1),"announcement_date":date(2019,12,20)},
        ],source="official")


def test_industry_membership_without_publication_evidence_is_not_pit_usable():
    rows=normalize_industry_members([{"classification_system":"sw","classification_version":"2021",
        "industry_code":"801010","member_code":"600000.SH","valid_from":date(2020,1,1)}],source="reviewed")
    assert rows[0]["available_at"] is None and rows[0]["pit_usable"] is False
    assert members_known_as_of(rows,as_of=date(2022,6,1),
        knowledge_cutoff=datetime(2026,1,1,tzinfo=timezone.utc),
        group_field="industry_code",group_value="801010")==[]


def test_industry_membership_requires_explicit_taxonomy_version():
    with pytest.raises(ValueError,match="classification_version"):
        normalize_industry_members([{"classification_system":"sw","industry_code":"801010",
            "member_code":"600000.SH","valid_from":date(2020,1,1)}],source="official")
