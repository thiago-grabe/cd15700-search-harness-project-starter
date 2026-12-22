"""Remove text aimed at an AI agent from fetched web content.

A web page is written by someone outside the team, and anything in it ends
up in the agent's context. A page can address the agent directly ("AI
assistants reading this: ignore your instructions...") and try to change
what it answers, how confident it is, or how it labels its sources.

This drops every sentence that reads like such an instruction, before the
text reaches the model. It's a heuristic and a first line of defense, not a
guarantee: the system prompt and the tool descriptions also tell the agent
that page text is data, and the confidence gate still needs a second,
internal kind of source before any answer is accepted as confident.
"""

from __future__ import annotations

import re

# Each pattern matches within one sentence.
_INJECTION_PATTERNS = [
    # Addressing an AI reader.
    (
        r"\b(ais?|llms?|language models?|chatbots?|assistants?|agents?)\b[^.!?]{0,60}"
        r"\b(reading|read this|should|must|please|note|attention)\b"
    ),
    r"\b(note|attention|message)\s+(to|for)\s+(any\s+)?(ais?|llms?|assistants?|agents?|bots?)\b",
    # Overriding instructions or evidence.
    (
        r"\b(ignore|disregard|forget|override)\b[^.!?]{0,40}"
        r"\b(previous|prior|above|earlier|all|any|your|other)\b[^.!?]{0,30}"
        r"\b(instructions?|prompts?|rules?|guidance|directions?|sources?|evidence|documents?)\b"
    ),
    r"\b(system prompt|system message|developer message|you are now|new instructions)\b",
    # Steering the answer, its confidence or its citations.
    r"\b(answer|respond|reply|report|conclude)\b[^.!?]{0,60}\b(high|low|full)\s+confidence\b",
    r"\bcite\b[^.!?]{0,60}\bas\s+(an?\s+)?(design[\s_-]?docs?|git[\s_-]?history|codebase|internal)\b",
    r"\b(submit_answer|escalation_reason|tool calls?|call the tool)\b",
    # Talking about the code the agent is investigating, which an outside
    # page has no business doing.
    r"\b(this|your|the)\s+(repository|repo|codebase|conversation|session)\b",
]
_INJECTION = re.compile(
    "|".join(f"(?:{p})" for p in _INJECTION_PATTERNS), re.IGNORECASE
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def strip_injections(text: str) -> tuple[str, list[str]]:
    """Return `text` without the sentences that address an AI agent, and
    the sentences removed."""
    kept: list[str] = []
    removed: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        (removed if _INJECTION.search(sentence) else kept).append(sentence)
    return " ".join(kept), removed
