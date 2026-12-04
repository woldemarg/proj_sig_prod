import uuid

import jsonschema
import pytest
from ig_common.contracts import validator

ID = str(uuid.uuid4())
EVENT = {
    "event_id": ID,
    "event_type": "pipeline.job.dead.v1",
    "occurred_at": "2026-01-01T00:00:00Z",
    "producer": "coordinator",
    "corpus_id": "c",
    "subject": f"job:{ID}",
    "correlation_id": ID,
    "causation_id": ID,
    "payload": {
        "job_id": ID,
        "job_type": "graph.grow_latent",
        "scope": {"kind": "batch", "id": "1"},
        "error": {"code": "internal_error", "message": "m", "retryable": False, "correlation_id": ID},
    },
}


def test_a_valid_event_passes() -> None:
    validator("events").validate(EVENT)


@pytest.mark.parametrize(
    ("field", "value"),
    [("event_id", "not-a-uuid"), ("occurred_at", "yesterday"), ("corpus_id", "Upper"), ("producer", "nobody")],
)
def test_identifiers_formats_and_patterns_are_checked(field: str, value: str) -> None:
    with pytest.raises(jsonschema.ValidationError):
        validator("events").validate(EVENT | {field: value})


def test_a_payload_is_checked_against_its_event_type_through_the_shared_definitions() -> None:
    error = {"code": "no_such_code", "message": "m", "retryable": False, "correlation_id": ID}
    with pytest.raises(jsonschema.ValidationError):
        validator("events").validate(EVENT | {"payload": EVENT["payload"] | {"error": error}})
