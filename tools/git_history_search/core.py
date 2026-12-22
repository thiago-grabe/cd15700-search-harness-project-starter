"""Core git-history search logic: pickaxe search (git log -S) for when a
string was introduced/removed, and git blame for which commit last touched
a specific line. Shells out to `git` directly."""

from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_FIELD_SEP = "\x1f"  # unit separator
_RECORD_SEP = "\x1e"  # record separator: a commit message spans several lines
_UNCOMMITTED = "0" * 40  # what git blame reports for a line not committed yet


def _run_git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def search_commits(
    query: str,
    path: str = ".",
    max_results: int = 20,
) -> list[dict[str, Any]]:
    """Find commits whose diff introduced or removed an exact occurrence of
    `query` (git's pickaxe search, `-S`). This is how you find WHEN and in
    WHICH commit a specific string (a constant name, an error message) was
    added or removed.

    Example: query="MAX_FIELD_LENGTH" runs the equivalent of
    `git log -S"MAX_FIELD_LENGTH"`, finding the commit that introduced
    that name.

    Each commit also carries its full `message` (subject + body): the
    reason for a change is usually in the body, and blame_line only
    reaches the last commit to touch a line, not the one that added it.
    """
    root = Path(path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"path does not exist: {path}")
    if not query:
        raise ValueError("query must be a non-empty string")
    if max_results < 1:
        raise ValueError(f"max_results must be at least 1, got {max_results}")

    fields = _FIELD_SEP.join(["%H", "%ad", "%an", "%s", "%B"])
    output = _run_git(
        [
            "log",
            f"-S{query}",
            f"--max-count={max_results}",
            "--date=iso-strict",
            f"--format={fields}{_RECORD_SEP}",
            # Only history under `path`, when it's a subdirectory.
            "--",
            ".",
        ],
        cwd=root,
    )

    commits: list[dict[str, Any]] = []
    for record in output.split(_RECORD_SEP):
        record = record.strip("\n")
        if not record:
            continue
        commit, date, author, subject, message = record.split(_FIELD_SEP, 4)
        commits.append(
            {
                "commit": commit,
                "date": date,
                "author": author,
                "subject": subject,
                "message": message.strip(),
            }
        )
    return commits


def get_commit_message(commit_hash: str, path: str = ".") -> str:
    """Full commit message (subject + body) for a given commit hash."""
    root = Path(path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"path does not exist: {path}")
    return _run_git(["log", "-1", "--format=%B", commit_hash], cwd=root).strip()


def _iso_time(epoch: str, tz: str) -> str:
    """Porcelain's author-time (epoch seconds) and author-tz (+hhmm) as an
    ISO 8601 timestamp in the author's own offset."""
    sign = -1 if tz.startswith("-") else 1
    offset = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * sign
    return datetime.fromtimestamp(int(epoch), timezone(offset)).isoformat()


def blame_line(file_path: str, line_number: int, path: str = ".") -> dict[str, Any]:
    """Find which commit last modified a specific line (git blame), and
    return that commit's metadata plus its full message."""
    root = Path(path).resolve()
    target = root / file_path
    if not target.exists():
        raise FileNotFoundError(f"file does not exist: {file_path}")
    if line_number < 1:
        raise ValueError(f"line_number must be 1 or more, got {line_number}")

    try:
        output = _run_git(
            [
                "blame",
                "--porcelain",
                "-L",
                f"{line_number},{line_number}",
                "--",
                file_path,
            ],
            cwd=root,
        )
    except subprocess.CalledProcessError as e:
        raise ValueError(
            f"git blame couldn't read line {line_number} of {file_path}: "
            f"{e.stderr.strip()}"
        ) from e

    lines = output.splitlines()
    commit = lines[0].split()[0]
    headers: dict[str, str] = {}
    line_text = ""
    for line in lines[1:]:
        if line.startswith("\t"):
            line_text = line[1:]  # the blamed line itself
        else:
            key, _, value = line.partition(" ")
            headers.setdefault(key, value)

    summary = headers.get("summary", "")
    if commit == _UNCOMMITTED:
        message = summary
    else:
        message = get_commit_message(commit, path=str(root))

    author_time = headers.get("author-time", "")
    if author_time:
        author_time = _iso_time(author_time, headers.get("author-tz", "+0000"))

    return {
        "commit": commit,
        "author": headers.get("author", ""),
        "author_time": author_time,
        "summary": summary,
        "message": message,
        "file_path": file_path,
        "line_number": line_number,
        "line_text": line_text,
    }
