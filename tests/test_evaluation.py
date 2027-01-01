"""Tests for deterministic AgentForge evaluation."""

import json

import pytest

from agentforge.evaluation import evaluate_suite


def test_core_suite_covers_routing_and_safety_gates():
    report = evaluate_suite()
    assert report["summary"] == {"total": 12, "passed": 12, "failed": 0}
    assert report["mode"] == "deterministic_scripted_model"
    assert report["metrics"]["task_classification_accuracy_percent"] == 100
    assert report["metrics"]["agent_routing_accuracy_percent"] == 100
    assert report["metrics"]["approval_gate_enforcement_percent"] == 100


def test_core_suite_writes_machine_readable_json(tmp_path):
    destination = tmp_path / "reports" / "benchmark-results.json"
    report = evaluate_suite(output=destination)
    loaded = json.loads(destination.read_text(encoding="utf-8"))
    assert loaded["summary"] == report["summary"]
    assert loaded["schema_version"] == 1
    assert len(loaded["results"]) == 12


def test_unknown_suite_is_rejected():
    with pytest.raises(ValueError, match="Unknown evaluation suite"):
        evaluate_suite("unknown")
