import base64
import json
from typing import Any

import pytest

from infra.intake import handler as intake

GOOD = {"entity_summary": {"PERIL": ["fire"]}, "full_text": "Kitchen fire."}


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}

    def put_object(self, **kwargs: Any) -> None:
        self.objects[kwargs["Key"]] = json.loads(kwargs["Body"])


@pytest.fixture()
def bucket(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    fake = FakeS3()
    monkeypatch.setattr(intake, "_s3", fake)
    monkeypatch.setenv("SUBMISSIONS_BUCKET", "test")
    return fake


@pytest.mark.parametrize("encoded", [False, True])
def test_valid_submission_is_stored(bucket: FakeS3, encoded: bool) -> None:
    body = json.dumps(GOOD)
    if encoded:
        body = base64.b64encode(body.encode()).decode()
    reply = intake.handler({"body": body, "isBase64Encoded": encoded}, None)

    assert reply["statusCode"] == 201
    submission_id = json.loads(reply["body"])["submission_id"]
    [(key, stored)] = bucket.objects.items()
    assert key.startswith("submissions/") and key.endswith(f"{submission_id}.json")
    assert stored["entity_summary"] == GOOD["entity_summary"]


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (None, 400),
        ("{not json", 400),
        ("[]", 422),
        ("{}", 422),
        (json.dumps({"entity_summary": {"peril": ["fire"]}}), 422),
        (json.dumps({"entity_summary": {"PERIL": "fire"}}), 422),
        (json.dumps({**GOOD, "surprise": 1}), 422),
        ("x" * (256 * 1024 + 1), 413),
    ],
)
def test_bad_submissions_are_rejected(bucket: FakeS3, body: str | None, status: int) -> None:
    assert intake.handler({"body": body}, None)["statusCode"] == status
    assert bucket.objects == {}


def test_errors_do_not_echo_the_submission(bucket: FakeS3) -> None:
    body = json.dumps({"entity_summary": {"PERIL": "Jane Applicant"}, "Jane Applicant": 1})
    assert "Jane" not in intake.handler({"body": body}, None)["body"]
