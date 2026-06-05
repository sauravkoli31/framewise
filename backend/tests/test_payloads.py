import pytest
from pydantic import ValidationError
from framewise.contracts.enums import JobType
from framewise.contracts.payloads import PAYLOAD_MODELS, ScanSourcePayload, validate_payload


def test_every_jobtype_has_a_payload_model():
    for jt in JobType:
        assert jt in PAYLOAD_MODELS


def test_scan_payload_validates():
    p = ScanSourcePayload(source_id=3)
    assert p.source_id == 3
    with pytest.raises(ValidationError):
        ScanSourcePayload()  # missing source_id


def test_validate_payload_dispatches_by_type():
    p = validate_payload(JobType.NOOP, {"echo": "hi"})
    assert p.echo == "hi"
    with pytest.raises(ValidationError):
        validate_payload(JobType.PROBE, {})  # video_id required
