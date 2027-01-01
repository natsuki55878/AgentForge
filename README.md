# AgentForge

**A small, inspectable foundation for experimenting with multi-agent software engineering workflows.**

AgentForge is an open-source Python project intended to explore how specialized agents can collaborate on software-engineering tasks. The project is being developed incrementally, with explicit verification and human review.

> **Project status:** early development. Phases 1–6 provide nine declarative role specifications, a validator, a configurable OpenAI-compatible chat model client, SQLite-backed task state, a human approval-request mechanism, and a bounded Orchestrator → Developer → Reviewer → QA workflow. The workflow proposes a patch and records independent review reports; it does not apply patches or execute code. Sandboxing and OpenHands integration are not implemented.

## Current capabilities

- Installable Python package and `agentforge --version`.
- Nine TOML role specifications in `roles/`, checked by `agentforge validate`.
- Configurable OpenAI-compatible text chat client. A real endpoint call is optional.
- SQLite task storage with dependency validation and ready-task discovery.
- Persistent human approval requests with explicit approve/reject decisions and a fail-closed check.
- Four-role workflow: Orchestrator defines an assignment and acceptance criteria, Developer proposes a patch, Reviewer independently checks correctness and scope, and QA assesses the patch and review report.
- Persistent workflow history, proposed patch, and QA report.
- Automated tests and lint/format checks in GitHub Actions.

The workflow does not edit repository files, apply patches, run tests, or execute generated code. Reviewer and QA assess the proposal based on supplied context and must not claim runtime verification. A passing QA verdict cannot override unresolved Reviewer-required changes.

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

## Run the four-role workflow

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

The workflow makes four sequential model calls:

1. **Orchestrator:** returns a bounded assignment and acceptance criteria.
2. **Developer:** returns a summary, changed-file list, and proposed unified diff or illustrative patch.
3. **Reviewer:** independently checks correctness, edge cases, maintainability, scope, and evidence. It returns findings, required changes, and a verdict.
4. **QA:** assesses the patch against the criteria and considers the Reviewer report.

The command prints the proposed patch, Reviewer findings and required changes, and QA findings. A completed workflow requires both Reviewer and QA to return `pass` with no unresolved required changes. This is still model-based review, not proof that tests were run or that the patch was applied. The workflow records its run history in SQLite. The Python API exposes `WorkflowRunner.run()`, `get_run()`, `list_runs()`, `reviewer_report`, and `qa_report`.

Example with a fake model in tests:

```python
from agentforge.workflow import WorkflowRunner

# Supply an object with complete(messages) -> JSON text.
with WorkflowRunner(model, "agentforge.db") as workflow:
    result = workflow.run("Fix the off-by-one bug in example.py")
    print(result.proposed_patch)
    print(result.qa_report)
```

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
6. **First workflow:** Orchestrator → Developer → QA, with a proposed patch and model-based QA report. No patch application or code execution.\n7. **Additional agents:** Reviewer has been added as an independent gate before QA. Further roles are introduced and evaluated incrementally.
7. **Additional agents:** introduce and evaluate roles incrementally.
8. **Isolation and OpenHands:** sandboxed execution and a verified OpenHands adapter.
9. **Evaluation:** reproducible single-agent versus team benchmarks.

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
