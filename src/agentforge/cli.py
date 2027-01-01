"""Command-line entry point for AgentForge."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from agentforge import __version__
from agentforge.approval_store import (
    ApprovalDecisionError,
    ApprovalNotFoundError,
    ApprovalStore,
)
from agentforge.task_store import TaskNotFoundError, TaskStore
from agentforge.validation import REQUIRED_ROLE_IDS, validate_roles


def _run_validate(args: argparse.Namespace) -> int:
    errors = validate_roles(args.directory)
    if errors:
        print("Role validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1

    print(
        "Role validation passed: "
        f"all {len(REQUIRED_ROLE_IDS)} required role specifications are valid."
    )
    return 0


def _run_task_add(args: argparse.Namespace) -> int:
    with TaskStore(args.database) as store:
        task = store.create_task(args.title, args.description)
    print(f"Created task {task.id}: {task.title} [{task.status}]")
    return 0


def _run_task_list(args: argparse.Namespace) -> int:
    with TaskStore(args.database) as store:
        tasks = store.list_tasks()
    if not tasks:
        print("No tasks found.")
        return 0
    for task in tasks:
        print(f"{task.id}  [{task.status}]  {task.title}")
    return 0


def _run_task_show(args: argparse.Namespace) -> int:
    with TaskStore(args.database) as store:
        try:
            task = store.get_task(args.task_id)
        except TaskNotFoundError as exc:
            print(str(exc))
            return 1
    print(f"ID: {task.id}")
    print(f"Title: {task.title}")
    print(f"Status: {task.status}")
    print(f"Description: {task.description or '(none)'}")
    print(f"Dependencies: {', '.join(task.dependencies) or '(none)'}")
    print(f"Created: {task.created_at}")
    print(f"Updated: {task.updated_at}")
    return 0


def _run_task_ready(args: argparse.Namespace) -> int:
    with TaskStore(args.database) as store:
        tasks = store.ready_tasks()
    if not tasks:
        print("No tasks are ready.")
        return 0
    for task in tasks:
        print(f"{task.id}  {task.title}")
    return 0


def _run_approval_list(args: argparse.Namespace) -> int:
    with ApprovalStore(args.database) as store:
        requests = store.list_requests(status="pending" if args.pending else None)
    if not requests:
        print("No approval requests found.")
        return 0
    for request in requests:
        print(f"{request.id}  [{request.status}]  {request.action}: {request.description}")
    return 0


def _run_approval_show(args: argparse.Namespace) -> int:
    with ApprovalStore(args.database) as store:
        try:
            request = store.get_request(args.request_id)
        except ApprovalNotFoundError as exc:
            print(str(exc))
            return 1
    print(f"ID: {request.id}")
    print(f"Action: {request.action}")
    print(f"Description: {request.description}")
    print(f"Status: {request.status}")
    print(f"Payload: {request.payload_json}")
    print(f"Created: {request.created_at}")
    print(f"Decided: {request.decided_at or '(pending)'}")
    print(f"Decision note: {request.decision_note or '(none)'}")
    return 0


def _run_approval_decide(args: argparse.Namespace) -> int:
    with ApprovalStore(args.database) as store:
        try:
            request = getattr(store, args.decision)(args.request_id, args.note)
        except (ApprovalNotFoundError, ApprovalDecisionError) as exc:
            print(str(exc))
            return 1
    print(f"Approval request {request.id}: {request.status}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="agentforge",
        description="A foundation for multi-agent software engineering workflows.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")
    validate_parser = subparsers.add_parser(
        "validate",
        help="validate the required agent role specifications",
    )
    validate_parser.add_argument(
        "directory",
        nargs="?",
        default="roles",
        help="directory containing role TOML files (default: roles)",
    )
    validate_parser.set_defaults(handler=_run_validate)

    task_parser = subparsers.add_parser("task", help="manage persistent task state")
    task_parser.add_argument(
        "--database",
        default="agentforge.db",
        help="SQLite database path (default: agentforge.db)",
    )
    task_subparsers = task_parser.add_subparsers(dest="task_command", required=True)

    add_parser = task_subparsers.add_parser("add", help="create a task")
    add_parser.add_argument("title")
    add_parser.add_argument("--description", default="")
    add_parser.set_defaults(handler=_run_task_add)

    list_parser = task_subparsers.add_parser("list", help="list all tasks")
    list_parser.set_defaults(handler=_run_task_list)

    show_parser = task_subparsers.add_parser("show", help="show one task")
    show_parser.add_argument("task_id")
    show_parser.set_defaults(handler=_run_task_show)

    ready_parser = task_subparsers.add_parser(
        "ready",
        help="list pending tasks whose dependencies are completed",
    )
    ready_parser.set_defaults(handler=_run_task_ready)

    approval_parser = subparsers.add_parser(
        "approval", help="review and decide proposed actions"
    )
    approval_parser.add_argument(
        "--database",
        default="agentforge.db",
        help="SQLite database path (default: agentforge.db)",
    )
    approval_subparsers = approval_parser.add_subparsers(
        dest="approval_command", required=True
    )

    approval_list = approval_subparsers.add_parser("list", help="list approval requests")
    approval_list.add_argument("--pending", action="store_true", help="show pending only")
    approval_list.set_defaults(handler=_run_approval_list)

    approval_show = approval_subparsers.add_parser("show", help="show one approval request")
    approval_show.add_argument("request_id")
    approval_show.set_defaults(handler=_run_approval_show)

    for decision in ("approve", "reject"):
        decision_parser = approval_subparsers.add_parser(
            decision, help=f"{decision} a pending request"
        )
        decision_parser.add_argument("request_id")
        decision_parser.add_argument("--note", default=None)
        decision_parser.set_defaults(handler=_run_approval_decide, decision=decision)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the AgentForge command-line interface."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(args, "handler"):
        return args.handler(args)
    parser.print_help()
    return 0
