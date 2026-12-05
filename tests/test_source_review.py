from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

import pytest

from knowledge_creation import lib
from knowledge_creation.capabilities.interview import inputs
from knowledge_creation.schemas import KnowledgeCreationError

CITATION = {"kind": "file", "locator": "reading-room.md:3", "excerpt": "Readers can request a shelf copy."}


def proposal(key: str = "domain", value: object = "Reading room", *citations: dict) -> dict:
    return {"key": key, "value": value, "citations": list(citations) or [CITATION]}


def queue(view: dict, *proposals: dict, gaps: tuple[str, ...] = ()) -> dict:
    return save(view, "save_seed", seed={"proposals": list(proposals), "gaps": list(gaps)})


def save(view: dict, op: str, **arguments: object) -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **arguments})


def read(view: dict) -> dict:
    return lib.interview("read_interview", {"domain_id": view["domain_id"]})


def decide(view: dict, index: int, decision: str, **arguments: object) -> dict:
    return save(view, "save_decision", proposal_id=view["proposals"][index]["id"], decision=decision, **arguments)


def citations(item: dict) -> list[dict]:
    return [s for s in item["sources"] if s["kind"] == "citation"]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "private"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(path))
    return path


def test_launch_is_read_only_and_strictly_validates_seed(home: Path) -> None:
    assert inputs.validate_launch({}) == {}
    seed = {"proposals": [proposal()], "gaps": ["When does a copy leave the room?"]}
    assert inputs.validate_launch({"seed": seed}) == {"seed": seed}
    assert (
        inputs.validate_launch({"seed": {"proposals": [], "gaps": ["No direct evidence."]}})["seed"]["proposals"] == []
    )
    assert not home.exists()


@pytest.mark.parametrize(
    "seed",
    [
        {},
        {"proposals": []},
        {"proposals": [proposal(value=" ")]},
        {"proposals": [proposal(key="scope_in", value="a")]},
        {"proposals": [proposal(key="intent", value=[])]},
        {"proposals": [proposal(value="d" * 129)]},
        {"proposals": [proposal(key="not_a_field")]},
        {"proposals": [proposal()] * 9},
        {"proposals": [{**proposal(), "citations": []}]},
        {"proposals": [{**proposal(), "citations": [CITATION] * 4}]},
        {"proposals": [proposal(value="https://example.org/only-a-link")]},
        {"proposals": [{**proposal(), "status": "accepted"}]},
        {"proposals": [], "gaps": ["gap"] * 9},
        {"proposals": [], "gaps": ["\udfff"]},
        {"proposals": [], "gaps": ["  "]},
        {"proposals": [], "gaps": ["x" * 241]},
        {"proposals": [{**proposal(), "citations": [{**CITATION, "locator": "x" * 513}]}]},
        {"proposals": [{**proposal(), "citations": [{**CITATION, "excerpt": "x" * 481}]}]},
        {
            "proposals": [
                {
                    **proposal(),
                    "citations": [
                        {
                            **CITATION,
                            "excerpt": "[Read more](https://example.org/)",
                        }
                    ],
                }
            ]
        },
        {
            "proposals": [
                {**proposal(), "citations": [{**CITATION, "excerpt": "https://example.org/ https://example.org/"}]}
            ]
        },
        {"proposals": [{**proposal(), "citations": [{**CITATION, "excerpt": CITATION["locator"]}]}]},
        {"proposals": [{**proposal(), "citations": [{**CITATION, "kind": "other"}]}]},
    ],
)
def test_bad_seed_fails_before_create_or_write(home: Path, seed: dict) -> None:
    with pytest.raises(KnowledgeCreationError):
        inputs.validate_launch({"seed": seed})
    assert not home.exists()
    view = lib.interview("create_interview", {})
    with pytest.raises(KnowledgeCreationError):
        save(view, "save_seed", seed=seed)
    assert read(view) == view


def test_out_of_order_drafts_require_review_and_do_not_authorize_writes(home: Path) -> None:
    view = lib.interview("create_interview", {})
    first = queue(
        view, proposal("principles", ["Keep a shelf copy"]), proposal("intent", "Help readers"), gaps=("Hours?",)
    )
    assert first["answers"] == {}
    assert first["graph"] == view["graph"]
    assert first["question"]["key"] == "domain"
    assert first["gaps"] == ["Hours?"]
    assert [p["status"] for p in first["proposals"]] == ["pending", "pending"]
    assert all(re.fullmatch(r"[a-f0-9]{32}", p["id"]) for p in first["proposals"])
    accepted = decide(first, 0, "accept")
    assert accepted["answers"] == {"principles": ["Keep a shelf copy"]}
    assert accepted["question"]["key"] == "domain"
    assert accepted["proposals"][0]["status"] == "accepted"
    assert (
        citations(accepted["graph"]["nodes"][0])[0].items()
        >= {
            "kind": "citation",
            "source_kind": "file",
            "locator": CITATION["locator"],
            "excerpt": CITATION["excerpt"],
        }.items()
    )
    with pytest.raises(KnowledgeCreationError, match="revision"):
        decide(first, 1, "accept")
    with pytest.raises(KnowledgeCreationError):
        decide(accepted, 1, "reject", value="stray")
    rejected = decide(accepted, 1, "reject")
    assert rejected["answers"] == accepted["answers"]
    assert rejected["graph"] == accepted["graph"]
    with pytest.raises(KnowledgeCreationError):
        decide(rejected, 1, "accept")
    assert read(rejected) == rejected
    note = lib.interview("export_handoff", {"domain_id": rejected["domain_id"]})["handoff_note"]
    assert len(note) == 8
    assert note["intent"] == ""
    assert note["principles"] == ["Keep a shelf copy"]


def test_citation_order_dedup_is_stable_and_gap_only_enrichment_is_possible(home: Path) -> None:
    view = lib.interview("create_interview", {})
    other = {**CITATION, "kind": "repo", "locator": "reading-room/README.md"}
    a = proposal("domain", "Reading room", CITATION, other)
    b = proposal("domain", "Reading room", other, CITATION)
    first = queue(view, a, b, gaps=("hours?", "hours?"))
    assert len(first["proposals"]) == len(first["gaps"]) == 1
    done = decide(first, 0, "reject")
    repeat = queue(done, b)
    assert repeat == done
    more = queue(repeat, gaps=("loan policy?",))
    assert more["proposals"] == done["proposals"]
    assert more["gaps"] == ["hours?", "loan policy?"]


def test_manual_edits_preserve_only_unchanged_item_evidence(home: Path) -> None:
    view = lib.interview("create_interview", {})
    queued = queue(view, proposal("scope_in", ["shelf", "book", "periodical"]))
    accepted = decide(queued, 0, "accept", value=["book", "expert added", "shelf"])
    nodes = {n["label"]: n for n in accepted["graph"]["nodes"]}
    assert citations(nodes["book"])
    assert citations(nodes["shelf"])
    assert not citations(nodes["expert added"])
    changed = save(accepted, "save_answer", key="scope_in", value=["expert added", "book", "later"])
    again = save(changed, "save_answer", key="scope_in", value=["shelf", "book", "later"])
    by_name = {n["label"]: n for n in again["graph"]["nodes"]}
    assert not citations(by_name["shelf"])  # Restoring a removed answer manually is not renewed approval.
    assert citations(by_name["book"])[0]["index"] == 1
    assert not citations(by_name["later"])
    assert by_name["book"]["id"] == nodes["book"]["id"]
    assert read(again) == again


def test_relationship_sources_and_edited_replacement_stay_distinct(home: Path) -> None:
    view = lib.interview("create_interview", {})
    link = {"from": "Shelf", "to": "Copy", "hint": "contains"}
    view = decide(queue(view, proposal("relationships", [link])), 0, "accept")
    assert all(citations(n) for n in view["graph"]["nodes"])
    assert citations(view["graph"]["edges"][0])
    other = {**link, "hint": "describes"}
    changed = save(view, "save_answer", key="relationships", value=[other])
    assert not citations(changed["graph"]["edges"][0])
    assert not any(citations(n) for n in changed["graph"]["nodes"])
    duplicate = decide(queue(changed, proposal("intent", "See copies")), 1, "accept", value="Manual purpose")
    assert not citations(next(n for n in duplicate["graph"]["nodes"] if n["label"] == "Manual purpose"))


def test_old_docs_gain_defaults_without_a_revision_or_id_change(home: Path) -> None:
    initial = lib.interview("create_interview", {})
    before = save(initial, "save_answer", key="domain", value="Reading room")
    legacy = {k: before[k] for k in ("answers", "sample", "mapping")}
    path = home / f"{before['domain_id']}.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE interview SET document=?", (json.dumps(legacy),))
    restored = read(before)
    for key in ("revision", "graph", "diff", "answers", "domain_id"):
        assert restored[key] == before[key]
    assert restored["proposals"] == restored["gaps"] == []
    assert queue(restored, proposal("intent", "Find a copy"))["revision"] == before["revision"] + 1


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/repo",
        "[Read the docs](https://example.org/page_(work))",
        "example.org/docs",
        "https://example.org/" + "a" * 140,
    ],
)
def test_url_only_domain_is_not_an_answer(home: Path, url: str) -> None:
    view = lib.interview("create_interview", {})
    with pytest.raises(KnowledgeCreationError, match=r"source|Source"):
        save(view, "save_answer", key="domain", value=url)
    assert read(view) == view


def test_bound_rejects_entire_batch_instead_of_dropping_history(home: Path) -> None:
    view = lib.interview("create_interview", {})
    for batch in range(8):
        view = queue(view, *(proposal("intent", f"Purpose {batch}:{i}") for i in range(8)))
    assert len(view["proposals"]) == 64
    with pytest.raises(KnowledgeCreationError, match=r"limit|64"):
        queue(view, proposal("scope_in", ["new"]), gaps=("also new",))
    assert read(view) == view


def test_file_inspection_returns_unapplied_seed(home: Path) -> None:
    view = lib.interview("create_interview", {})
    args = {
        "domain_id": view["domain_id"],
        "kind": "file",
        "locator": "room.md",
        "text": "# Reading room\n\n## Purpose\n\nReaders can request a shelf copy.",
    }
    result = lib.interview("inspect_source", args)
    assert result["seed"]["proposals"]
    assert result["question"]
    assert result["inspected"]
    assert view["domain_id"] not in json.dumps(result)
    assert read(view) == view
    queued = save(view, "save_seed", seed=result["seed"])
    assert queued["answers"] == {}


def test_external_operations_run_after_the_private_connection_closes(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from knowledge_creation.capabilities.interview import intelligence, source_assistant

    view = queue(lib.interview("create_interview", {}), proposal(), proposal("intent", "Do not send me"))
    proposal_id = view["proposals"][0]["id"]
    opened = []
    connect = sqlite3.connect

    def track(*args, **kwargs):
        db = connect(*args, **kwargs)
        opened.append(db)
        return db

    monkeypatch.setattr(sqlite3, "connect", track)

    def assert_closed() -> None:
        assert len(opened) == 1
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            opened.pop().execute("SELECT 1")

    def inspect(args: dict, answers: dict) -> dict:
        assert_closed()
        assert set(args) == {"kind", "locator"}
        assert answers == {}
        return {"test": "inspected"}

    def reason(args: dict, proposals: list) -> dict:
        assert_closed()
        assert args["consent"] is True
        assert [p["id"] for p in proposals] == [proposal_id]
        return {"test": "reasoned"}

    monkeypatch.setattr(source_assistant, "inspect_source", inspect)
    monkeypatch.setattr(intelligence, "reason", reason)
    assert lib.interview(
        "inspect_source",
        {"domain_id": view["domain_id"], "kind": "repo", "locator": "https://github.com/owner/project"},
    ) == {"test": "inspected"}
    assert save(view, "reason_evidence", proposal_ids=[proposal_id], consent=True) == {"test": "reasoned"}
    assert read(view) == view


def test_consent_revision_selection_and_provider_configuration_fail_closed(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KNOWLEDGE_CREATION_OPENAI_KEY", raising=False)
    monkeypatch.delenv("KNOWLEDGE_CREATION_OPENAI_MODEL", raising=False)
    view = queue(lib.interview("create_interview", {}), proposal())
    assert view["intelligence"] == {"available": False, "provider": "OpenAI", "model": None}
    ident = view["proposals"][0]["id"]
    args = {
        "domain_id": view["domain_id"],
        "expected_revision": view["revision"],
        "proposal_ids": [ident],
        "consent": True,
    }
    for overrides in (
        {"consent": False},
        {"consent": 1},
        {"consent": "true"},
        {"expected_revision": 0},
        {"proposal_ids": []},
        {"proposal_ids": [ident, ident]},
        {"proposal_ids": ["0" * 32]},
        {},
    ):
        with pytest.raises(KnowledgeCreationError):
            lib.interview("reason_evidence", {**args, **overrides})
    assert read(view) == view
