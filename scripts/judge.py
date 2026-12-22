"""Grade the agent's final answer against a question's expected_answer.

The evaluation's pass/fail checks behavior: which source types the agent
used, and whether it escalated. It doesn't check whether the answer says
the right thing. This module asks a model to compare the answer with the
reference, as a separate signal next to pass/fail. It never changes a
scenario's pass/fail.

It uses the agent's own model through OPENAI_BASE_URL, at low reasoning
effort; one grading call is a few hundred tokens.
"""

from __future__ import annotations

import json
from typing import Any

from openai import OpenAI, OpenAIError

JUDGE_MODEL = "gpt-5.2"
VERDICTS = ("correct", "partially_correct", "incorrect")

INSTRUCTIONS = """You grade an agent's answer to a question about why some code is \
the way it is, against a reference answer written by someone who knows the codebase.

- correct: the answer gives the same reason as the reference, with its key facts, \
and adds nothing that contradicts it. Different wording is fine.
- partially_correct: the reason is right, but a key fact from the reference is \
missing or wrong.
- incorrect: the answer gives a different reason, invents a reason, or misses the \
point.

When the reference says no source explains the decision and it should go to a \
person, the answer is correct only if it says the reason isn't documented and \
escalates, without inventing one. When the reference gives a reason and the agent \
escalated anyway, grade the stated reason if it gave one, but an escalation that \
withholds a documented reason is at best partially_correct.

Reply with the verdict and one sentence on why."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "reason"],
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "reason": {"type": "string"},
    },
}


def judge_answer(
    question: str,
    expected_answer: str,
    answer: str,
    confidence: str | None,
    escalation_reason: str | None = None,
    client: OpenAI | None = None,
) -> dict[str, Any]:
    """Return {"verdict": one of VERDICTS or "error", "reason": str}.

    An API failure comes back as verdict "error" rather than raising, so a
    grading problem never costs the evaluation the runs already made."""
    submitted = f"Confidence: {confidence}\nAnswer: {answer}"
    if escalation_reason:
        submitted += f"\nEscalation reason: {escalation_reason}"
    try:
        client = client or OpenAI()
        response = client.chat.completions.create(
            model=JUDGE_MODEL,
            reasoning_effort="low",
            messages=[
                {"role": "system", "content": INSTRUCTIONS},
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nReference answer: "
                    f"{expected_answer}\n\nAgent's answer:\n{submitted}",
                },
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "grade", "strict": True, "schema": SCHEMA},
            },
        )
        grade = json.loads(response.choices[0].message.content)
    except (OpenAIError, json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
        return {"verdict": "error", "reason": f"{type(e).__name__}: {e}"}
    if grade.get("verdict") not in VERDICTS:
        return {"verdict": "error", "reason": f"unexpected grade: {grade}"}
    return {"verdict": grade["verdict"], "reason": grade.get("reason", "")}
