"""Core semantic/RAG search logic over internal design docs: chunk markdown
files by H2 section, embed with OpenAI's embeddings API (via Chroma's
OpenAIEmbeddingFunction), index in Chroma, and search via cosine similarity.
"""

from __future__ import annotations

import hashlib
import os
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.utils.embedding_functions.openai_embedding_function import (
    OpenAIEmbeddingFunction,
)

_EMBEDDING_MODEL_NAME = "text-embedding-3-small"


@lru_cache(maxsize=1)
def _get_embedding_function() -> OpenAIEmbeddingFunction:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. design_doc_search needs it to call "
            "OpenAI's embeddings API."
        )
    api_base = os.environ.get("OPENAI_BASE_URL")
    return OpenAIEmbeddingFunction(
        api_key=api_key, model_name=_EMBEDDING_MODEL_NAME, api_base=api_base
    )


@lru_cache(maxsize=1)
def _get_chroma_client() -> chromadb.ClientAPI:
    return chromadb.Client()


def _chunk_markdown(text: str, file_name: str) -> list[dict[str, str]]:
    """Split a markdown doc into chunks by H2 (##) section, each chunk
    prefixed with the doc's H1 title for context so a chunk read in
    isolation still says what document it came from."""
    lines = text.splitlines()
    title = ""
    for line in lines:
        if line.startswith("# "):
            title = line[2:].strip()
            break

    chunks: list[dict[str, str]] = []
    current_heading = ""
    current_lines: list[str] = []

    def flush() -> None:
        body = "\n".join(current_lines).strip()
        if body:
            prefix = title if not current_heading else f"{title} — {current_heading}"
            chunks.append(
                {"heading": current_heading or title, "text": f"{prefix}\n{body}"}
            )

    for line in lines:
        if line.startswith("## "):
            flush()
            current_heading = line[3:].strip()
            current_lines = []
        else:
            current_lines.append(line)
    flush()

    if not chunks:
        chunks = [{"heading": title, "text": text.strip()}]

    for i, chunk in enumerate(chunks):
        chunk["chunk_id"] = f"{file_name}::{i}"
        chunk["file_name"] = file_name
    return chunks


# NOTE: @cache is here for speed. Chunking, embedding, and indexing a
# whole docs directory is expensive, so we only want to do that work once per
# docs_dir rather than on every single search_docs call.
#
# Tradeoff: @cache keys purely on the `resolved_docs_dir` argument, not on
# the actual contents of that directory. If a .md file is added or edited
# after this has already been called once for a given path, the cache
# will keep returning the old, now-stale collection.
# Not an issue for this project, but worth knowing.
@cache
def _build_collection(resolved_docs_dir: str) -> Collection:
    """Chunk, embed, and index every .md file under a resolved docs
    directory."""
    root = Path(resolved_docs_dir)
    all_chunks: list[dict[str, str]] = []
    for md_file in sorted(root.rglob("*.md")):
        text = md_file.read_text(encoding="utf-8")
        rel_name = str(md_file.relative_to(root))
        all_chunks.extend(_chunk_markdown(text, rel_name))

    if not all_chunks:
        raise RuntimeError(f"no .md files found under {resolved_docs_dir}")

    # One collection per docs directory. Chroma names allow only
    # [a-zA-Z0-9._-], so the directory goes in as a short hash.
    digest = hashlib.sha1(resolved_docs_dir.encode()).hexdigest()[:12]
    collection = _get_chroma_client().get_or_create_collection(
        name=f"design-docs-{digest}",
        embedding_function=_get_embedding_function(),
        # OpenAI embeddings are unit length, so cosine and L2 rank the same;
        # cosine distance (1 - similarity) is the easier one to read.
        configuration={"hnsw": {"space": "cosine"}},
    )
    collection.upsert(
        ids=[c["chunk_id"] for c in all_chunks],
        documents=[c["text"] for c in all_chunks],
        metadatas=[
            {"file_name": c["file_name"], "heading": c["heading"]} for c in all_chunks
        ],
    )
    return collection


def _get_collection(docs_dir: str) -> Collection:
    root = Path(docs_dir).resolve()
    if not root.exists():
        raise FileNotFoundError(f"docs directory does not exist: {docs_dir}")
    return _build_collection(str(root))


def search_docs(
    query: str, docs_dir: str, max_results: int = 5
) -> list[dict[str, Any]]:
    """Semantically search the design docs under `docs_dir` for `query`,
    building (and caching) the index on first use.

    Returns the `max_results` nearest chunks, nearest first. There is no
    relevance cutoff: the nearest chunks come back even when none of them
    is about the query, so `distance` (cosine, 0 = identical) and the text
    itself are what tell you whether a hit is on topic."""
    if not query.strip():
        raise ValueError("query must be a non-empty string")
    if max_results < 1:
        raise ValueError(f"max_results must be at least 1, got {max_results}")

    collection = _get_collection(docs_dir)
    result = collection.query(
        query_texts=[query],
        n_results=min(max_results, collection.count()),
        include=["documents", "metadatas", "distances"],
    )

    hits: list[dict[str, Any]] = []
    for chunk_id, text, metadata, distance in zip(
        result["ids"][0],
        result["documents"][0],
        result["metadatas"][0],
        result["distances"][0],
    ):
        hits.append(
            {
                "chunk_id": chunk_id,
                "file_name": metadata["file_name"],
                "heading": metadata["heading"],
                "text": text,
                "distance": round(float(distance), 4),
            }
        )
    return hits
