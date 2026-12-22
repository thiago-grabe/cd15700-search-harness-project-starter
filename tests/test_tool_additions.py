"""Tests for behavior the tools have beyond what the starter's own tests
cover: search context, commit messages from pickaxe search, input
validation, the web API guard, and contradicting sources in the gate.
None of them call an external API."""

import os
import subprocess
from pathlib import Path

import pytest

from tools.answer_gate import core as gate
from tools.codebase_search import core as codebase
from tools.codebase_search import server as codebase_server
from tools.git_history_search import core as git
from tools.web_search import server as web_server

SAMPLE_REPO = Path(__file__).resolve().parents[1] / "starter_bundle" / "sample_repo"
ASK = {"sub_question": "Where is it?", "rationale": "Testing."}


# --- codebase search --------------------------------------------------------


def test_search_code_adds_numbered_context_lines(tmp_path):
    (tmp_path / "mod.py").write_text("a = 1\n# why b is 2\nb = 2\nc = 3\n")
    [match] = codebase.search_code("b = 2", path=str(tmp_path), context_lines=1)
    assert match["path"] == "mod.py"
    assert match["context"] == ["2: # why b is 2", "3: b = 2", "4: c = 3"]


def test_search_code_without_context_has_no_context_key(tmp_path):
    (tmp_path / "mod.py").write_text("b = 2\n")
    [match] = codebase.search_code("b = 2", path=str(tmp_path))
    assert "context" not in match


def test_search_code_caps_results_in_a_stable_order(tmp_path):
    for name in ("b.py", "a.py", "c.py"):
        (tmp_path / name).write_text("TOKEN\nTOKEN\n")
    first = codebase.search_code("TOKEN", path=str(tmp_path), max_results=3)
    again = codebase.search_code("TOKEN", path=str(tmp_path), max_results=3)
    assert [(m["path"], m["line_number"]) for m in first] == [
        ("a.py", 1),
        ("a.py", 2),
        ("b.py", 1),
    ]
    assert first == again


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_query_code_skips_a_file_it_cannot_read(tmp_path):
    (tmp_path / "good.py").write_text("def ok():\n    pass\n")
    unreadable = tmp_path / "locked.py"
    unreadable.write_text("def hidden():\n    pass\n")
    unreadable.chmod(0)
    try:
        matches = codebase.query_code(
            "(function_definition name: (identifier) @name)", path=str(tmp_path)
        )
    finally:
        unreadable.chmod(0o644)
    assert [m["text"] for m in matches] == ["ok"]


def test_query_code_rejects_an_invalid_query_with_the_reason():
    with pytest.raises(ValueError, match="invalid tree-sitter query"):
        codebase.query_code(
            "(function_definition name: (bogus) @x)", path=str(SAMPLE_REPO)
        )


def test_query_code_server_truncates_long_captures(monkeypatch):
    monkeypatch.setattr(codebase_server, "MAX_CAPTURE_CHARS", 40)
    result = codebase_server.query_code(
        **ASK,
        query='(function_definition name: (identifier) @name (#eq? @name "check_row")) @def',
        path=str(SAMPLE_REPO),
    )
    [definition] = [m for m in result["matches"] if m["capture"] == "def"]
    assert len(definition["text"]) == 40
    assert definition["truncated"] is True


# --- git history search -----------------------------------------------------


def _git(repo: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Dev",
        "GIT_AUTHOR_EMAIL": "dev@example.com",
        "GIT_COMMITTER_NAME": "Dev",
        "GIT_COMMITTER_EMAIL": "dev@example.com",
    }
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)


@pytest.fixture
def small_repo(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "limits.py").write_text("RETRY_LIMIT = 3\n")
    _git(tmp_path, "add", ".")
    _git(
        tmp_path,
        "commit",
        "-q",
        "-m",
        "Add retry limit",
        "-m",
        "Body line one.\nBody line two.",
    )
    (tmp_path / "notes.md").write_text("RETRY_LIMIT is documented here.\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "Add notes")
    return tmp_path


def test_search_commits_returns_the_full_message(small_repo):
    commits = git.search_commits("RETRY_LIMIT", path=str(small_repo))
    assert [c["subject"] for c in commits] == ["Add notes", "Add retry limit"]
    assert commits[1]["message"] == "Add retry limit\n\nBody line one.\nBody line two."


def test_search_commits_is_scoped_to_a_subdirectory(small_repo):
    commits = git.search_commits("RETRY_LIMIT", path=str(small_repo / "pkg"))
    assert [c["subject"] for c in commits] == ["Add retry limit"]


def test_search_commits_rejects_an_empty_query(small_repo):
    with pytest.raises(ValueError):
        git.search_commits("", path=str(small_repo))


def test_blame_line_returns_the_line_and_an_iso_time(small_repo):
    result = git.blame_line("pkg/limits.py", 1, path=str(small_repo))
    assert result["line_text"] == "RETRY_LIMIT = 3"
    assert result["message"].startswith("Add retry limit")
    assert "T" in result["author_time"]


@pytest.mark.parametrize("line_number", [0, 99])
def test_blame_line_rejects_a_line_outside_the_file(small_repo, line_number):
    with pytest.raises(ValueError, match="line"):
        git.blame_line("pkg/limits.py", line_number, path=str(small_repo))


# --- web search -------------------------------------------------------------


@pytest.mark.parametrize(
    "base_url",
    ["http://example.com", "https://127.0.0.1:8000", "http://10.0.0.5:8000"],
)
def test_web_tools_refuse_a_non_local_base_url(base_url):
    with pytest.raises(ValueError, match="local web search API"):
        web_server.search_web(**ASK, query="anything", base_url=base_url)
    with pytest.raises(ValueError, match="local web search API"):
        web_server.fetch_page(**ASK, source_file="page.html", base_url=base_url)


@pytest.mark.parametrize(
    "base_url", ["http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"]
)
def test_web_tools_accept_a_loopback_base_url(base_url):
    web_server._ensure_local_api(base_url)


# --- answer gate ------------------------------------------------------------

CODE = {"type": "codebase", "detail": "pkg/limits.py:1 comment: 'why'"}
COMMIT = {"type": "git_history", "detail": "commit abc123: 'why'"}
DOC = {"type": "design_doc", "detail": "limits.md, Decision: 'why'"}


def test_a_contradicting_source_fails_the_gate_and_is_not_counted():
    gate_result = gate.evaluate_gate([CODE, COMMIT, {**DOC, "contradicts": True}])
    assert gate_result["passes_gate"] is False
    assert gate_result["distinct_source_types"] == ["codebase", "git_history"]
    assert gate_result["contradicting_source_types"] == ["design_doc"]


def test_high_confidence_is_rejected_when_a_source_contradicts():
    with pytest.raises(ValueError, match="contradicts"):
        gate.submit_answer(
            question="Why?",
            answer="Because.",
            confidence="high",
            sources=[CODE, COMMIT, {**DOC, "contradicts": True}],
        )


def test_low_confidence_can_report_a_contradiction():
    result = gate.submit_answer(
        question="Why?",
        answer="The code and the doc disagree.",
        confidence="low",
        sources=[CODE, {**DOC, "contradicts": True}],
        escalation_reason="The doc gives a different reason than the code comment.",
    )
    assert result["escalated"] is True


@pytest.mark.parametrize("confidence", ["medium", "HIGH", ""])
def test_submit_answer_rejects_any_other_confidence(confidence):
    with pytest.raises(ValueError, match="confidence"):
        gate.submit_answer(
            question="Why?",
            answer="Because.",
            confidence=confidence,
            sources=[CODE, COMMIT],
        )


@pytest.mark.parametrize("detail", ["", "   ", None])
def test_a_source_without_detail_is_rejected(detail):
    with pytest.raises(ValueError, match="detail"):
        gate.evaluate_gate([{"type": "codebase", "detail": detail}, COMMIT])


def test_an_empty_answer_is_rejected():
    with pytest.raises(ValueError, match="answer"):
        gate.submit_answer(
            question="Why?", answer=" ", confidence="high", sources=[CODE, COMMIT]
        )


def test_a_blank_escalation_reason_counts_as_missing():
    with pytest.raises(ValueError, match="escalation_reason"):
        gate.submit_answer(
            question="Why?",
            answer="Unclear.",
            confidence="low",
            sources=[CODE],
            escalation_reason="   ",
        )
