"""Tests for persistent workflow events."""

import pytest

from agentforge.event_store import EventStore


def test_events_persist_and_preserve_order(tmp_path):
    database = tmp_path / "events.db"
    with EventStore(database) as store:
        first = store.record("run-1", "run_started", "workflow", "running")
        store.record("run-1", "stage_completed", "researcher", "completed", {"step_count": 2})

    with EventStore(database) as reopened:
        events = reopened.list_events("run-1")

    assert [event.id for event in events] == [first.id, events[1].id]
    assert [event.event_type for event in events] == ["run_started", "stage_completed"]
    assert events[1].metadata == {"step_count": 2}


@pytest.mark.parametrize(
    "key", ["api_key", "authorization", "token", "secret", "prompt", "content"]
)
def test_event_metadata_rejects_sensitive_fields(tmp_path, key):
    with EventStore(tmp_path / "events.db") as store:
        with pytest.raises(ValueError, match="credentials or prompt"):
            store.record("run-1", "diagnostic", "workflow", "failed", {key: "private-value"})


def test_event_metadata_requires_json_values(tmp_path):
    with EventStore(tmp_path / "events.db") as store:
        with pytest.raises(ValueError, match="Out of range float"):
            store.record("run-1", "diagnostic", "workflow", "failed", {"metric": float("nan")})
