"""An optional cap on search calls per investigation, shared by the four
search servers.

Set ONBOARDING_SEARCH_BUDGET to a positive number to turn it on; unset or 0
means no cap. Once an investigation has made that many search calls, every
search tool refuses further calls with an error telling the agent to submit
what it has. submit_answer is never limited.

OpenCode starts all five MCP servers as children of the process running one
investigation, so the parent process ID identifies the investigation. The
servers share a counter file named after it, under .logs/search_budget/.

A cap stated only in the prompt didn't work in trials: with a hard step
limit, the agent spent its last steps searching and was cut off before it
could submit. Enforcing the cap in the tools keeps the final call available.
"""

from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path

from tools.shared.logging_setup import LOG_DIR

BUDGET_DIR = LOG_DIR / "search_budget"
_STALE_AFTER_S = 24 * 3600


def search_budget() -> int:
    try:
        return max(0, int(os.environ.get("ONBOARDING_SEARCH_BUDGET", "0")))
    except ValueError:
        return 0


def _counter_file() -> Path:
    return BUDGET_DIR / f"{os.getppid()}.count"


def _clear_stale(now: float) -> None:
    for path in BUDGET_DIR.glob("*.count"):
        try:
            if now - path.stat().st_mtime > _STALE_AFTER_S:
                path.unlink()
        except OSError:
            pass


def charge_search(tool: str) -> None:
    """Count one search call against this investigation's budget, or raise
    ValueError if the budget is already used up. Does nothing when no budget
    is set."""
    budget = search_budget()
    if not budget:
        return
    BUDGET_DIR.mkdir(parents=True, exist_ok=True)
    with open(_counter_file(), "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        used = int(f.read().strip() or 0)
        if used >= budget:
            raise ValueError(
                f"Search budget used up: this investigation has already made "
                f"{used} search calls, the most allowed. Don't call {tool} or any "
                "other search tool again. Call submit_answer now: answer with what "
                "the evidence you have establishes, or escalate if it doesn't "
                "establish the reason."
            )
        f.seek(0)
        f.truncate()
        f.write(str(used + 1))
    if used == 0:
        _clear_stale(time.time())
