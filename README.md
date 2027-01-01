# AgentForge

**A small, inspectable foundation for experimenting with multi-agent software engineering workflows.**

AgentForge is an open-source Python project intended to explore how specialized agents can collaborate on software-engineering tasks. The project is being developed incrementally, with explicit verification and human review.

> **Project status:** early development. Phases 1–9 provide nine declarative role specifications, a validator, a configurable OpenAI-compatible chat model client, SQLite-backed task state, a human approval-request mechanism, and a bounded Orchestrator → Researcher → conditional Debugger → Architect → Developer → Security → Reviewer → Documentation → QA workflow. The workflow pauses for explicit human approval of the architecture before proposing code; it does not apply patches or execute code. Opt-in sandbox policy, exact-patch execution approval, and an optional OpenHands DockerWorkspace adapter are implemented; actual Docker-backed runs remain opt-in and require a prepared sandbox image.

## Current capabilities

- Installable Python package and `agentforge --version`.
- Nine TOML role specifications in `roles/`, including the authoritative system prompts loaded at runtime and checked by `agentforge validate`.
- Configurable OpenAI-compatible text chat client. A real endpoint call is optional.
- SQLite task storage with dependency validation and ready-task discovery.
- Persistent human approval requests with explicit approve/reject decisions and a fail-closed check.
- Conditional nine-role workflow: Orchestrator classifies the task, Researcher produces findings from supplied context, Debugger diagnoses bug-classified tasks using supplied evidence, Architect proposes a technical design, Developer proposes a patch using the approved design, Security performs a bounded static security review, Reviewer checks correctness and scope, Documentation proposes evidence-grounded updates without editing files, and QA assesses the patch and all review reports.
- Persistent architecture approval gate: the workflow pauses after the Architect stage and resumes only after the exact architecture proposal is explicitly approved.
- Persistent workflow history, proposed patch, Security report, Reviewer report, Documentation report, and QA report.
- Bounded model-request retries for transient provider failures, with authentication and configuration failures never retried.
- Append-only workflow event history and recovery from persisted downstream checkpoints after an interruption.
- Automated tests and lint/format checks in GitHub Actions.

The agent workflow itself does not edit repository files or execute generated code. A separate, opt-in sandbox API can apply an explicitly approved exact patch inside a disposable OpenHands Docker workspace. Security performs model-based static analysis only and does not prove the absence of vulnerabilities. The Architect proposal is saved as a pending approval request and Developer cannot run until that request is approved. Reviewer and QA assess the proposal based on supplied context and must not claim runtime verification. A passing QA verdict cannot override unresolved Reviewer-required changes.

## Requirements

- Python 3.11 or newer
- Git

## Installation

```bash
git clone https://github.com/natsuki55878/AgentForge.git
cd AgentForge
python -m venv .venv
```

Activate the environment:

**Linux/macOS**
```bash
source .venv/bin/activate
```

**Windows PowerShell**
```powershell
.venv\Scripts\Activate.ps1
```

Install:

```bash
python -m pip install -e ".[dev]"
```

## Validate role specifications

```bash
agentforge validate
agentforge validate path/to/roles
```

## Manage tasks

```bash
agentforge task add "Implement login" --description "Add the login flow"
agentforge task list
agentforge task show TASK_ID
agentforge task ready
```

Tasks and workflow history use the local SQLite database `agentforge.db` by default. Use `--database ./state/project.db` to select another database.

## Human approval requests

```bash
agentforge approval list --pending
agentforge approval show REQUEST_ID
agentforge approval approve REQUEST_ID --note "Reviewed the proposal"
agentforge approval reject REQUEST_ID --note "Needs changes"
```

Approval requests record a proposed action and exact JSON payload. Only explicit decisions change their status. The approval mechanism records authorization but does not execute actions. Never store credentials, tokens, private data, or secrets in approval payloads.

## Run the architecture-gated workflow

Configure a model endpoint and API key using environment variables:

**Linux/macOS**
```bash
export AGENTFORGE_BASE_URL="http://localhost:8080/v1"
export AGENTFORGE_MODEL="your-model-name"
export AGENTFORGE_API_KEY="your-api-key"
```

**Windows PowerShell**
```powershell
$env:AGENTFORGE_BASE_URL = "http://localhost:8080/v1"
$env:AGENTFORGE_MODEL = "your-model-name"
$env:AGENTFORGE_API_KEY = "your-api-key"
```

Run a task:

```bash
agentforge workflow run "Fix the off-by-one bug in example.py"
```

Options include `--base-url`, `--model`, `--api-key-env`, `--timeout`, and `--database`. The default endpoint is `http://localhost:8080/v1`; the model name must be supplied with `--model` or `AGENTFORGE_MODEL`. The key is read from `AGENTFORGE_API_KEY` by default.

The workflow starts with three or four model calls and then pauses, depending on task classification:

1. **Orchestrator:** returns a bounded assignment and acceptance criteria.
2. **Researcher:** returns task-relevant findings, recommendations, source references, and open questions based only on supplied context. It does not claim live web research.
3. **Debugger (bug tasks only):** analyses supplied source and sanitized logs, reports root-cause hypotheses, evidence, reproduction assessment, suggested fix, and regression-test recommendations. It does not execute code or claim to reproduce the issue.
4. **Architect:** uses the research report and, when present, the Debugger report to return a technical design with components, interfaces, data flow, implementation steps, trade-offs, and risks.

The command records a pending architecture approval request and prints its ID. Review the design, then explicitly approve or reject that exact request:

```bash
agentforge approval show APPROVAL_REQUEST_ID
agentforge approval approve APPROVAL_REQUEST_ID --note "Architecture reviewed"
# Or reject it:
agentforge approval reject APPROVAL_REQUEST_ID --note "Revise the design"
```

After approval, resume the saved workflow:

```bash
agentforge workflow resume WORKFLOW_RUN_ID
```

Only then do the remaining four model calls run:

5. **Developer:** receives the approved architecture and returns a summary, changed-file list, and proposed unified diff or illustrative patch.
6. **Security:** reviews the proposed patch, architecture, and supplied context. Each finding includes severity, affected assets, rationale, and mitigation. Critical/high findings prevent workflow completion even if later agents return pass.
7. **Reviewer:** independently checks correctness, edge cases, maintainability, scope, and evidence, using the Security report. It returns findings, required changes, and a verdict.
8. **Documentation:** proposes evidence-grounded documentation updates, examples, limitations, consistency checks, and required changes. It does not edit files or claim examples were executed.
9. **QA:** assesses the patch against the criteria and considers Security, Reviewer, and Documentation reports. Unresolved required documentation changes prevent completion.

A pending approval cannot be bypassed by resuming. A rejected proposal marks the workflow rejected and does not invoke Developer. Approval is bound to the workflow ID, task ID, and exact architecture proposal. A completed workflow requires Security, Reviewer, and QA to return `pass`, with no unresolved required changes and no critical/high Security findings. This is model-based design and review, not proof that tests were run or that the patch was applied. Workflow state, approval request, and run history persist in SQLite. The Python API exposes `WorkflowRunner.run()`, `resume()`, `get_run()`, `list_runs()`, `task_type`, `researcher_report`, `debugger_report`, `architecture`, `security_report`, `reviewer_report`, `documentation_report`, and `qa_report`. The Debugger runs only when the Orchestrator classifies the task as a bug; feature, refactor, and maintenance tasks skip it.

Example with a fake model in tests:

```python
from agentforge.workflow import WorkflowRunner

# Supply an object with complete(messages) -> JSON text.
with WorkflowRunner(model, "agentforge.db") as workflow:
    result = workflow.run("Fix the off-by-one bug in example.py")
    print(result.proposed_patch)
    print(result.qa_report)
```

## Repository-aware workflows

Pass a local repository directory to include bounded source context in agent prompts:

```bash
agentforge workflow run "Fix the parser edge case" --repo ./my-project
```

The reader skips VCS and generated directories, symlinks, common credential filenames and extensions, and patterns in the repository's root `.gitignore`. It enforces file-count, per-file, and total-character limits. Repository contents are supplied as untrusted data, not instructions. Context is persisted with the workflow's Orchestrator checkpoint so it is available after architecture approval and resume. This is a best-effort secret exclusion filter, not a guarantee that arbitrary secrets embedded in ordinary source files will be detected; review context before sending private repositories to a model provider.

System prompts are loaded from each `roles/<role>.toml` file's `prompt` field. `agentforge validate` checks that every required role has a non-empty prompt.

## Approved sandbox test execution

Test execution has its own exact-command approval in addition to patch approval. The recommended `run_patch_and_tests_with_approval()` helper verifies both approvals, then asks the backend to apply the approved patch and run the approved test command inside the same disposable sandbox workspace. The optional `OpenHandsDockerBackend.execute_patch_and_tests()` provides this combined path. It does not execute commands on the host. Docker networking is an explicit opt-in, and egress should be restricted separately at the Docker host or firewall. `run_tests_with_approval()` remains available when the sandbox image already contains the candidate changes.

The returned `TestExecutionResult` records whether the patch applied, whether tests actually ran, the command, exit code, stdout, stderr, timeout status, and truncation status. Pass that result to `WorkflowRunner.reassess_qa_with_test_evidence()` to rerun QA with actual sandbox output. A patch-application failure, failed test, or timeout blocks completion even if the model returns a passing QA verdict. Only pass results returned by the sandbox backend into QA.

Example:

```python
from agentforge.approval_store import ApprovalStore
from agentforge.isolation import create_patch_approval
from agentforge.test_runner import (
    create_test_approval,
    run_patch_and_tests_with_approval,
)
from agentforge.workflow import WorkflowRunner

# Create both approval requests, then obtain explicit human approval
# through the approval CLI before executing anything.
with ApprovalStore("agentforge.db") as approvals:
    patch_request = create_patch_approval(
        approvals, workflow_id=workflow_id, patch=approved_patch
    )
    test_request = create_test_approval(
        approvals, workflow_id=workflow_id, command=["python", "-m", "pytest", "-q"]
    )
    print(patch_request.id, test_request.id)

# After both requests are approved:
with ApprovalStore("agentforge.db") as approvals:
    result = run_patch_and_tests_with_approval(
        approvals=approvals,
        patch_approval_request_id=patch_request_id,
        test_approval_request_id=test_request_id,
        workflow_id=workflow_id,
        patch=approved_patch,
        backend=openhands_backend,
        workspace="/workspace",
        command=["python", "-m", "pytest", "-q"],
        network_enabled=True,
    )

with WorkflowRunner(model, "agentforge.db") as workflow:
    final = workflow.reassess_qa_with_test_evidence(workflow_id, result)
```

## Workflow diagnostics and recovery

Inspect a saved workflow and its operational event history:

```bash
agentforge workflow show WORKFLOW_RUN_ID
agentforge workflow events WORKFLOW_RUN_ID
```

Recover a failed or interrupted workflow after confirming that no other process is currently running it:

```bash
agentforge workflow recover WORKFLOW_RUN_ID
```

Recovery requires an existing architecture checkpoint and verifies the original exact-payload approval again. Persisted, validated agent stages are reused rather than repeated. A provider request interrupted before its validated response was saved may be sent again. Runs interrupted before the architecture checkpoint cannot yet be recovered and must be restarted with `workflow run`.

The model client retries connection failures, timeouts, HTTP 408/409/425/429, and server errors using bounded exponential backoff. The default is two retries after the initial request. Configure `ModelConfig.retry_attempts` from 0 to 5 and `retry_backoff_seconds` from 0 to 10 seconds. Authentication, invalid configuration, malformed successful responses, and non-transient provider errors are not retried.

Workflow events store operational metadata only: stage names, event types, statuses, timestamps, and safe counters/error categories. Prompt text, model responses, API keys, and authorization headers are not written to the event log.

## Isolated execution (opt-in)

Sandbox execution is a separate capability from architecture approval. It is disabled by default and requires a second approval request bound to the exact patch bytes and workflow ID.

The Python API is in `agentforge.isolation`: construct `SandboxConfig` with `enabled=True`, create an execution approval with `create_patch_approval()`, obtain a human decision through `ApprovalStore`, then call `SandboxExecutor.execute_approved_patch()`. The backend receives only the validated workspace path, approved patch, timeout, and network policy. No host repository mount or host credentials are supplied by AgentForge.

The optional OpenHands adapter is in `agentforge.openhands_adapter`. OpenHands currently requires Python 3.12+, so install it separately with:

```bash
python -m pip install -e ".[openhands]"
```

AgentForge core continues to support Python 3.11. On Python 3.11 the optional dependency markers skip OpenHands, and adapter use reports a clear compatibility error. The configured Docker image must already contain the target project checkout under the configured container working directory. The adapter mounts no host volumes and forwards no host environment variables. It applies only the approved patch.

**Important isolation limits:** Docker is not a perfect security boundary. The OpenHands adapter requires explicit network opt-in because its agent-server connection uses Docker networking. Restrict container egress at the Docker host/firewall, use disposable images and data, avoid secrets in the image, and do not expose the agent server publicly. Do not treat this adapter as safe for arbitrary hostile workloads without additional hardening. Docker-backed integration tests are not part of ordinary CI.

## Deterministic evaluation

Run the offline scripted benchmark suite without an API key or Docker:

```bash
agentforge evaluate
agentforge evaluate --suite core
agentforge evaluate --output benchmark-results.json
```

The core suite checks task classification, conditional Debugger routing, architecture approval rejection, Security/Reviewer/Documentation/QA blockers, malformed agent output, pending approvals, and exact approval binding. It reports classification, routing, approval-gate and schema-handling metrics, workflow outcome accuracy, model-call count, and local orchestration duration.

These are deterministic workflow-contract tests using scripted model responses. They do not measure real-model reasoning or code quality, do not apply patches, and do not execute generated code. Timing is not provider latency. The JSON report identifies this mode and lists its limitations.

## Model client

The underlying client uses an OpenAI-compatible chat-completions endpoint:

```python
from agentforge.model_client import ModelClient, ModelConfig

config = ModelConfig(
    base_url="http://localhost:8080/v1",
    model="your-model-name",
)
with ModelClient(config) as client:
    answer = client.complete([{"role": "user", "content": "Hello"}])
```

Never put API keys in source files, prompts, or logs. The client supports text-only, non-streaming responses.

## Development checks

```bash
ruff check .
ruff format --check .
pytest
agentforge validate
```

## Development phases

1. **Foundation:** package skeleton, accurate documentation, and CI.
2. **Agent specifications:** nine role definitions and validator.
3. **Model client:** configurable OpenAI-compatible client with fake-provider tests.
4. **Task state:** durable task records and dependencies.
5. **Human approval:** persistent requests and fail-closed approval check.
6. **First workflow:** human-gated Orchestrator → Researcher → conditional Debugger → Architect → Developer → Security → Reviewer → Documentation → QA workflow. No patch application or code execution.
7. **Isolation and OpenHands:** opt-in sandbox boundary, exact-patch execution approval, and optional OpenHands DockerWorkspace adapter.
8. **Evaluation:** reproducible single-agent versus team benchmarks.
9. **Reliability and observability:** bounded model retries, persisted workflow events, and checkpoint-based recovery after downstream interruptions.
10. **Real engineering loop:** repository-aware prompts, TOML-driven role instructions, approval-bound sandbox test execution, and QA reassessment using actual test output. The real-provider trial requires a configured provider credential and prepared sandbox image; no real-model trial is claimed until one has actually run.

## Safety and privacy

- Never commit API keys, access tokens, passwords, or other secrets.
- Do not place personal, confidential, or private repository data in prompts, approval payloads, or logs.
- Treat repository files and external content as untrusted input to agents.
- Do not apply or execute model-generated code without review and an appropriately isolated environment.
- Require explicit human approval for risky or irreversible actions immediately before execution.
- OpenHands will be integrated through documented interfaces; its source code will not be copied into this repository.

## Contributing

Keep changes focused, include tests where appropriate, and report exactly which checks you ran.

## License

AgentForge is licensed under the MIT License. See [LICENSE](LICENSE).
