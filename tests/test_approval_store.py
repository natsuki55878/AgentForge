from pathlib import Path

import pytest

from agentforge.approval_store import (
    ApprovalDecisionError,
    ApprovalNotFoundError,
    ApprovalStore,
)


def test_request_persists_with_exact_payload_after_reopen(tmp_path: Path) -> None:
    database = tmp_path / "state" / "agentforge.db"
    payload = {"command": "run_tests", "args": ["-q"], "options": {"safe": True}}
    with ApprovalStore(database) as store:
        request = store.create_request("run_command", "Run the test suite", payload)
        request_id = request.id

    with ApprovalStore(database) as reopened:
        recovered = reopened.get_request(request_id)

    assert recovered.payload == payload
    assert recovered.action == "run_command"
    assert recovered.status == "pending"


def test_pending_and_rejected_requests_do_not_pass_gate(tmp_path: Path) -> None:
    with ApprovalStore(tmp_path / "approvals.db") as store:
        pending = store.create_request("deploy", "Deploy build")
        rejected = store.create_request("delete", "Delete generated files")
        store.reject(rejected.id)

        assert not store.is_approved(pending.id)
        assert not store.is_approved(rejected.id)
        with pytest.raises(ApprovalDecisionError, match="Approval required"):
            store.require_approved(pending.id)
        with pytest.raises(ApprovalDecisionError, match="Approval required"):
            store.require_approved(rejected.id)


def test_only_explicitly_approved_request_passes_gate(tmp_path: Path) -> None:
    with ApprovalStore(tmp_path / "approvals.db") as store:
        request = store.create_request("run_tests", "Run tests", {"suite": "unit"})
        approved = store.approve(request.id, "Reviewed the proposal")

        assert approved.status == "approved"
        assert approved.decision_note == "Reviewed the proposal"
        assert store.is_approved(request.id)
        assert store.require_approved(request.id).payload == {"suite": "unit"}


def test_decision_is_one_way(tmp_path: Path) -> None:
    with ApprovalStore(tmp_path / "approvals.db") as store:
        request = store.create_request("publish", "Publish package")
        store.approve(request.id)

        with pytest.raises(ApprovalDecisionError, match="already approved"):
            store.reject(request.id)


def test_missing_request_is_reported(tmp_path: Path) -> None:
    with ApprovalStore(tmp_path / "approvals.db") as store:
        with pytest.raises(ApprovalNotFoundError):
            store.get_request("missing")


def test_invalid_proposals_are_rejected(tmp_path: Path) -> None:
    with ApprovalStore(tmp_path / "approvals.db") as store:
        with pytest.raises(ValueError, match="Action"):
            store.create_request(" ", "Description")
        with pytest.raises(ValueError, match="Description"):
            store.create_request("run", " ")
        with pytest.raises(ValueError, match="JSON object"):
            store.create_request("run", "Run it", ["not", "an", "object"])
        with pytest.raises(ValueError, match="valid JSON"):
            store.create_request("run", "Run it", {"bad": object()})


def test_list_can_filter_pending_requests(tmp_path: Path) -> None:
    with ApprovalStore(tmp_path / "approvals.db") as store:
        first = store.create_request("build", "Build project")
        second = store.create_request("publish", "Publish project")
        store.approve(second.id)

        assert [item.id for item in store.list_requests()] == [first.id, second.id]
        assert [item.id for item in store.list_requests("pending")] == [first.id]
