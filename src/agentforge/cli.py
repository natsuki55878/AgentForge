"""Command-line entry point for AgentForge."""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence

from agentforge import __version__
from agentforge.approval_store import (
    ApprovalDecisionError,
    ApprovalNotFoundError,
    ApprovalStore,
)
from agentforge.evaluation import evaluate_suite
from agentforge.model_client import ModelClient, ModelClientError, ModelConfig
from agentforge.task_store import TaskNotFoundError, TaskStore
from agentforge.validation import REQUIRED_ROLE_IDS, validate_roles
from agentforge.workflow import WorkflowError, WorkflowRunner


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


def _run_workflow(args: argparse.Namespace) -> int:
    base_url = args.base_url or os.environ.get("AGENTFORGE_BASE_URL", "http://localhost:8080/v1")
    model_name = args.model or os.environ.get("AGENTFORGE_MODEL", "")
    if not model_name:
        print("Set --model or AGENTFORGE_MODEL before running a workflow.")
        return 2
    config = ModelConfig(
        base_url=base_url,
        model=model_name,
        api_key_env=args.api_key_env,
        timeout_seconds=args.timeout,
    )
    try:
        with ModelClient(config) as model:
            with WorkflowRunner(model, args.database) as runner:
                result = runner.run(args.task, repo=args.repo)
    except (ModelClientError, WorkflowError, ValueError) as exc:
        print(f"Workflow failed: {exc}")
        return 1

    print(f"Workflow {result.id}: {result.status}")
    print(f"Task ID: {result.task_id}")
    print(f"Roles: {' -> '.join(step.role for step in result.steps)}")
    if result.researcher_report:
        print(f"Task type: {result.task_type}")
        print("Researcher report:")
        for finding in result.researcher_report["findings"]:
            print(f"- {finding}")
        for recommendation in result.researcher_report["recommendations"]:
            print(f"Recommendation: {recommendation}")
    if result.debugger_report:
        print("Debugger report:")
        print(f"Reproduction assessment: {result.debugger_report['reproduction_assessment']}")
        for hypothesis in result.debugger_report["root_cause_hypotheses"]:
            print(f"Root-cause hypothesis: {hypothesis}")
        print(f"Suggested fix: {result.debugger_report['suggested_fix']}")
        for test in result.debugger_report["regression_tests"]:
            print(f"Regression test: {test}")
    elif result.task_type != "unknown":
        print("Debugger skipped: task is not classified as a bug.")
    if result.architecture:
        print("Architecture proposal:")
        print(result.architecture["design_summary"])
        print(f"Human approval request: {result.approval_request_id}")
    if result.proposed_patch:
        print("Proposed patch (not applied):")
        print(result.proposed_patch)
    else:
        print("No patch proposed yet; workflow is waiting for architecture approval.")
    if result.security_report:
        print("Security report:")
        print(f"Verdict: {result.security_report['verdict']}")
        for finding in result.security_report["findings"]:
            print(f"[{finding['severity']}] {finding['affected_assets']}: {finding['rationale']}")
            print(f"Mitigation: {finding['mitigations']}")
        for change in result.security_report["required_changes"]:
            print(f"Required security change: {change}")
        for limitation in result.security_report["limitations"]:
            print(f"Review limitation: {limitation}")
    if result.reviewer_report:
        print("Reviewer report:")
        print(result.reviewer_report["verdict"])
        for finding in result.reviewer_report["findings"]:
            print(f"- {finding}")
        for change in result.reviewer_report["required_changes"]:
            print(f"Required change: {change}")
    if result.documentation_report:
        print("Documentation report:")
        for update in result.documentation_report["updates"]:
            print(f"Proposed update: {update}")
        for example in result.documentation_report["examples"]:
            print(f"Example: {example}")
        for limitation in result.documentation_report["limitations"]:
            print(f"Limitation: {limitation}")
        for change in result.documentation_report["required_changes"]:
            print(f"Required documentation change: {change}")
    if result.qa_report:
        print("QA report:")
        print(result.qa_report["verdict"])
        for finding in result.qa_report["findings"]:
            print(f"- {finding}")
    return 0 if result.status in {"completed", "awaiting_approval"} else 1


def _run_workflow_resume(args: argparse.Namespace) -> int:
    base_url = args.base_url or os.environ.get("AGENTFORGE_BASE_URL", "http://localhost:8080/v1")
    model_name = args.model or os.environ.get("AGENTFORGE_MODEL", "")
    if not model_name:
        print("Set --model or AGENTFORGE_MODEL before resuming a workflow.")
        return 2
    config = ModelConfig(
        base_url=base_url,
        model=model_name,
        api_key_env=args.api_key_env,
        timeout_seconds=args.timeout,
    )
    try:
        with ModelClient(config) as model:
            with WorkflowRunner(model, args.database) as runner:
                result = runner.resume(args.run_id)
    except (ModelClientError, WorkflowError, ValueError, KeyError) as exc:
        print(f"Workflow resume failed: {exc}")
        return 1

    print(f"Workflow {result.id}: {result.status}")
    print(f"Roles: {' -> '.join(step.role for step in result.steps)}")
    if result.proposed_patch:
        print("Proposed patch (not applied):")
        print(result.proposed_patch)
    if result.security_report:
        print(f"Security: {result.security_report['verdict']}")
        for finding in result.security_report["findings"]:
            print(f"[{finding['severity']}] {finding['affected_assets']}: {finding['rationale']}")
    if result.reviewer_report:
        print(f"Reviewer: {result.reviewer_report['verdict']}")
    if result.documentation_report:
        print(
            f"Documentation: {len(result.documentation_report['updates'])} proposed updates, "
            f"{len(result.documentation_report['required_changes'])} required changes"
        )
    if result.qa_report:
        print(f"QA: {result.qa_report['verdict']}")
    return 0 if result.status == "completed" else 1


def _run_workflow_show(args: argparse.Namespace) -> int:
    try:
        with WorkflowRunner(_NoopModel(), args.database) as runner:
            result = runner.get_run(args.run_id)
    except (KeyError, ValueError) as exc:
        print(f"Workflow lookup failed: {exc}")
        return 1
    print(f"Workflow {result.id}: {result.status}")
    print(f"Task: {result.task}")
    print(f"Task ID: {result.task_id}")
    print(f"Created: {result.created_at}")
    print(f"Completed stages: {', '.join(step.role for step in result.steps) or '(none)'}")
    print(f"Architecture approval: {result.approval_request_id or '(not created)'}")
    return 0


def _run_workflow_events(args: argparse.Namespace) -> int:
    try:
        with WorkflowRunner(_NoopModel(), args.database) as runner:
            events = runner.list_events(args.run_id)
    except (KeyError, ValueError) as exc:
        print(f"Workflow event lookup failed: {exc}")
        return 1
    if not events:
        print("No workflow events found.")
        return 0
    for event in events:
        print(
            f"{event.occurred_at}  {event.event_type}  "
            f"stage={event.stage} status={event.status} metadata={event.metadata}"
        )
    return 0


class _NoopModel:
    """Model placeholder for read-only workflow inspection commands."""

    def complete(self, messages: list[dict[str, str]]) -> str:
        raise RuntimeError("Read-only workflow command unexpectedly requested a model call")


def _run_workflow_recover(args: argparse.Namespace) -> int:
    base_url = args.base_url or os.environ.get("AGENTFORGE_BASE_URL", "http://localhost:8080/v1")
    model_name = args.model or os.environ.get("AGENTFORGE_MODEL", "")
    if not model_name:
        print("Set --model or AGENTFORGE_MODEL before recovering a workflow.")
        return 2
    config = ModelConfig(
        base_url=base_url,
        model=model_name,
        api_key_env=args.api_key_env,
        timeout_seconds=args.timeout,
    )
    try:
        with ModelClient(config) as model:
            with WorkflowRunner(model, args.database) as runner:
                result = runner.recover(args.run_id)
    except (ModelClientError, WorkflowError, ValueError, KeyError) as exc:
        print(f"Workflow recovery failed: {exc}")
        return 1
    print(f"Workflow {result.id}: {result.status}")
    print(f"Completed stages: {', '.join(step.role for step in result.steps)}")
    return 0 if result.status == "completed" else 1


def _run_evaluate(args: argparse.Namespace) -> int:
    try:
        report = evaluate_suite(args.suite, args.output)
    except (OSError, ValueError) as exc:
        print(f"Evaluation failed: {exc}")
        return 1
    summary = report["summary"]
    print(f"Evaluation suite '{report['suite']}': {summary['passed']}/{summary['total']} passed")
    for name, value in report["metrics"].items():
        print(f"{name}: {value}")
    if args.output:
        print(f"JSON report: {args.output}")
    for result in report["results"]:
        status = "PASS" if result["passed"] else "FAIL"
        print(f"[{status}] {result['case_id']}: {result['actual']}")
    return 0 if summary["failed"] == 0 else 1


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

    approval_parser = subparsers.add_parser("approval", help="review and decide proposed actions")
    approval_parser.add_argument(
        "--database",
        default="agentforge.db",
        help="SQLite database path (default: agentforge.db)",
    )
    approval_subparsers = approval_parser.add_subparsers(dest="approval_command", required=True)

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

    evaluate_parser = subparsers.add_parser(
        "evaluate",
        help="run deterministic offline workflow benchmarks",
    )
    evaluate_parser.add_argument(
        "--suite",
        choices=("core",),
        default="core",
        help="evaluation suite to run (default: core)",
    )
    evaluate_parser.add_argument(
        "--output",
        default=None,
        help="optional path for a machine-readable JSON report",
    )
    evaluate_parser.set_defaults(handler=_run_evaluate)

    workflow_parser = subparsers.add_parser(
        "workflow",
        help=(
            "run the Orchestrator -> Researcher -> conditional Debugger -> "
            "Architect -> Developer -> Security -> Reviewer -> Documentation -> QA workflow"
        ),
    )
    workflow_subparsers = workflow_parser.add_subparsers(dest="workflow_command", required=True)
    workflow_run = workflow_subparsers.add_parser(
        "run", help="run the conditional architecture-gated workflow"
    )
    workflow_run.add_argument("task")
    workflow_run.add_argument("--database", default="agentforge.db")
    workflow_run.add_argument("--base-url", default=None)
    workflow_run.add_argument("--model", default=None)
    workflow_run.add_argument("--api-key-env", default="AGENTFORGE_API_KEY")
    workflow_run.add_argument("--timeout", type=float, default=60.0)
    workflow_run.add_argument(\n        "--repo",\n        default=None,\n        help="repository directory to inspect for bounded source context",\n    )
    workflow_run.set_defaults(handler=_run_workflow)

    workflow_resume = workflow_subparsers.add_parser(
        "resume", help="resume a workflow after architecture approval"
    )
    workflow_resume.add_argument("run_id")
    workflow_resume.add_argument("--database", default="agentforge.db")
    workflow_resume.add_argument("--base-url", default=None)
    workflow_resume.add_argument("--model", default=None)
    workflow_resume.add_argument("--api-key-env", default="AGENTFORGE_API_KEY")
    workflow_resume.add_argument("--timeout", type=float, default=60.0)
    workflow_resume.set_defaults(handler=_run_workflow_resume)

    workflow_show = workflow_subparsers.add_parser(
        "show", help="show persisted workflow status and completed stages"
    )
    workflow_show.add_argument("run_id")
    workflow_show.add_argument("--database", default="agentforge.db")
    workflow_show.set_defaults(handler=_run_workflow_show)

    workflow_events = workflow_subparsers.add_parser(
        "events", help="show persisted operational events for a workflow"
    )
    workflow_events.add_argument("run_id")
    workflow_events.add_argument("--database", default="agentforge.db")
    workflow_events.set_defaults(handler=_run_workflow_events)

    workflow_recover = workflow_subparsers.add_parser(
        "recover", help="recover a failed or interrupted approved workflow"
    )
    workflow_recover.add_argument("run_id")
    workflow_recover.add_argument("--database", default="agentforge.db")
    workflow_recover.add_argument("--base-url", default=None)
    workflow_recover.add_argument("--model", default=None)
    workflow_recover.add_argument("--api-key-env", default="AGENTFORGE_API_KEY")
    workflow_recover.add_argument("--timeout", type=float, default=60.0)
    workflow_recover.set_defaults(handler=_run_workflow_recover)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the AgentForge command-line interface."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(args, "handler"):
        return args.handler(args)
    parser.print_help()
    return 0
