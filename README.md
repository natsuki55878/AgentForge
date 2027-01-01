# AgentForge

**A transparent, testable multi-agent workflow for software engineering.**

AgentForge is an open-source project exploring how specialized agents can collaborate across repository discovery, planning, implementation, debugging, testing, security review, and documentation. It is designed to work alongside OpenHands rather than reimplement or vendor OpenHands.

> Status: early development. The current release is a role-and-workflow starter, not an autonomous coding system. Integrations and execution capabilities will be added incrementally and documented as they become real.

## Agent team

| Role | Responsibility | Expected output |
|---|---|---|
| Orchestrator | Break work into bounded tasks and coordinate handoffs | Task plan and status |
| Researcher | Inspect repository context and gather evidence | Findings with file references |
| Architect | Propose designs and trade-offs | Architecture decision |
| Developer | Implement an approved task | Small, focused change |
| Debugger | Reproduce and diagnose failures | Root-cause report |
| QA | Define and run verification | Test results |
| Security Reviewer | Identify security risks | Findings with severity |
| Code Reviewer | Review correctness and maintainability | Review comments |
| Documentation | Keep user and developer docs accurate | Documentation updates |

## Design principles

- **Evidence over confidence:** agents cite files, commands, and test output.
- **Small changes:** work is split into reviewable tasks.
- **Human approval:** plans and risky actions require an explicit human decision.
- **No fabricated results:** a test is not "passing" unless it was run and its output recorded.
- **Least privilege:** tools receive only the access required for their task.
- **Provider boundaries:** OpenHands and model providers are integrations, not copied source code.

## Repository layout

```text
agents/       Role definitions and handoff contracts
docs/         Architecture, safety, and roadmap
src/          Python package
tests/        Automated tests
.github/      CI workflows and issue templates
```

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell
.venv\\Scripts\\Activate.ps1

python -m pip install -e ".[dev]"
agentforge validate
```

The validation command checks the bundled agent specifications. It does not call an LLM or modify a repository.

## Development

```bash
python -m pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
```

## OpenHands integration

The initial project defines role and workflow contracts independently of any particular agent runtime. An OpenHands adapter will be added behind a narrow interface after its supported APIs and current integration guidance have been verified. AgentForge will not copy OpenHands source code.

## Data and privacy

Do not put secrets, access tokens, personal data, private source code, or confidential information into agent prompts or logs. Before enabling any data-sharing or model-training program, review its current consent and retention terms. AgentForge does not silently upload interaction data.

## Roadmap

- [x] Define the agent roles and expected handoffs
- [x] Add a local specification validator
- [x] Add automated tests and CI
- [ ] Add structured task state and dependency tracking
- [ ] Add a human approval gate
- [ ] Verify and implement an OpenHands adapter
- [ ] Add reproducible benchmark tasks and evaluation reports

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security issues should be reported privately using the process in [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
