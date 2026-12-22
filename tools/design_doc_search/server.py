"""MCP server exposing semantic/RAG search over internal design docs via
FastMCP."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from tools.design_doc_search import core
from tools.shared.budget import charge_search
from tools.shared.logging_setup import get_logger
from tools.shared.sandbox import ensure_inside_sample_repo

mcp = FastMCP(
    name="design-doc-search",
    instructions=(
        "Semantic search over the team's internal design documents for the "
        "repository under investigation, to find where a decision and its "
        "rationale were written down."
    ),
)
logger = get_logger("design-doc-search")


@mcp.tool
def search_docs(
    sub_question: str,
    rationale: str,
    query: str,
    docs_dir: str = "starter_bundle/sample_repo/docs/design",
    max_results: int = 5,
) -> dict[str, Any]:
    """Search the team's internal design documents by meaning, to find
    whether a decision was written down and what reason the document
    gives. The docs are split into sections, embedded with OpenAI
    embeddings and searched by similarity, so phrase the query as the
    question or topic in plain words rather than as an identifier.

    Returns `hits`, nearest first, each with `file_name`, `heading`,
    `text` and `distance` (cosine distance, 0 = identical meaning). It
    always returns the nearest sections, even when none of them is about
    your query: read each hit's text before treating it as evidence, and
    treat "no section addresses this" as a finding.

    Args:
        sub_question: The specific sub-question this call is trying to
            answer (not the user's overall question verbatim).
        rationale: Why this tool is the right way to answer that
            sub-question, given what is already known from prior searches.
        query: What to look for, in natural language, e.g. "why the
            upload size limit was chosen".
        docs_dir: Directory of markdown design docs, inside
            starter_bundle/sample_repo. Leave the default.
        max_results: Number of sections to return.
    """
    logger.info(
        "search_docs sub_question=%r rationale=%r query=%r docs_dir=%r",
        sub_question,
        rationale,
        query,
        docs_dir,
    )
    # Refuse anything outside starter_bundle/sample_repo/ (see tools/shared/sandbox.py).
    ensure_inside_sample_repo(docs_dir)
    charge_search("search_docs")
    try:
        hits = core.search_docs(query=query, docs_dir=docs_dir, max_results=max_results)
    except Exception as e:
        logger.warning("search_docs failed: %s", e)
        raise
    logger.info(
        "search_docs returned %d hit(s): %s",
        len(hits),
        [(h["file_name"], h["heading"], h["distance"]) for h in hits],
    )
    return {"query": query, "hit_count": len(hits), "hits": hits}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
