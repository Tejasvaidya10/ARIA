"""Validates an insurance submission and stores it in S3 for the pipeline to pick up."""

import base64
import binascii
import json
import os
import re
import uuid
from datetime import UTC, datetime
from typing import Any

MAX_BYTES = 256 * 1024
LABEL = re.compile(r"^[A-Z][A-Z_]{0,39}$")

_s3: Any = None


def s3() -> Any:
    global _s3
    if _s3 is None:
        import boto3

        _s3 = boto3.client("s3")
    return _s3


def validate(submission: Any) -> list[str]:
    """Return what is wrong with a submission, without repeating any of its values."""
    if not isinstance(submission, dict):
        return ["body must be a JSON object"]
    problems = []
    if unknown := set(submission) - {"entity_summary", "full_text"}:
        problems.append(f"{len(unknown)} unknown field(s)")
    if not isinstance(submission.get("full_text", ""), str):
        problems.append("full_text must be a string")

    entities = submission.get("entity_summary")
    if not isinstance(entities, dict) or not entities:
        problems.append("entity_summary must be a non-empty object")
        return problems
    for label, values in entities.items():
        if not LABEL.match(label):
            problems.append("entity labels must be upper case, like PERIL")
        elif not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            problems.append(f"{label} must be a list of strings")
    return problems


def respond(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    raw = event.get("body") or ""
    if len(raw) > MAX_BYTES:
        return respond(413, {"error": "submission is too large"})
    try:
        body = base64.b64decode(raw, validate=True) if event.get("isBase64Encoded") else raw
        submission = json.loads(body)
    except (ValueError, binascii.Error):
        return respond(400, {"error": "body is not valid JSON"})
    if problems := validate(submission):
        return respond(422, {"error": "invalid submission", "problems": problems})

    now = datetime.now(UTC)
    submission_id = str(uuid.uuid4())
    record = {"submission_id": submission_id, "received_at": now.isoformat(), **submission}
    s3().put_object(
        Bucket=os.environ["SUBMISSIONS_BUCKET"],
        Key=f"submissions/{now:%Y/%m/%d}/{submission_id}.json",
        Body=json.dumps(record).encode(),
        ContentType="application/json",
    )
    print(json.dumps({"event": "submission_stored", "submission_id": submission_id}))
    return respond(201, {"submission_id": submission_id})
