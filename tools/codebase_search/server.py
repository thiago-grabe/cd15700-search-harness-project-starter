"""MCP server exposing codebase search tools via FastMCP."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from tools.codebase_search import core
from tools.shared.budget import charge_search
from tools.shared.logging_setup import get_logger
from tools.shared.sandbox import ensure_inside_sample_repo

mcp = FastMCP(
    name="codebase-search",
    instructions=(
        "Searches the source code of the repository under investigation: "
        "search_code for text and regex matches with ripgrep, query_code for "
        "structural tree-sitter queries over its Python files."
    ),
)
logger = get_logger("codebase-search")

# A capture can be a whole class or module. Past this, the text is cut so one
# broad query can't flood the model's context.
MAX_CAPTURE_CHARS = 2000


@mcp.tool
def search_code(
    sub_question: str,
    rationale: str,
    pattern: str,
    path: str = "starter_bundle/sample_repo",
    glob: str | None = None,
    max_results: int = 50,
    context_lines: int = 5,
) -> dict[str, Any]:
    """Find where a name, string or regex appears in the codebase, with
    ripgrep. Use it to find every use of an identifier, a literal value, an
    error message or a comment, and to read the lines around each match:
    comments next to a definition often say why it is the way it is. To
    tell a definition apart from a mention, use query_code instead.

    Returns the matches sorted by file and line. Each has `path` (relative
    to `path`, so it can go straight to blame_line's `file_path`),
    `line_number`, `line_text`, `match_spans`, and `context`: the
    surrounding lines, each prefixed with its line number.

    Args:
        sub_question: The specific sub-question this call is trying to
            answer (not the user's overall question verbatim).
        rationale: Why this tool is the right way to answer that
            sub-question, given what is already known from prior searches.
        pattern: A ripgrep regex. Escape regex metacharacters to match
            them literally, e.g. `foo\\(` for "foo(".
        path: Directory or file to search, inside
            starter_bundle/sample_repo. Leave the default to search the
            whole repository.
        glob: Optional file filter, e.g. "*.py" or "docs/**/*.md".
        max_results: Maximum number of matching lines to return.
        context_lines: Lines of context to include before and after each
            match. Use 0 for bare matches, or more to read a longer comment.
    """
    logger.info(
        "search_code sub_question=%r rationale=%r pattern=%r path=%r glob=%r",
        sub_question,
        rationale,
        pattern,
        path,
        glob,
    )
    # Refuse anything outside starter_bundle/sample_repo/ (see tools/shared/sandbox.py).
    ensure_inside_sample_repo(path)
    charge_search("search_code")
    try:
        matches = core.search_code(
            pattern=pattern,
            path=path,
            glob=glob,
            max_results=max_results,
            context_lines=context_lines,
        )
    except Exception as e:
        logger.warning("search_code failed: %s", e)
        raise
    logger.info("search_code returned %d match(es)", len(matches))
    return {
        "pattern": pattern,
        "path": path,
        "match_count": len(matches),
        "matches": matches,
    }


@mcp.tool
def query_code(
    sub_question: str,
    rationale: str,
    query: str,
    path: str = "starter_bundle/sample_repo",
    max_results: int = 50,
) -> dict[str, Any]:
    """Run a tree-sitter query over every Python file in the codebase, to
    find code by its structure rather than its text: where a function,
    class or constant is actually defined, as opposed to where its name is
    only mentioned, plus imports, calls, comments and the like.

    Returns one entry per captured node, in source order: `path`,
    `capture` (the @name from the query), `node_type`, `line_number`,
    `end_line_number` and `text`. Captures over 2000 characters are cut
    and marked `truncated`. A file that can't be read or parsed is
    skipped.

    Args:
        sub_question: The specific sub-question this call is trying to
            answer (not the user's overall question verbatim).
        rationale: Why this tool is the right way to answer that
            sub-question, given what is already known from prior searches.
        query: A tree-sitter S-expression query for the Python grammar,
            with @capture names. Examples:
            a function by name:
            (function_definition name: (identifier) @name (#eq? @name "main")) @def
            module-level assignments:
            (module (expression_statement (assignment left: (identifier) @name) @assignment))
            comments: (comment) @comment
        path: Directory to search, inside starter_bundle/sample_repo. Leave
            the default to search the whole repository.
        max_results: Maximum number of captured nodes to return.
    """
    logger.info(
        "query_code sub_question=%r rationale=%r query=%r path=%r",
        sub_question,
        rationale,
        query,
        path,
    )
    # Refuse anything outside starter_bundle/sample_repo/ (see tools/shared/sandbox.py).
    ensure_inside_sample_repo(path)
    charge_search("query_code")
    try:
        matches = core.query_code(query=query, path=path, max_results=max_results)
    except Exception as e:
        logger.warning("query_code failed: %s", e)
        raise
    for match in matches:
        if len(match["text"]) > MAX_CAPTURE_CHARS:
            match["text"] = match["text"][:MAX_CAPTURE_CHARS]
            match["truncated"] = True
    logger.info("query_code returned %d capture(s)", len(matches))
    return {
        "query": query,
        "path": path,
        "match_count": len(matches),
        "matches": matches,
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
