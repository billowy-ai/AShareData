from scripts.qlib_manifest_evidence import verify_source_manifests


class FakeCatalog:
    def __init__(self, manifests):
        self.manifests = manifests

    def list_manifests(self, dataset_name):
        return [item for item in self.manifests if item["dataset_name"] == dataset_name]


def test_source_manifest_verification_requires_registered_passed_manifests():
    catalog = FakeCatalog([{
        "manifest_id": "m-1",
        "dataset_name": "security_lifecycle_events",
        "quality_status": "passed",
        "row_count": 12,
        "code_version": "abc123",
    }])
    result = verify_source_manifests(
        catalog, ["m-1"], ["security_lifecycle_events", "raw_security_master"],
    )
    assert result == [{
        "manifest_id": "m-1",
        "dataset_name": "security_lifecycle_events",
        "quality_status": "passed",
        "row_count": 12,
        "code_version": "abc123",
    }]


def test_source_manifest_verification_rejects_unregistered_and_failed_manifests():
    catalog = FakeCatalog([{
        "manifest_id": "m-failed",
        "dataset_name": "adjustment_factors",
        "quality_status": "failed",
    }])
    try:
        verify_source_manifests(catalog, ["not-found"], ["adjustment_factors"])
    except ValueError as exc:
        assert "not registered" in str(exc)
    else:
        raise AssertionError("unregistered manifest must be rejected")

    try:
        verify_source_manifests(catalog, ["m-failed"], ["adjustment_factors"])
    except ValueError as exc:
        assert "not passed" in str(exc)
    else:
        raise AssertionError("failed manifest must be rejected")


def test_source_manifest_verification_rejects_duplicate_ids():
    catalog = FakeCatalog([])
    try:
        verify_source_manifests(catalog, ["m-1", "m-1"], ["adjustment_factors"])
    except ValueError as exc:
        assert "unique" in str(exc)
    else:
        raise AssertionError("duplicate manifest IDs must be rejected")
