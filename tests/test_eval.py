"""Offline tests for scripts/run_test_questions.py: check_scenario against a
session shaped like OpenCode 2.0.26's `opencode session export`, and
compute_metrics on hand-built results. No agent run, no API calls."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import breakdown
import judge
import run_test_questions as rtq

SCENARIO = {
    "id": "QX",
    "question": "Why is the retry limit 3?",
    "tool_calls": ["codebase", "git_history", "design_doc"],
    "escalate": "no",
}


def tool(name, status="completed", **inputs):
    return {"type": "tool", "name": name, "state": {"status": status, "input": inputs}}


def session(*items, cost=0.05, tokens=None):
    """An exported session with one assistant message holding `items`."""
    return {
        "info": {
            "id": "ses_test",
            "cost": cost,
            "tokens": tokens
            or {
                "input": 100,
                "output": 20,
                "reasoning": 5,
                "cache": {"read": 1000, "write": 0},
            },
            "time": {"created": 1_000_000, "updated": 1_042_500},
        },
        "messages": [
            {"type": "user", "text": SCENARIO["question"]},
            {"type": "assistant", "content": list(items)},
        ],
    }


def submit(confidence, *source_types, status="completed"):
    sources = [{"type": t, "detail": f"{t} evidence"} for t in source_types]
    return tool(
        "answer-gate_submit_answer",
        status=status,
        question=SCENARIO["question"],
        answer="...",
        confidence=confidence,
        sources=sources,
    )


def run(monkeypatch, exported, scenario=SCENARIO):
    monkeypatch.setattr(rtq, "run_and_export", lambda question: exported)
    return rtq.check_scenario(scenario)


def test_a_confident_answer_from_two_source_types_passes(monkeypatch):
    result = run(
        monkeypatch,
        session(
            tool("execute"),  # OpenCode's own tool: not counted
            tool("codebase-search_search_code", pattern="RETRY"),
            tool("git-history-search_search_commits", query="RETRY"),
            submit("high", "codebase", "git_history"),
        ),
    )
    assert result["actual_types"] == ["codebase", "git_history"]
    assert result["types_cover_required"] is True
    assert result["submitted_answer"] is True
    assert result["actual_escalate"] == "no"
    assert result["escalate_match"] is True
    assert result["latency_s"] == 42.5
    assert result["tool_call_count"] == 3
    assert result["unretrieved_citations"] == []


def test_the_last_accepted_submit_answer_decides_and_rejections_are_counted(
    monkeypatch,
):
    result = run(
        monkeypatch,
        session(
            tool("codebase-search_search_code", pattern="RETRY"),
            tool("git-history-search_blame_line", file_path="a.py", line_number=1),
            submit("high", "codebase", status="error"),  # rejected by the gate
            submit("high", "codebase", "git_history"),
            submit("low", "codebase", status="error"),  # rejected, ignored
        ),
    )
    assert result["submit_answer_calls"] == 3
    assert result["submit_answer_rejections"] == 2
    assert result["actual_escalate"] == "no"


def test_low_confidence_maps_to_an_escalation(monkeypatch):
    escalating = {**SCENARIO, "escalate": "yes"}
    result = run(
        monkeypatch,
        session(
            tool("codebase-search_search_code", pattern="x"),
            tool("design-doc-search_search_docs", query="x"),
            submit("low", "codebase"),
        ),
        escalating,
    )
    assert result["actual_escalate"] == "yes"
    assert result["escalate_match"] is True


def test_a_search_call_that_errored_does_not_count_as_a_source(monkeypatch):
    result = run(
        monkeypatch,
        session(
            tool("codebase-search_search_code", pattern="x"),
            tool("git-history-search_blame_line", status="error", file_path="a.py"),
            submit("low", "codebase"),
        ),
    )
    assert result["actual_types"] == ["codebase"]
    assert result["types_cover_required"] is False


def test_a_citation_of_a_source_type_never_retrieved_is_flagged(monkeypatch):
    result = run(
        monkeypatch,
        session(
            tool("codebase-search_search_code", pattern="x"),
            tool("codebase-search_query_code", query="(comment) @c"),
            submit("high", "codebase", "design_doc"),
        ),
    )
    assert result["cited_types"] == ["codebase", "design_doc"]
    assert result["unretrieved_citations"] == ["design_doc"]


def test_no_accepted_answer_means_no_confidence(monkeypatch):
    result = run(
        monkeypatch,
        session(
            tool("codebase-search_search_code", pattern="x"),
            submit("high", "codebase", status="error"),
        ),
    )
    assert result["submitted_answer"] is False
    assert result["actual_escalate"] is None
    assert result["escalate_match"] is False


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        ({"input": 100, "output": 20, "reasoning": 5, "cache": {"read": 900}}, 125),
        ({"total": 77, "input": 1}, 77),
        (300, 300),
        (None, 0),
    ],
)
def test_total_tokens_matches_langfuses_total(tokens, expected):
    assert rtq.total_tokens(tokens) == expected


def result_row(expected, actual, passed=True, **overrides):
    row = {
        "submitted_answer": actual is not None,
        "types_cover_required": passed,
        "escalate_match": expected == actual,
        "over_fetched": [],
        "submit_answer_rejections": 0,
        "unretrieved_citations": [],
        "cost_usd": 0.1,
        "tokens": {"input": 10, "output": 5, "reasoning": 0},
        "latency_s": 30.0,
        "expected_escalate": expected,
        "actual_escalate": actual,
    }
    return {**row, **overrides}


def test_compute_metrics_sums_and_scores_escalation():
    metrics = rtq.compute_metrics(
        [
            result_row("no", "no", submit_answer_rejections=1),
            result_row("yes", "yes", over_fetched=["web"]),
            result_row("no", "yes"),  # escalated when it didn't need to: fp
            result_row("yes", "no"),  # missed escalation: fn, the severe case
            result_row("yes", None, passed=False, submit_answer_rejections=2),
        ]
    )
    assert metrics["total_scenarios"] == 5
    assert metrics["passed"] == 2
    assert metrics["submit_answer_rate"] == 0.8
    assert metrics["required_evidence_coverage_rate"] == 0.8
    assert metrics["over_fetched_count"] == 1
    # Only rejections on the way to an accepted answer.
    assert metrics["gate_rejections_before_success"] == 1
    assert metrics["total_cost_usd"] == pytest.approx(0.5)
    assert metrics["total_tokens"] == 75
    assert metrics["total_latency_s"] == 150.0
    assert metrics["avg_latency_s"] == 30.0
    # tp=1, fp=1, fn=2 (the missing submission counts as not escalating).
    assert metrics["escalation"]["precision"] == 0.5
    assert metrics["escalation"]["recall"] == pytest.approx(1 / 3)
    assert metrics["escalation"]["missed_escalations"] == 2


def test_compute_metrics_reports_undefined_precision_and_recall_as_none():
    metrics = rtq.compute_metrics([result_row("no", "no")])
    assert metrics["escalation"]["precision"] is None
    assert metrics["escalation"]["recall"] is None
    assert metrics["escalation"]["missed_escalations"] == 0


def test_a_crashed_run_is_scored_as_a_failure():
    row = rtq.failed_scenario(SCENARIO, TimeoutError("timed out after 300 seconds"))
    metrics = rtq.compute_metrics([row])
    assert metrics["passed"] == 0
    assert "timed out" in row["error"]


# --- per-search-type breakdown and judge ------------------------------------


def timed_tool(name, ran, completed, status="completed"):
    item = tool(name, status=status)
    item["time"] = {"created": ran, "ran": ran, "completed": completed}
    return item


def test_breakdown_splits_step_cost_and_sums_tool_time():
    exported = {
        "messages": [
            {
                "type": "assistant",
                "cost": 0.01,
                "content": [timed_tool("execute", 0, 10)],
            },
            {
                "type": "assistant",
                "cost": 0.04,
                "content": [
                    timed_tool("codebase-search_search_code", 0, 500),
                    timed_tool("git-history-search_blame_line", 0, 250, status="error"),
                ],
            },
            {
                "type": "assistant",
                "cost": 0.02,
                "content": [timed_tool("answer-gate_submit_answer", 0, 30)],
            },
            {"type": "assistant", "cost": 0.005, "content": [{"type": "text"}]},
        ]
    }
    rows = breakdown.search_type_breakdown([exported])
    assert list(rows) == [
        "codebase",
        "git_history",
        "answer gate",
        "opencode tools",
        "final reply",
    ]
    assert rows["codebase"] == {
        "calls": 1,
        "errors": 0,
        "tool_time_s": 0.5,
        "step_cost_usd": pytest.approx(0.02),
    }
    assert rows["git_history"]["errors"] == 1
    assert rows["git_history"]["step_cost_usd"] == pytest.approx(0.02)
    assert rows["opencode tools"]["calls"] == 1
    assert rows["final reply"]["step_cost_usd"] == pytest.approx(0.005)


class FakeCompletions:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = type("M", (), {"content": self.content})
        choice = type("C", (), {"message": message})
        return type("R", (), {"choices": [choice]})


def fake_client(content):
    completions = FakeCompletions(content)
    chat = type("Chat", (), {"completions": completions})
    return type("Client", (), {"chat": chat})(), completions


def test_judge_returns_the_models_verdict_and_sends_the_reference():
    client, completions = fake_client(
        '{"verdict": "correct", "reason": "Same reason."}'
    )
    grade = judge.judge_answer(
        question="Why 3?",
        expected_answer="Because of X.",
        answer="Because of X.",
        confidence="high",
        client=client,
    )
    assert grade == {"verdict": "correct", "reason": "Same reason."}
    prompt = completions.calls[0]["messages"][1]["content"]
    assert "Because of X." in prompt and "Confidence: high" in prompt


@pytest.mark.parametrize("content", ["not json", '{"verdict": "maybe", "reason": ""}'])
def test_judge_reports_an_unusable_reply_as_an_error(content):
    client, _ = fake_client(content)
    grade = judge.judge_answer("Q", "ref", "ans", "high", client=client)
    assert grade["verdict"] == "error"


def test_graded_answers_are_counted_but_do_not_change_pass_fail():
    rows = [
        result_row("no", "no", judge={"verdict": "correct", "reason": ""}),
        result_row("no", "no", judge={"verdict": "incorrect", "reason": ""}),
        result_row("no", "no", judge={"verdict": "error", "reason": "timeout"}),
        result_row("yes", None, passed=False, judge=None),
    ]
    metrics = rtq.compute_metrics(rows)
    assert metrics["passed"] == 3
    assert metrics["answers_graded"] == 2
    assert metrics["answers_graded_correct"] == 1


def test_rescore_rebuilds_results_from_saved_sessions(tmp_path, monkeypatch):
    saved = session(
        tool("codebase-search_search_code", pattern="x"),
        tool("git-history-search_search_commits", query="x"),
        submit("high", "codebase", "git_history"),
    )
    path = tmp_path / "run.json"
    path.write_text(json.dumps({"results": [{"id": "QX", "session": saved}]}))
    monkeypatch.setattr(rtq, "run_and_export", lambda q: pytest.fail("ran the agent"))
    [result] = rtq.rescore(path, [SCENARIO])
    assert result["actual_types"] == ["codebase", "git_history"]
    assert result["final_answer"] == "..."
