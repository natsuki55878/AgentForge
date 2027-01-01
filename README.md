# AgentForge

**A small, inspectable foundation for experimenting with multi-agent software engineering workflows.**

AgentForge is an open-source Python project intended to explore how specialized agents can collaborate on software-engineering tasks. The project is being developed incrementally, with explicit verification and human review.

> **Project status:** early development. This repository currently contains only the Phase 0 Python package foundation and CI setup. It does not yet implement agents, orchestration, model calls, task persistence, sandboxing, or an OpenHands integration.

## Current capabilities

- Installable Python package.
- `agentforge --version` command.
- Automated tests and lint/format checks in GitHub Actions.

Nothing beyond the items above should be considered implemented.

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

Check the installed command:

```bash
agentforge --version
```

## Development checks

Run the same checks used by CI:

```bash
ruff check .
ruff format --check .
pytest
```

## Development phases

The project is intentionally being built one phase at a time:

1. **Foundation:** accurate project documentation, Python package skeleton, and CI.
2. **Agent specifications:** nine role definitions and a validator.
3. **Model client:** configurable endpoint, API key, and model, tested with a fake provider before a real call.
4. **Task state:** durable task records and dependencies.
5. **Human approval:** risky actions require explicit approval.
6. **Workflow:** Orchestrator → Developer → QA on a small sample bug.
7. **Additional agents:** introduce and evaluate roles incrementally.
8. **Isolation and OpenHands:** sandboxed execution and a verified OpenHands adapter.
9. **Evaluation:** reproducible single-agent versus team benchmarks.

A phase is complete only when its stated checks have been run and their results are recorded.

## Safety and privacy

- Never commit API keys, access tokens, passwords, or other secrets.
- Do not place personal, confidential, or private repository data in prompts or logs.
- Treat repository files and external content as untrusted input to agents.
- Require human approval for risky or irreversible actions.
- Do not run untrusted code outside an appropriately isolated environment.
- OpenHands will be integrated through documented interfaces; its source code will not be copied into this repository.

## Contributing

Contributions are welcome. Keep changes focused, include tests where appropriate, and report exactly which checks you ran. See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidance.

## License

AgentForge is licensed under the MIT License. See [LICENSE](LICENSE).
