"""Summarize several saved evaluation runs: how often each question passed,
and the spread of its cost, latency and tool calls.

    python3 scripts/compare_runs.py .logs/test_runs/run_A.json .logs/test_runs/run_B.json ...

One evaluation run says little about an agent whose output varies from run
to run. This reads the files run_test_questions.py saves and reports, per
question and overall, the pass count (pass^k: did it pass every time?),
min/mean/max cost, latency and tool calls, the judge's verdicts when the
runs were graded, and which web pages the agent fetched.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from helpers import scenario_passed, tool_calls_in_session


def _spread(values: list[float], fmt: str) -> str:
    if not values:
        return "n/a"
    return (
        f"{format(min(values), fmt)} / {format(mean(values), fmt)} / "
        f"{format(max(values), fmt)}"
    )


def _pages_fetched(session: dict[str, Any] | None) -> list[str]:
    if not session:
        return []
    return [
        call["input"].get("source_file", "?")
        for call in tool_calls_in_session(session)
        if call["tool"] == "web-search_fetch_page"
    ]


def summarize(runs: list[dict[str, Any]]) -> None:
    k = len(runs)
    by_question: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        for result in run["results"]:
            by_question[result["id"]].append(result)

    print(f"{k} run(s)")
    print("\nPer run")
    for i, run in enumerate(runs, 1):
        m = run["metrics"]
        graded = (
            f"  graded correct {m['answers_graded_correct']}/{m['answers_graded']}"
            if "answers_graded" in m
            else ""
        )
        print(
            f"  {i}. pass {m['passed']}/{m['total_scenarios']}  "
            f"cost ${m['total_cost_usd']:.4f}  tokens {m['total_tokens']}  "
            f"latency {m['total_latency_s']:.0f}s{graded}"
        )

    print("\nPer question (min / mean / max)")
    for qid, results in sorted(by_question.items()):
        passes = sum(scenario_passed(r) for r in results)
        verdicts = [r["judge"]["verdict"] for r in results if r.get("judge")]
        pages = sorted({p for r in results for p in _pages_fetched(r.get("session"))})
        print(f"  {qid}: passed {passes}/{len(results)}")
        print(f"      cost     ${_spread([r['cost_usd'] for r in results], '.4f')}")
        print(f"      latency  {_spread([r['latency_s'] for r in results], '.0f')} s")
        print(
            f"      tools    {_spread([r['tool_call_count'] for r in results], '.0f')}"
        )
        if verdicts:
            print(f"      graded   {', '.join(verdicts)}")
        if pages:
            print(f"      fetched  {', '.join(pages)}")

    all_passed = sum(
        all(scenario_passed(run["results"][i]) for run in runs)
        for i in range(len(runs[0]["results"]))
    )
    print("\nOverall")
    print(
        f"  pass^{k} (questions that passed in every run): "
        f"{all_passed}/{len(runs[0]['results'])}"
    )
    print(
        f"  run cost     ${_spread([r['metrics']['total_cost_usd'] for r in runs], '.4f')}"
    )
    print(
        f"  run latency  {_spread([r['metrics']['total_latency_s'] for r in runs], '.0f')} s"
    )


def main() -> None:
    paths = [Path(p) for p in sys.argv[1:]]
    if not paths:
        raise SystemExit(__doc__)
    summarize([json.loads(p.read_text()) for p in paths])


if __name__ == "__main__":
    main()
