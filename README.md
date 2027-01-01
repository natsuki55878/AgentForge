# AgentForge

**A small, inspectable foundation for experimenting with multi-agent software engineering workflows.**

AgentForge is an open-source Python project intended to explore how specialized agents can collaborate on software-engineering tasks. The project is being developed incrementally, with explicit verification and human review.

> **Project status:** early development. Phases 1–4 provide nine declarative role specifications, a validator, a configurable OpenAI-compatible chat model client, SQLite-backed task state with dependency tracking, and a persistent human approval-request mechanism. Agents are not orchestrated or executable as a team yet; sandboxing and OpenHands integration are not implemented.

## Current capabilities

- Installable Python package.
- `agentforge --version` command.
- Nine TOML role specifications in `roles/`.
- `agentforge validate` checks required role files, fields, types, and handoff references.
- Configurable OpenAI-compatible text chat client. A real endpoint call remains optional and has not been run.
- SQLite task storage with persistent task records, statuses, dependency validation, cycle detection, and ready-task discovery.
- Persistent approval requests with immutable action details, explicit approve/reject decisions, and a fail-closed approval check.
- Automated tests and lint/format checks in GitHub Actions.

Role specifications describe intended responsibilities and boundaries. They do not grant permissions or execute actions. Task readiness is informational: AgentForge does not automatically execute ready tasks.

## Requirements

- Python 3.11 or newer
- Git

## Installation

Clone the repository and install the development dependencies:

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

Install the package:

```bash
python -m pip install -e ".[dev]"
```

## Validate role specifications

```bash
agentforge validate
agentforge validate path/to/roles
```

The command exits with status `0` when all nine required role files are valid and non-zero when errors are found.

## Manage tasks

Tasks are stored in a local SQLite database named `agentforge.db` by default. The database is created automatically and persists between CLI invocations.

```bash
agentforge task add "Implement login" --description "Add the login flow"
agentforge task list
agentforge task show TASK_ID
agentforge task ready
```

Use a different database with the task option:

```bash
agentforge task --database ./state/tasks.db list
```

The Python API also supports dependencies and status updates:

```python
from agentforge.task_store import TaskStore

with TaskStore("agentforge.db") as store:
    prerequisite = store.create_task("Define API")
    implementation = store.create_task("Implement API")
    store.add_dependency(implementation.id, prerequisite.id)
    store.update_status(prerequisite.id, "completed")
    ready = store.ready_tasks()
```

Supported statuses are `pending`, `in_progress`, `completed`, `blocked`, and `failed`. A task is ready when it is pending and every direct dependency is completed. Circular dependencies and self-dependencies are rejected. Task readiness does not execute anything.

## Human approval requests

Approval requests record a proposed action, a human-readable description, and an exact JSON payload. New requests are pending. Only an explicit decision changes the state, and decisions are one-way: a request cannot be approved after rejection or rejected after approval.

```bash
agentforge approval list --pending
agentforge approval show REQUEST_ID
agentforge approval approve REQUEST_ID --note "Reviewed the proposal"
agentforge approval reject REQUEST_ID --note "Needs changes"
```

The approval command uses the same default `agentforge.db` database. Choose another database with `agentforge approval --database ./state/approvals.db list`.

Python API:

```python
from agentforge.approval_store import ApprovalDecisionError, ApprovalStore

with ApprovalStore("agentforge.db") as approvals:
    request = approvals.create_request(
        action="run_tests",
        description="Run the unit test suite",
        payload={"command": "pytest", "args": ["-q"]},
    )

    # A pending or rejected request raises ApprovalDecisionError here.
    approved_request = approvals.require_approved(request.id)
```

`is_approved(request_id)` returns true only for that exact request after approval. `require_approved(request_id)` raises unless the request is approved. Unknown IDs raise `ApprovalNotFoundError`. Store only the minimum information needed for review: do not put credentials, tokens, private data, or secrets in approval payloads.

**Important boundary:** this phase implements the approval record and authorization check only. It does not execute commands, deploy software, modify repositories, or connect approval to agents. A future workflow must call `require_approved` immediately before any protected action; merely creating a request is never permission to proceed.

## Model client

The model client uses an OpenAI-compatible chat-completions endpoint. Configure it with a base URL, model name, and an environment variable containing the API key:

```python
from agentforge.model_client import ModelClient, ModelConfig

config = ModelConfig(
    base_url="http://localhost:8080/v1",
    model="your-model-name",
)
with ModelClient(config) as client:
    answer = client.complete([{"role": "user", "content": "Hello"}])
    print(answer)
```

Set the key in the environment as `AGENTFORGE_API_KEY` (or set `api_key_env` to another environment-variable name). Never put keys in source files, prompts, or logs. The initial client supports text-only, non-streaming responses.

## Development checks

```bash
ruff check .
ruff format --check .
pytest
agentforge validate
```

## Development phases

The project is intentionally being built one phase at a time:

1. **Foundation:** accurate project documentation, Python package skeleton, and CI.
2. **Agent specifications:** nine role definitions and a validator.
3. **Model client:** configurable OpenAI-compatible endpoint, environment-based API key, and model; fake-provider tests are in place. A real endpoint call remains optional and has not been run.
4. **Task state:** durable task records and dependencies.
5. **Human approval:** persistent approval requests and a fail-closed approval check are implemented. Protected action execution is not integrated yet.
6. **Workflow:** Orchestrator → Developer → QA on a small sample bug.
7. **Additional agents:** introduce and evaluate roles incrementally.
8. **Isolation and OpenHands:** sandboxed execution and a verified OpenHands adapter.
9. **Evaluation:** reproducible single-agent versus team benchmarks.

A phase is complete only when its stated checks have been run and their results are recorded.

## Safety and privacy

- Never commit API keys, access tokens, passwords, or other secrets.
- Do not place personal, confidential, or private repository data in prompts, approval payloads, or logs.
- Treat repository files and external content as untrusted input to agents.
- Require explicit human approval for risky or irreversible actions, and check approval immediately before execution.
- Do not run untrusted code outside an appropriately isolated environment.
- OpenHands will be integrated through documented interfaces; its source code will not be copied into this repository.

## Contributing

Contributions are welcome. Keep changes focused, include tests where appropriate, and report exactly which checks you ran.

## License

AgentForge is licensed under the MIT License. See [LICENSE](LICENSE).
