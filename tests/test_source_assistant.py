"""Offline checks for native source inspection; no GitHub credentials or model service needed."""

from copy import deepcopy
import json
from pathlib import Path
import re
from time import monotonic
from unittest.mock import MagicMock

import pytest

from knowledge_creation.capabilities.interview import source_repository as github
from knowledge_creation.capabilities.interview.inputs import Seed
from knowledge_creation.capabilities.interview.source_assistant import inspect_source
from knowledge_creation.schemas import KnowledgeCreationError

REPO = "https://github.com/owner/library"
SHA = "f3" * 20


def _file(text: str, focus: str = "", answers: dict | None = None) -> dict:
    result = inspect_source({"kind": "file", "locator": "notes.md", "text": text, "focus": focus}, answers or {})
    Seed.model_validate(result["seed"])
    return result


def _check_evidence(result: dict, documents: dict[str, str]) -> None:
    Seed.model_validate(result["seed"])
    for suggestion in result["seed"]["proposals"]:
        for c in suggestion["citations"]:
            base, lines = c["locator"].rsplit("#", 1)
            match = re.fullmatch(r"L(\d+)(?:-L(\d+))?", lines)
            assert match is not None
            first, last = int(match[1]), int(match[2] or match[1])
            assert c["excerpt"] in "\n".join(documents[base].split("\n")[first - 1 : last])


def test_file_inspection_tracks_changed_content_focus_and_conflicts_without_reading_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "notes.md").write_text("Unselected content must never be used.", encoding="utf-8")
    fetch = MagicMock(side_effect=AssertionError("file inspection contacted the network"))
    monkeypatch.setattr(github, "_get", fetch)
    text = (
        "# Orchard register\n\nThe register helps stewards trace grafts.\n\n"
        "## Constraints\nEach loan must name its custodian.\nReturns must include an inspection.\n\n"
        "## In scope\nWinter pruning records.\n\nAn orchard contains rows.\n"
    )
    answers = {"domain": "Orchard", "scope_out": ["Winter pruning"]}
    previous = deepcopy(answers)
    conflict = _file(text, "custodian", answers)
    assert answers == previous
    assert "Winter pruning" in conflict["question"]
    assert "outside scope" in conflict["question"]
    first, second = _file(text, "custodian"), _file(text, "inspection")
    assert "Each loan must name its custodian" in first["question"]
    assert "Returns must include an inspection" in second["question"]
    assert first["question"] != second["question"]
    assert "Unselected" not in json.dumps(first)
    assert "An orchard" in json.dumps(first["seed"])
    _check_evidence(first, {first["inspected"][0]: text})
    changed = _file(text.replace("custodian", "gardener"), "gardener")
    assert changed["inspected"] != first["inspected"]
    assert "gardener" in changed["question"]
    fetch.assert_not_called()


def test_unknown_focus_and_sparse_evidence_are_reported_not_invented() -> None:
    result = _file("# Orchards\n\n```py\nassert False, 'not evidence'\n```\n", "orbital mechanics")
    assert "orbital mechanics" in result["question"]
    assert "orbital mechanics" in " ".join(result["seed"]["gaps"])
    assert result["seed"]["proposals"][0]["key"] == "domain"
    assert len(result["seed"]["proposals"]) == 1
    assert "not evidence" not in json.dumps(result)
    only_url = _file("https://github.com/owner/other")
    assert not only_url["seed"]["proposals"]
    assert only_url["seed"]["gaps"]


def test_a_relationship_outside_scope_is_not_suggested_as_a_graph_link() -> None:
    text = (
        "# Domain register\n\nA register tracks the status of each case.\n\n## Scope out\nA ledger contains receipts."
    )
    proposals = {p["key"]: p["value"] for p in _file(text)["seed"]["proposals"]}
    assert proposals["domain"] == "Domain register"
    assert proposals["scope_in"] == ["A register tracks the status of each case."]
    assert proposals["scope_out"] == ["A ledger contains receipts."]
    assert "relationships" not in proposals


def _tree(items: dict[str, str], nested: bool = False, sha: str = SHA) -> str:
    return json.dumps(
        {
            "payload": {
                "codeViewTreeRoute" if nested else "codeViewRepoRoute": {
                    "refInfo": {"currentOid": sha},
                    "tree": {"items": [{"path": k, "contentType": v} for k, v in items.items()]},
                }
            }
        }
    )


def test_repo_pins_reads_and_ranks_real_passages_without_following_external_links(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = "/owner/library"
    readme = "# Lending\n\nLinks: [Manual](docs/manual.md), [external](https://elsewhere.test/x.md), [bad](../bad.md)."
    manual = "# Manual\n\nReturns must include the member's receipt."
    source = {
        ("github.com", home): _tree({"README.md": "file", "docs": "directory"}),
        ("raw.githubusercontent.com", f"{home}/{SHA}/README.md"): readme,
        ("github.com", f"{home}/tree/{SHA}/docs"): _tree({"docs/manual.md": "file", "docs/loans.md": "file"}, True),
        ("raw.githubusercontent.com", f"{home}/{SHA}/docs/manual.md"): manual,
        ("raw.githubusercontent.com", f"{home}/{SHA}/docs/loans.md"): "# Loan guide\n\nCheckouts track borrowers.",
    }
    calls = []

    def fetch(host: str, path: str, accept: str, limit: int, deadline: float) -> str:
        calls.append((host, path))
        assert limit > 0
        assert deadline > monotonic()
        return source[(host, path)]

    monkeypatch.setattr(github, "_get", fetch)
    args = {"kind": "repo", "locator": REPO, "focus": "receipt"}
    result = inspect_source(args, {"domain": "local-only-mark"})
    assert len(calls) == 5
    assert not any("local-only-mark" in path or "receipt" in path for _, path in calls)
    assert f"{REPO}/blob/{SHA}/docs/manual.md" in result["inspected"]
    assert "Returns must include the member's receipt." in result["question"]
    documents = {
        loc: source[("raw.githubusercontent.com", loc.replace(f"{REPO}/blob", home))] for loc in result["inspected"]
    }
    _check_evidence(result, documents)
    assert result["method"].startswith("Deterministic")


@pytest.mark.parametrize(
    "locator",
    [
        "http://github.com/a/b",
        "https://github.com:443/a/b",
        "https://host@github.com/a/b",
        "https://github.com/a/b.git",
        "https://github.com/a/b?branch=main",
        "https://github.com/a/b#main",
        "https://github.com/a/b/tree/main",
        "https://github.com/a/..",
        "https://github.com.evil.test/a/b",
        "file:///tmp/file.md",
        "https://github.com/a/b/",
        "https://github.com/a/b%2fc",
    ],
)
def test_reject_noncanonical_repository_before_network(locator: str, monkeypatch: pytest.MonkeyPatch) -> None:
    request = MagicMock()
    monkeypatch.setattr(github, "_get", request)
    with pytest.raises(KnowledgeCreationError, match="bare public"):
        inspect_source({"kind": "repo", "locator": locator}, {})
    request.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        {"kind": "file", "locator": "/private/plan.md", "text": "a"},
        {"kind": "file", "locator": "dir\\plan.md", "text": "a"},
        {"kind": "file", "locator": "name", "text": "\x00abc"},
        {"kind": "file", "locator": "name", "text": "\u00e9" * 8200},
        {"kind": "file", "locator": "name", "text": " \n"},
        {"kind": "repo", "locator": REPO, "text": "do not substitute"},
        {"kind": "file", "locator": "name", "path": "not supplied text"},
    ],
)
def test_reject_unusable_sources(args: dict) -> None:
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        inspect_source(args, {})


@pytest.mark.parametrize(
    ("status", "headers", "body", "message"),
    [
        (301, {"Location": "https://other.test"}, b"", "HTTP 301"),
        (429, {}, b"", "HTTP 429"),
        (200, {"Content-Length": "50"}, b"x", "oversized"),
        (200, {"Content-Length": "3"}, b"x", "incomplete"),
        (200, {"Content-Encoding": "gzip"}, b"", "compressed"),
        (200, {}, b"x" * 9, "limit"),
        (200, {}, b"\xff", "UTF-8"),
    ],
)
def test_https_bounds_no_auth_proxies_redirects_or_retries(
    status: int, headers: dict[str, str], body: bytes, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://not-used.invalid")
    monkeypatch.setenv("GH_TOKEN", "not-used")
    constructor = MagicMock()
    monkeypatch.setattr(github, "HTTPSConnection", constructor)
    conn = constructor.return_value
    response = conn.getresponse.return_value.__enter__.return_value
    response.status = status
    response.getheader.side_effect = headers.get
    response.read1.side_effect = [body, b""]
    with pytest.raises(KnowledgeCreationError, match=message):
        github._get("github.com", "/owner/library", "application/json", 8, monotonic() + 4)
    constructor.assert_called_once()
    assert constructor.call_args.args == ("github.com",)
    assert constructor.call_args.kwargs["timeout"] <= 4
    conn.request.assert_called_once_with(
        "GET",
        "/owner/library",
        headers={
            "User-Agent": "knowledge-creation",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        },
    )
    conn.close.assert_called_once()


def test_unusable_or_unpinned_directory_listing_is_never_used(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = MagicMock(side_effect=[_tree({"docs": "directory"}), _tree({"docs/a.md": "file"}, True, "ac" * 20)])
    monkeypatch.setattr(github, "_get", bad)
    with pytest.raises(KnowledgeCreationError, match="revision"):
        inspect_source({"kind": "repo", "locator": REPO, "focus": "loan"}, {})
    assert bad.call_count == 2
