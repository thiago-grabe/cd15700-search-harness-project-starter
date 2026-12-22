"""Core web search logic: an HTTP client for the local web-search API
(web_api/server.py), a local, fully deterministic stand-in for a real
search provider (Exa, Tavily, Brave, etc.).
Needs web_api/server.py running first:
    python3 -m web_api.server
"""

from __future__ import annotations

from typing import Any

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
TIMEOUT_S = 10.0


def _get(base_url: str, endpoint: str, params: dict[str, Any]) -> Any:
    """GET one endpoint of the web-search API and return its JSON body.

    An unreachable API raises RuntimeError saying how to start it. Any
    non-2xx response raises httpx.HTTPStatusError, so an error page is
    never mistaken for a result."""
    try:
        response = httpx.get(f"{base_url}{endpoint}", params=params, timeout=TIMEOUT_S)
    except (httpx.ConnectError, httpx.TimeoutException) as e:
        raise RuntimeError(
            f"Could not reach the web search API at {base_url} ({e}). Start "
            "it from the repo root and leave it running: python3 -m web_api.server"
        ) from e
    response.raise_for_status()
    return response.json()


def search_web(
    query: str, max_results: int = 5, base_url: str = DEFAULT_BASE_URL
) -> list[dict[str, Any]]:
    """Keyword-search the local web-search API for `query`, returning
    its ranked results (title, snippet, score, source_file per hit)."""
    body = _get(base_url, "/search", {"q": query, "max_results": max_results})
    return body["results"]


def fetch_page(source_file: str, base_url: str = DEFAULT_BASE_URL) -> dict[str, Any]:
    """Read one page from the local web-search API in full, returning
    its title and complete extracted text rather than a snippet."""
    return _get(base_url, "/pages", {"source_file": source_file})
