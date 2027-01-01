from agentforge.validation import load_role_prompt, validate_roles


def test_all_role_prompts_are_loaded_from_toml() -> None:
    assert validate_roles("roles") == []
    for role in (
        "orchestrator",
        "researcher",
        "architect",
        "developer",
        "debugger",
        "security",
        "reviewer",
        "documentation",
        "qa",
    ):
        assert load_role_prompt(role).strip()
