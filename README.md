# AgentForge

**A small, inspectable foundation for experimenting with multi-agent software engineering workflows.**

AgentForge is an open-source Python project intended to explore how specialized agents can collaborate on software-engineering tasks. The project is being developed incrementally, with explicit verification and human review.

> **Project status:** early development. Phases 1–2 provide nine declarative role specifications, a validator, and a configurable OpenAI-compatible chat model client. The agents are not orchestrated or executable as a team yet; task persistence, approval gates, sandboxing, and OpenHands integration are not implemented.

## Current capabilities

- Installable Python package.
- `agentforge --version` command.
- Nine TOML role specifications in `roles/`.
- `agentforge validate` checks required role files, fields, types, and handoff references.
- Automated tests and lint/format checks in GitHub Actions.

Role specifications describe intended responsibilities and boundaries. They do not grant permissions or execute actions.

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

Validate the default `roles/` directory:

```bash
agentforge validate
```

Or specify another directory:

```bash
agentforge validate path/to/roles
```

The command exits with status `0` when all nine required role files are valid and non-zero when errors are found.

## Development checks

Run the same checks used by CI:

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

Contributions are welcome. Keep changes focused, include tests where appropriate, and report exactly which checks you ran.

## License

AgentForge is licensed under the MIT License. See [LICENSE](LICENSE).
