from pathlib import Path

import pytest

from agentforge.task_store import (
    DependencyError,
    TASK_STATUSES,
    TaskNotFoundError,
    TaskStore,
)


def test_task_persists_after_store_is_reopened(tmp_path: Path) -> None:
    database = tmp_path / "state" / "agentforge.db"
    with TaskStore(database) as store:
        task = store.create_task("Persist me", "Survive restart")
        task_id = task.id

    with TaskStore(database) as reopened:
        recovered = reopened.get_task(task_id)

    assert recovered.title == "Persist me"
    assert recovered.description == "Survive restart"
    assert recovered.status == "pending"


def test_create_list_and_update_task(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        first = store.create_task("First")
        second = store.create_task("Second", "Details")

        updated = store.update_status(first.id, "in_progress")

        assert updated.status == "in_progress"
        assert [task.id for task in store.list_tasks()] == [first.id, second.id]


def test_add_dependency_and_ready_tasks(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        prerequisite = store.create_task("Prerequisite")
        dependent = store.create_task("Dependent")
        store.add_dependency(dependent.id, prerequisite.id)

        assert dependent.id not in {task.id for task in store.ready_tasks()}
        store.update_status(prerequisite.id, "completed")

        ready_ids = {task.id for task in store.ready_tasks()}
        assert dependent.id in ready_ids
        assert prerequisite.id not in ready_ids


def test_self_dependency_is_rejected(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        task = store.create_task("No self loop")

        with pytest.raises(DependencyError, match="itself"):
            store.add_dependency(task.id, task.id)


def test_transitive_dependency_cycle_is_rejected(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        first = store.create_task("First")
        second = store.create_task("Second")
        third = store.create_task("Third")
        store.add_dependency(second.id, first.id)
        store.add_dependency(third.id, second.id)

        with pytest.raises(DependencyError, match="cycle"):
            store.add_dependency(first.id, third.id)


def test_missing_task_is_reported(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        with pytest.raises(TaskNotFoundError):
            store.get_task("missing")


def test_missing_dependency_is_reported(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        task = store.create_task("Existing")

        with pytest.raises(TaskNotFoundError):
            store.add_dependency(task.id, "missing")


def test_duplicate_dependency_is_rejected(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        first = store.create_task("First")
        second = store.create_task("Second")
        store.add_dependency(second.id, first.id)

        with pytest.raises(DependencyError, match="already exists"):
            store.add_dependency(second.id, first.id)


def test_invalid_status_is_rejected(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        task = store.create_task("Status test")

        with pytest.raises(ValueError, match="Unsupported"):
            store.update_status(task.id, "running")


def test_all_declared_statuses_are_accepted(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        task = store.create_task("Status test")

        for status in TASK_STATUSES:
            assert store.update_status(task.id, status).status == status


def test_blank_title_is_rejected(tmp_path: Path) -> None:
    with TaskStore(tmp_path / "tasks.db") as store:
        with pytest.raises(ValueError, match="title"):
            store.create_task("   ")
