"""Tests for the optional search budget shared by the search servers."""

from pathlib import Path

import pytest

from tools.answer_gate import server as gate_server
from tools.codebase_search import server as codebase_server
from tools.shared import budget

SAMPLE_REPO = Path(__file__).resolve().parents[1] / "starter_bundle" / "sample_repo"
ASK = {"sub_question": "Where is it?", "rationale": "Testing the budget."}


@pytest.fixture(autouse=True)
def counters(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "BUDGET_DIR", tmp_path / "search_budget")


def test_no_budget_means_no_cap(monkeypatch):
    monkeypatch.delenv("ONBOARDING_SEARCH_BUDGET", raising=False)
    for _ in range(50):
        budget.charge_search("search_code")


def test_calls_past_the_budget_are_refused(monkeypatch):
    monkeypatch.setenv("ONBOARDING_SEARCH_BUDGET", "2")
    budget.charge_search("search_code")
    budget.charge_search("blame_line")
    with pytest.raises(ValueError, match="Search budget used up.*submit_answer"):
        budget.charge_search("search_docs")


def test_each_investigation_has_its_own_counter(monkeypatch):
    monkeypatch.setenv("ONBOARDING_SEARCH_BUDGET", "1")
    monkeypatch.setattr(budget.os, "getppid", lambda: 1111)
    budget.charge_search("search_code")
    monkeypatch.setattr(budget.os, "getppid", lambda: 2222)
    budget.charge_search("search_code")  # a different investigation
    with pytest.raises(ValueError):
        budget.charge_search("search_code")


@pytest.mark.parametrize("value", ["0", "", "not a number", "-3"])
def test_an_unset_or_invalid_budget_is_off(monkeypatch, value):
    monkeypatch.setenv("ONBOARDING_SEARCH_BUDGET", value)
    assert budget.search_budget() == 0


def test_the_search_tools_enforce_it_and_submit_answer_does_not(monkeypatch):
    monkeypatch.setenv("ONBOARDING_SEARCH_BUDGET", "1")
    codebase_server.search_code(**ASK, pattern="MAX_ROWS", path=str(SAMPLE_REPO))
    with pytest.raises(ValueError, match="Search budget used up"):
        codebase_server.query_code(
            **ASK, query="(function_definition) @def", path=str(SAMPLE_REPO)
        )
    result = gate_server.submit_answer(
        question="Why?",
        answer="Not established.",
        confidence="low",
        sources=[{"type": "codebase", "detail": "reader.py:8"}],
        escalation_reason="Ran out of search budget before finding a stated reason.",
    )
    assert result["escalated"] is True
