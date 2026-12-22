"""MCP server exposing the confidence/escalation gate as a submit_answer
tool.
"""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

from fastmcp import FastMCP

from tools.answer_gate import core
from tools.shared.logging_setup import get_logger

mcp = FastMCP(
    name="answer-gate",
    instructions=(
        "Ends every investigation: submit_answer accepts a confident answer "
        "only when at least two different kinds of source support it, and "
        "otherwise takes an escalation to a person."
    ),
)
logger = get_logger("answer-gate")


class Source(TypedDict):
    """One piece of evidence, as the tool's schema shows it to the model."""

    type: Literal["codebase", "git_history", "design_doc", "web"]
    detail: str
    contradicts: NotRequired[bool]


@mcp.tool
def submit_answer(
    question: str,
    answer: str,
    confidence: Literal["high", "low"],
    sources: list[Source],
    escalation_reason: str | None = None,
) -> dict[str, Any]:
    """Submit the final answer to the question. Call it exactly once, at
    the end of every investigation, whether you answer or escalate.

    confidence="high" means you are stating the actual reason, and it is
    accepted only when sources of at least two different types support it
    and none contradicts it. confidence="low" hands the question to a
    person; use it when no source states the reason, when sources disagree
    and you can't resolve it, or when you couldn't find a second kind of
    source. "No source explains this" is a low answer, never a high one.
    A rejected call raises an error saying why: fix that, or escalate.
    Never relabel a source to get past the gate.

    Args:
        question: The user's question, verbatim.
        answer: For "high", the reason first, then the evidence chain that
            supports it. For "low", what the evidence does establish and
            what it doesn't.
        confidence: "high" to answer, "low" to escalate to a person.
        sources: The evidence the answer relies on, one entry per citation.
            `type` is the kind of source you actually retrieved it from in
            this investigation: "codebase" (codebase-search), "git_history"
            (git-history-search), "design_doc" (design-doc-search) or "web"
            (web-search). `detail` says where it is and quotes what it says,
            e.g. "pkg/io.py:12 comment: '...'" or "commit 1a2b3c4
            message: '...'". Set `contradicts` to true for a source that
            disagrees with the answer instead of supporting it.
        escalation_reason: Required for "low", and must be left empty for
            "high": which evidence is missing or which sources conflict, so
            the person picking this up knows where to start.
    """
    logger.info(
        "submit_answer confidence=%r question=%r sources=%r escalation_reason=%r",
        confidence,
        question,
        sources,
        escalation_reason,
    )
    try:
        result = core.submit_answer(
            question=question,
            answer=answer,
            confidence=confidence,
            sources=sources,
            escalation_reason=escalation_reason,
        )
    except ValueError as e:
        logger.warning("submit_answer rejected: %s", e)
        raise
    logger.info(
        "submit_answer accepted: confidence=%s escalated=%s gate=%s",
        result["confidence"],
        result["escalated"],
        result["gate"],
    )
    return result


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
