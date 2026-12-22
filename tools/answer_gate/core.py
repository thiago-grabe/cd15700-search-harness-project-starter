"""Core logic for the search-quality / confidence gate."""

from __future__ import annotations

from typing import Any, Literal

SOURCE_TYPES = {"codebase", "git_history", "design_doc", "web"}

MIN_DISTINCT_SOURCES_FOR_CONFIDENT_ANSWER = 2


def evaluate_gate(sources: list[dict[str, Any]]) -> dict[str, Any]:
    """Check whether `sources` clears the confidence bar.

    Each entry in `sources` is a citation the agent is relying on, shaped
    like {"type": "git_history", "detail": "commit a72c040: Add field
    length validation..."}, `type` must be one of SOURCE_TYPES.

    Distinct *types* are what count, not raw citation count: three
    search_code hits are still only one source of evidence (the codebase
    itself), and don't corroborate each other the way a commit message
    and a design doc do.

    A source can also carry "contradicts": true, when it disagrees with
    the answer instead of supporting it. Only supporting sources count
    toward the distinct types, and any contradicting source fails the
    gate: independent sources have to agree, not just exist.
    """
    for i, source in enumerate(sources):
        source_type = source.get("type") if isinstance(source, dict) else None
        if source_type not in SOURCE_TYPES:
            raise ValueError(
                f"sources[{i}] has type {source_type!r}; it must be one of "
                f"{', '.join(sorted(SOURCE_TYPES))}."
            )
        detail = source.get("detail")
        if not isinstance(detail, str) or not detail.strip():
            raise ValueError(
                f"sources[{i}] ({source_type}) has no detail. Say where the "
                "evidence is and what it says, so a person can check it."
            )

    supporting = sorted({s["type"] for s in sources if not s.get("contradicts", False)})
    contradicting = sorted({s["type"] for s in sources if s.get("contradicts", False)})
    return {
        "passes_gate": len(supporting) >= MIN_DISTINCT_SOURCES_FOR_CONFIDENT_ANSWER
        and not contradicting,
        "distinct_source_types": supporting,
        "distinct_source_count": len(supporting),
        "total_citations": len(sources),
        "contradicting_source_types": contradicting,
    }


def submit_answer(
    question: str,
    answer: str,
    confidence: Literal["high", "low"],
    sources: list[dict[str, Any]],
    escalation_reason: str | None = None,
) -> dict[str, Any]:
    """Validate and package a final answer against the confidence gate.

    Raises ValueError, rather than silently accepting the call, when:
      - confidence="high" isn't actually backed by
        MIN_DISTINCT_SOURCES_FOR_CONFIDENT_ANSWER distinct source types, or
      - confidence="low" has no escalation_reason explaining what's
        missing, or
      - confidence="high" is paired with an escalation_reason (a
        contradiction).

    Each message says what to do next, because the agent reads it and
    tries again.
    """
    if confidence not in ("high", "low"):
        raise ValueError(f"confidence must be 'high' or 'low', got {confidence!r}.")
    if not answer or not answer.strip():
        raise ValueError(
            "answer is empty. State the reason, or for an escalation, what is "
            "known so far."
        )
    reason = escalation_reason.strip() if escalation_reason else None

    if confidence == "high" and reason:
        raise ValueError(
            "contradiction: confidence='high' says the evidence answers the "
            "question, but escalation_reason says it doesn't. Either drop "
            "escalation_reason, or submit with confidence='low'."
        )
    if confidence == "low" and not reason:
        raise ValueError(
            "confidence='low' escalates the question to a person, so it needs "
            "an escalation_reason: which evidence is missing, or which "
            "sources disagree."
        )

    gate = evaluate_gate(sources)
    if confidence == "high" and gate["contradicting_source_types"]:
        raise ValueError(
            "confidence='high' can't stand while a cited source contradicts "
            f"the answer ({', '.join(gate['contradicting_source_types'])}). "
            "Resolve the disagreement with more evidence, or submit with "
            "confidence='low' and say what conflicts in escalation_reason."
        )
    if confidence == "high" and not gate["passes_gate"]:
        raise ValueError(
            f"confidence='high' needs at least "
            f"{MIN_DISTINCT_SOURCES_FOR_CONFIDENT_ANSWER} distinct source types "
            f"that support the answer, got {gate['distinct_source_count']} "
            f"({', '.join(gate['distinct_source_types']) or 'none'}). Search a "
            "different kind of source for the same reason, or submit with "
            "confidence='low' and an escalation_reason."
        )

    return {
        "question": question,
        "answer": answer,
        "confidence": confidence,
        "escalated": confidence == "low",
        "escalation_reason": reason,
        "sources": sources,
        "gate": gate,
    }
