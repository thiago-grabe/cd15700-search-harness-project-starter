"""Cost and latency per search type, from exported OpenCode sessions.

For each source type (and for the answer gate and OpenCode's own tools) it
counts calls and errors, sums the tools' own execution time, and attributes
model cost to the type of call each model step made.

Cost attribution is approximate. A model step that calls a tool is billed
for reading the whole conversation so far, so most of its cost is context,
not the tool. Attributing the step's cost to the tool it called answers
"what did the steps that chose this source cost", which tracks how many
calls of that type the agent made more than what the tool itself costs.
Steps that call no tool (the final reply) go under "final reply".
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from helpers import ANSWER_GATE_TOOL, tool_source_type

FINAL_REPLY = "final reply"
GATE = "answer gate"
HARNESS = "opencode tools"
ORDER = ["codebase", "git_history", "design_doc", "web", GATE, HARNESS, FINAL_REPLY]


def _category(tool_name: str) -> str:
    if tool_name == ANSWER_GATE_TOOL:
        return GATE
    source_type = tool_source_type(tool_name)
    if source_type:
        return source_type
    return HARNESS


def _tool_items(message: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for i in message.get("content", []) if i.get("type") == "tool"]


def search_type_breakdown(sessions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per-category totals across `sessions`: calls, errors, tool_time_s
    (the tools' own execution time) and step_cost_usd (cost of the model
    steps that made those calls, split evenly when a step made several)."""
    totals: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"calls": 0, "errors": 0, "tool_time_s": 0.0, "step_cost_usd": 0.0}
    )
    for session in sessions:
        for message in session.get("messages", []):
            if message.get("type") != "assistant":
                continue
            items = _tool_items(message)
            step_cost = message.get("cost") or 0.0
            if not items:
                totals[FINAL_REPLY]["step_cost_usd"] += step_cost
                continue
            for item in items:
                row = totals[_category(item.get("name", ""))]
                row["calls"] += 1
                if item.get("state", {}).get("status") != "completed":
                    row["errors"] += 1
                time = item.get("time") or {}
                if time.get("ran") is not None and time.get("completed") is not None:
                    row["tool_time_s"] += (time["completed"] - time["ran"]) / 1000
                row["step_cost_usd"] += step_cost / len(items)
    return {k: dict(totals[k]) for k in ORDER if k in totals}


def print_breakdown(breakdown: dict[str, dict[str, Any]]) -> None:
    total_cost = sum(row["step_cost_usd"] for row in breakdown.values())
    print("\n" + "=" * 70)
    print("PER SEARCH TYPE (all questions)")
    print("=" * 70)
    print(
        f"{'':16}{'calls':>7}{'errors':>8}{'tool time':>11}{'step cost':>12}{'share':>8}"
    )
    for category, row in breakdown.items():
        share = row["step_cost_usd"] / total_cost if total_cost else 0.0
        calls = row["calls"] if category != FINAL_REPLY else ""
        errors = row["errors"] if category != FINAL_REPLY else ""
        tool_time = f"{row['tool_time_s']:.1f}s" if category != FINAL_REPLY else ""
        print(
            f"{category:16}{calls:>7}{errors:>8}{tool_time:>11}"
            f"{'$' + format(row['step_cost_usd'], '.4f'):>12}{share:>8.0%}"
        )
    print(
        "step cost: the model steps that made each kind of call (mostly re-reading\n"
        "the conversation, so it tracks how many calls were made). tool time: the\n"
        "tools' own execution time."
    )
