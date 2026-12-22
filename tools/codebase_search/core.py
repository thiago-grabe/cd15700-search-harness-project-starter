"""Core codebase search logic: ripgrep-based text/pattern search and a
general tree-sitter structural query over Python files."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import tree_sitter_python as tspython
from ripgrep_rs import PySortMode, PySortModeKind, search_structured
from tree_sitter import Language, Parser, Query, QueryCursor, QueryError

# --------------------------------------------------------------------------
# search_code
# --------------------------------------------------------------------------


def _relative(file_path: str, root: Path) -> str:
    return Path(os.path.relpath(Path(file_path).resolve(), root)).as_posix()


def _context(lines: list[str], line_number: int, context_lines: int) -> list[str]:
    """The lines around `line_number` (1-based), each prefixed with its own
    line number, the way `rg -n -C` prints them."""
    start = max(1, line_number - context_lines)
    end = min(len(lines), line_number + context_lines)
    return [f"{n}: {lines[n - 1]}" for n in range(start, end + 1)]


def search_code(
    pattern: str,
    path: str = ".",
    glob: str | None = None,
    max_results: int = 50,
    context_lines: int = 0,
) -> list[dict[str, Any]]:
    """Run a ripgrep text/regex search and return matches relative to `path`.

    `context_lines` > 0 adds a `context` list with that many lines before
    and after each match. ripgrep_rs's structured search doesn't return
    context, so those lines are read from the matched files directly.
    """
    root = Path(path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"search path does not exist: {path}")
    if max_results < 1:
        raise ValueError(f"max_results must be at least 1, got {max_results}")
    if context_lines < 0:
        raise ValueError(f"context_lines can't be negative, got {context_lines}")

    # Sorting by path makes ripgrep search files in a fixed order, so the
    # max_total cutoff always keeps the same matches.
    raw_matches = search_structured(
        [pattern],
        paths=[str(root)],
        globs=[glob] if glob else None,
        sort=PySortMode(PySortModeKind.Path),
        max_total=max_results,
    )

    file_lines: dict[str, list[str]] = {}
    results: list[dict[str, Any]] = []
    for m in raw_matches:
        result = {
            "path": _relative(m.path, root),
            "line_number": m.line_number,
            "line_text": m.line_text.rstrip("\r\n"),
            "match_spans": [
                {"text": s.text, "start": s.start, "end": s.end} for s in m.submatches
            ],
        }
        if context_lines:
            if m.path not in file_lines:
                text = Path(m.path).read_text(encoding="utf-8", errors="replace")
                file_lines[m.path] = text.splitlines()
            result["context"] = _context(
                file_lines[m.path], m.line_number, context_lines
            )
        results.append(result)
    return results


# --------------------------------------------------------------------------
# query_code
# --------------------------------------------------------------------------


def _iter_python_files(root: Path):
    skip_dir_names = {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        "node_modules",
        ".pytest_cache",
    }
    for file_path in root.rglob("*.py"):
        rel_dir_parts = file_path.relative_to(root).parts[:-1]
        if any(
            part in skip_dir_names or part.startswith(".") for part in rel_dir_parts
        ):
            continue
        yield file_path


def query_code(
    query: str, path: str = ".", max_results: int = 50
) -> list[dict[str, Any]]:
    """Run a tree-sitter structural query against every Python file under
    `path`.

    `query` is a tree-sitter S-expression pattern with @capture-name
    annotations. Examples:

        Any function definition, capturing its name:
            (function_definition name: (identifier) @name) @def

        A function definition with a specific name:
            (function_definition
              name: (identifier) @name (#eq? @name "check_row")) @def

        A module-level constant assignment:
            (module (expression_statement (assignment
              left: (identifier) @const_name) @assignment))

        An import statement:
            (import_from_statement) @import
    """
    root = Path(path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"search path does not exist: {path}")
    if max_results < 1:
        raise ValueError(f"max_results must be at least 1, got {max_results}")

    language = Language(tspython.language())
    try:
        ts_query = Query(language, query)
    except QueryError as e:
        # Hand the parser's message back, so the caller can fix the query.
        raise ValueError(f"invalid tree-sitter query: {e}") from e
    cursor = QueryCursor(ts_query)
    parser = Parser(language)

    results: list[dict[str, Any]] = []
    for file_path in sorted(_iter_python_files(root)):
        try:
            source = file_path.read_bytes()
            tree = parser.parse(source)
        except (OSError, ValueError):
            # Unreadable or unparsable: skip this file, keep the rest.
            continue

        captures = [
            (name, node)
            for name, nodes in cursor.captures(tree.root_node).items()
            for node in nodes
        ]
        # Outer nodes before the nodes inside them, in source order.
        captures.sort(key=lambda c: (c[1].start_byte, -c[1].end_byte, c[0]))
        for name, node in captures:
            results.append(
                {
                    "path": file_path.relative_to(root).as_posix(),
                    "capture": name,
                    "node_type": node.type,
                    "line_number": node.start_point.row + 1,
                    "end_line_number": node.end_point.row + 1,
                    "text": source[node.start_byte : node.end_byte].decode(
                        "utf-8", errors="replace"
                    ),
                }
            )
            if len(results) >= max_results:
                return results

    return results
