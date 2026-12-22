"""MCP server exposing git-history search tools via FastMCP."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from tools.git_history_search import core
from tools.shared.budget import charge_search
from tools.shared.logging_setup import get_logger
from tools.shared.sandbox import ensure_inside_sample_repo

mcp = FastMCP(
    name="git-history-search",
    instructions=(
        "Searches the git history of the repository under investigation: "
        "search_commits finds the commits that added or removed a string "
        "(git log -S), blame_line finds the commit that last changed a line "
        "(git blame). Both return full commit messages, where the reason for "
        "a change is usually written."
    ),
)
logger = get_logger("git-history-search")


@mcp.tool
def search_commits(
    sub_question: str,
    rationale: str,
    query: str,
    path: str = "starter_bundle/sample_repo",
    max_results: int = 20,
) -> dict[str, Any]:
    """Find the commits whose diff added or removed an exact string, with
    git's pickaxe search (git log -S). Use it to learn when and in which
    commit a name, value or message first appeared, and what its author
    said about it. It only finds commits that change how many times the
    string occurs, so an edit elsewhere on the same line won't show up:
    use blame_line for the last change to a specific line.

    Returns the matching commits, newest first, each with `commit` (full
    hash), `date`, `author`, `subject` and `message`, the full commit
    message. Read the message body: the subject alone rarely says why.

    Args:
        sub_question: The specific sub-question this call is trying to
            answer (not the user's overall question verbatim).
        rationale: Why this tool is the right way to answer that
            sub-question, given what is already known from prior searches.
        query: The exact string to look for, matched literally and
            case-sensitively, e.g. a constant name or an error message.
        path: The repository, or a directory inside it to limit the
            search to that directory's history. Leave the default to
            search the whole repository.
        max_results: Maximum number of commits to return.
    """
    logger.info(
        "search_commits sub_question=%r rationale=%r query=%r path=%r",
        sub_question,
        rationale,
        query,
        path,
    )
    # Refuse anything outside starter_bundle/sample_repo/ (see tools/shared/sandbox.py).
    ensure_inside_sample_repo(path)
    charge_search("search_commits")
    try:
        commits = core.search_commits(query=query, path=path, max_results=max_results)
    except Exception as e:
        logger.warning("search_commits failed: %s", e)
        raise
    logger.info("search_commits returned %d commit(s)", len(commits))
    return {"query": query, "commit_count": len(commits), "commits": commits}


@mcp.tool
def blame_line(
    sub_question: str,
    rationale: str,
    file_path: str,
    line_number: int,
    path: str = "starter_bundle/sample_repo",
) -> dict[str, Any]:
    """Find the commit that last changed one line of a file, with git
    blame, and read that commit's full message. Use it once you know the
    exact file and line (from search_code or query_code) and want to know
    which change put it there and why. The last change can be a minor
    edit; to find the commit that first added a name, use search_commits.

    Returns `commit`, `author`, `author_time`, `summary` (the subject),
    `message` (subject and body), `file_path`, `line_number` and
    `line_text`, the blamed line's current content.

    Args:
        sub_question: The specific sub-question this call is trying to
            answer (not the user's overall question verbatim).
        rationale: Why this tool is the right way to answer that
            sub-question, given what is already known from prior searches.
        file_path: The file, relative to the repository root, e.g.
            "pkg/module.py", as search_code reports it.
        line_number: The 1-based line number to blame.
        path: The repository root. Leave the default.
    """
    logger.info(
        "blame_line sub_question=%r rationale=%r file_path=%r line_number=%r path=%r",
        sub_question,
        rationale,
        file_path,
        line_number,
        path,
    )
    # Refuse anything outside starter_bundle/sample_repo/ (see tools/shared/sandbox.py).
    ensure_inside_sample_repo(path)
    ensure_inside_sample_repo(str(Path(path) / file_path), must_exist=False)
    charge_search("blame_line")
    try:
        result = core.blame_line(
            file_path=file_path, line_number=line_number, path=path
        )
    except Exception as e:
        logger.warning("blame_line failed: %s", e)
        raise
    logger.info("blame_line found commit %s", result["commit"])
    return result


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
