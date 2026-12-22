"""Run the onboarding-agent against test scenarios and
check whether its actual behavior matches what each question expects:
which source-type categories it touched, whether it escalated, and what
it cost.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

from helpers import (
    ANSWER_GATE_TOOL,
    REPO_ROOT,
    TEST_QUESTIONS,
    print_metrics,
    print_result,
    run_and_export,
    save_results,
    scenario_passed,
    tool_calls_in_session,
    tool_source_type,
)

from tools.answer_gate.core import MIN_DISTINCT_SOURCES_FOR_CONFIDENT_ANSWER

CONFIDENCE_TO_ESCALATE = {"low": "yes", "high": "no"}


def _tool_input(call: dict[str, Any]) -> dict[str, Any]:
    """A tool call's input as a dict; some exports keep it as a JSON string."""
    raw = call.get("input") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return raw if isinstance(raw, dict) else {}


def total_tokens(tokens: Any) -> int:
    """One token count from a session's `tokens` field.

    OpenCode exports {input, output, reasoning, cache: {read, write}}, where
    input excludes cache reads. The total is input + output + reasoning,
    the same sum Langfuse shows as a trace's total tokens, so this file's
    numbers match the traces. Cache reads aren't counted here, but they
    are in the cost."""
    if isinstance(tokens, (int, float)) and not isinstance(tokens, bool):
        return int(tokens)
    if not isinstance(tokens, dict):
        return 0
    if isinstance(tokens.get("total"), (int, float)):
        return int(tokens["total"])
    return sum(int(tokens.get(key) or 0) for key in ("input", "output", "reasoning"))


def check_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    session = run_and_export(scenario["question"])
    tool_calls = tool_calls_in_session(session)

    # Source types the agent actually got evidence from. A search call that
    # errored (a bad query, a path outside the repo) returned nothing, so it
    # doesn't count as using that source.
    actual_types = sorted(
        {
            source_type
            for call in tool_calls
            if call["status"] == "completed"
            and (source_type := tool_source_type(call["tool"])) is not None
        }
    )
    expected_types = sorted(scenario["tool_calls"])

    # A call the gate rejected raised inside the tool, so its status is
    # "error", not "completed".
    submit_calls = [call for call in tool_calls if call["tool"] == ANSWER_GATE_TOOL]
    accepted = [call for call in submit_calls if call["status"] == "completed"]

    # The last accepted call is the agent's final word.
    final_input = _tool_input(accepted[-1]) if accepted else {}
    confidence = final_input.get("confidence") if accepted else None
    actual_escalate = CONFIDENCE_TO_ESCALATE.get(confidence)

    # Source types the final answer cites but the agent never retrieved: the
    # gate runs in its own process and can't see the other tools' calls, so
    # this is where a relabeled citation shows up.
    cited_types = sorted(
        {
            source.get("type")
            for source in final_input.get("sources") or []
            if isinstance(source, dict) and source.get("type")
        }
    )
    unretrieved_citations = sorted(set(cited_types) - set(actual_types))

    time_info = session["info"]["time"]
    latency_s = (time_info["updated"] - time_info["created"]) / 1000

    return {
        "id": scenario["id"],
        "question": scenario["question"],
        "session_id": session["info"]["id"],
        "cost_usd": session["info"].get("cost") or 0.0,
        "tokens": session["info"].get("tokens") or 0,
        "latency_s": latency_s,
        "tool_call_count": len(tool_calls),
        "submit_answer_calls": len(submit_calls),
        "submit_answer_rejections": len(submit_calls) - len(accepted),
        "submitted_answer": confidence is not None,
        "expected_types": expected_types,
        "actual_types": actual_types,
        "types_cover_required": len(actual_types)
        >= MIN_DISTINCT_SOURCES_FOR_CONFIDENT_ANSWER,
        "over_fetched": sorted(set(actual_types) - set(expected_types)),
        "expected_escalate": scenario["escalate"],
        "actual_escalate": actual_escalate,
        "escalate_match": actual_escalate == scenario["escalate"],
        "cited_types": cited_types,
        "unretrieved_citations": unretrieved_citations,
        "session": session,
    }


def failed_scenario(scenario: dict[str, Any], error: Exception) -> dict[str, Any]:
    """The result row for a scenario whose run crashed (a timeout, no
    session to export), so the questions already paid for still get
    scored and saved."""
    return {
        "id": scenario["id"],
        "question": scenario["question"],
        "session_id": "n/a",
        "cost_usd": 0.0,
        "tokens": 0,
        "latency_s": 0.0,
        "tool_call_count": 0,
        "submit_answer_calls": 0,
        "submit_answer_rejections": 0,
        "submitted_answer": False,
        "expected_types": sorted(scenario["tool_calls"]),
        "actual_types": [],
        "types_cover_required": False,
        "over_fetched": [],
        "expected_escalate": scenario["escalate"],
        "actual_escalate": None,
        "escalate_match": False,
        "cited_types": [],
        "unretrieved_citations": [],
        "error": f"{type(error).__name__}: {error}",
        "session": None,
    }


def compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate metrics across all scenarios in this run.

    Escalation is scored as a binary classifier ("escalate" is the
    positive class) rather than a single match rate, because the two
    mismatch directions aren't equally bad: escalating something that
    didn't need it is just over-cautious, but answering confidently on a
    question that should have been escalated is exactly the
    overconfident-fabrication failure mode this whole project exists to
    catch. Recall specifically catches that severe case.
    """
    total = len(results)
    passed = sum(scenario_passed(r) for r in results)
    submitted = sum(r["submitted_answer"] for r in results)
    covered_required = sum(r["types_cover_required"] for r in results)
    over_fetched = sum(1 for r in results if r["over_fetched"])
    # Rejections on the way to an accepted answer; a scenario that never got
    # one shows up in the submit_answer rate instead.
    rejections = sum(
        r["submit_answer_rejections"] for r in results if r["submitted_answer"]
    )
    unretrieved = sum(1 for r in results if r["unretrieved_citations"])

    total_cost = sum(r["cost_usd"] for r in results)
    total_tokens_used = sum(total_tokens(r["tokens"]) for r in results)
    total_latency = sum(r["latency_s"] for r in results)
    avg_latency = total_latency / total if total else None

    # A run that never submitted an answer didn't escalate either, so when
    # escalation was expected it counts as a miss (fn), the severe case.
    tp = fp = fn = 0
    for r in results:
        expected = r["expected_escalate"] == "yes"
        actual = r["actual_escalate"] == "yes"
        tp += expected and actual
        fp += actual and not expected
        fn += expected and not actual
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None

    return {
        "total_scenarios": total,
        "passed": passed,
        "submit_answer_rate": submitted / total if total else None,
        "required_evidence_coverage_rate": covered_required / total if total else None,
        "over_fetched_count": over_fetched,
        "gate_rejections_before_success": rejections,
        "total_cost_usd": total_cost,
        "total_tokens": total_tokens_used,
        "total_latency_s": total_latency,
        "avg_latency_s": avg_latency,
        "escalation": {
            "precision": precision,
            "recall": recall,
            "missed_escalations": fn,
        },
        "scenarios_citing_unretrieved_sources": unretrieved,
    }


def main() -> None:
    if not TEST_QUESTIONS.exists():
        raise SystemExit(f"{TEST_QUESTIONS} not found.")

    scenarios = json.loads(TEST_QUESTIONS.read_text())

    print("=" * 70)
    print(f"Running {len(scenarios)} test scenario(s) against onboarding-agent")
    print("=" * 70)

    results = []
    for scenario in scenarios:
        print(f"\nRunning {scenario['id']}...")
        try:
            results.append(check_scenario(scenario))
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            # Score it as a failure and keep going: the other questions'
            # runs have already been paid for.
            print(f"  run failed: {e}")
            results.append(failed_scenario(scenario, e))

    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    for r in results:
        print_result(r)
        if r["unretrieved_citations"]:
            print(
                "  warning: the answer cites source types it never retrieved: "
                f"{r['unretrieved_citations']}"
            )
        if r.get("error"):
            print(f"  error: {r['error']}")

    metrics = compute_metrics(results)
    print_metrics(metrics)
    print(
        "answers citing a source type they never retrieved: "
        f"{metrics['scenarios_citing_unretrieved_sources']}"
    )

    out_path = save_results(results, metrics)
    print(
        f"\nFull results (including exported sessions) saved to {out_path.relative_to(REPO_ROOT)}"
    )

    sys.exit(0 if metrics["passed"] == metrics["total_scenarios"] else 1)


if __name__ == "__main__":
    main()
