from copy import deepcopy
import json
from typing import Any

import pytest

from knowledge_creation.capabilities.interview import dialogue, sample
from knowledge_creation.schemas import KnowledgeCreationError

ANSWERS: dict[str, Any] = {
    "domain": "Reading room",
    "intent": "Help readers find a copy",
    "scope_in": ["Shelf", "Copy"],
    "scope_out": ["Loans"],
    "focal_points": ["Shelf", "Copy"],
    "principles": ["Keep the shelf mark"],
    "stage2_notes": [{"entity": "Shelf", "type_hint": "ambiguous", "evidence": "Sometimes we mean the section"}],
    "relationships": [{"from": "Shelf", "to": "Copy", "hint": "contains"}],
}


def test_one_reflective_question_at_a_time_then_exact_handoff() -> None:
    state = dialogue.empty()
    assert state == {"answers": {}, "sample": None, "mapping": None}
    answers = state["answers"]
    assert dialogue.question(answers) == {
        "key": "domain",
        "prompt": "Tell me about the domain you want to model.",
        "stage": 1,
        "kind": "text",
    }
    previous: list[str] = []
    kinds = ["text", "text", "lines", "lines", "lines", "lines", "types", "links"]
    for (key, value), kind in zip(ANSWERS.items(), kinds, strict=True):
        q = dialogue.question(answers)
        assert q is not None
        assert (q["key"], q["kind"], q["stage"]) == (key, kind, 1 if kind in ("text", "lines") else 2)
        if key != "domain":
            assert q["prompt"].count("?") == 1
        if q["stage"] == 1:
            if previous:
                assert any(word in q["prompt"] for word in previous)
            assert not any(word in q["prompt"].lower() for word in ("sst", "spacelike", "timelike", "virtual"))
        previous.extend(value if kind == "lines" else [value] if kind == "text" else [])
        assert dialogue.save_answer(answers, key, deepcopy(value)) is None
    assert dialogue.question(answers) is None
    assert dialogue.handoff(answers) == ANSWERS
    assert dialogue.empty()["answers"] == {}


def test_edits_and_explicit_gaps_never_invent_evidence() -> None:
    answers: dict[str, Any] = {}
    expected = {key: "" if isinstance(value, str) else [] for key, value in ANSWERS.items()}
    assert dialogue.handoff(answers) == expected
    for key, gap in expected.items():
        dialogue.save_answer(answers, key, gap)
    assert dialogue.question(answers) is None
    assert sample.graph({**dialogue.empty(), "answers": answers}) == {"nodes": [], "edges": []}
    values = ["Only this"]
    dialogue.save_answer(answers, "scope_in", values)
    values.append("not saved")
    exported = dialogue.handoff(answers)
    assert exported["scope_in"] == ["Only this"]
    exported["scope_in"].clear()
    assert answers["scope_in"] == ["Only this"]
    assert dialogue.question(answers) is None


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("domain", 1),
        ("domain", "d" * 129),
        ("intent", "i" * 1025),
        ("scope_out", "wrong shape"),
        ("focal_points", ["x"] * 17),
        ("scope_in", ["y" * 257]),
        ("principles", [17]),
        ("stage2_notes", [{"entity": "A", "type_hint": "fact", "evidence": "A"}]),
        ("stage2_notes", [{"entity": "A", "type_hint": "ambiguous"}]),
        ("relationships", [{"from": "A", "to": "B", "hint": "proves"}]),
        ("relationships", [{"from": "A", "to": "B", "hint": "causes", "approved": True}]),
        ("other", []),
    ],
)
def test_bad_edits_are_named_and_atomic(key: str, invalid: object) -> None:
    answers = deepcopy(ANSWERS)
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        dialogue.save_answer(answers, key, invalid)
    assert answers == ANSWERS


def test_future_answers_are_not_taken_out_of_turn() -> None:
    answers: dict[str, Any] = {}
    with pytest.raises(KnowledgeCreationError, match="domain"):
        dialogue.save_answer(answers, "intent", "jump ahead")
    assert not answers


@pytest.mark.parametrize(
    ("fmt", "text", "columns", "rows"),
    [
        ("csv", 'a,b\r\n"a,1"," b \n2"\r\n', ["a", "b"], [{"a": "a,1", "b": " b \n2"}]),
        ("tsv", 'a\tb\n"x\ty"\t007\n', ["a", "b"], [{"a": "x\ty", "b": "007"}]),
        (
            "json",
            '[{"b":null,"a":false},{"c":7,"a":"false"}]',
            ["b", "a", "c"],
            [{"b": None, "a": False}, {"c": 7, "a": "false"}],
        ),
    ],
)
def test_parse_preserves_paste_order_and_actual_values(fmt: str, text: str, columns: list, rows: list) -> None:
    assert sample.parse_sample(text, fmt) == {"format": fmt, "text": text, "columns": columns, "rows": rows}


@pytest.mark.parametrize(
    ("fmt", "text"),
    [
        ("yaml", "a: b"),
        ("csv", "a,a\n1,2"),
        ("tsv", "a\t \n1\t2"),
        ("csv", "a,b\n1\n"),
        ("csv", "a,b\n1,2,3\n"),
        ("csv", 'a,b\n1,"not closed'),
        ("csv", ""),
        ("csv", "x,y\n"),
        ("json", "{not json"),
        ("json", "{}"),
        ("json", "[]"),
        ("json", '[{"x":0,"x":1}]'),
        ("json", '[{"x":[1]}]'),
        ("json", '[{"x":{"k":0}}]'),
        ("json", "[false]"),
        ("json", '[{"x":NaN}]'),
        ("json", '[{"x":1e9999}]'),
        ("json", '[{"x":1e-9999}]'),
        ("json", '[{"x":0.' + "0" * 255 + "}]"),
        ("json", '[{"x":0.99999999999999999}]'),
        ("json", '[{"x":9007199254740993}]'),
        ("json", '[{"x":"\\ud800"}]'),
        ("csv", "x\n" + "z\n" * 31),
        ("csv", ",".join(str(i) for i in range(13)) + "\n" + ",".join(["a"] * 13)),
        ("csv", "x\n" + "z" * 257),
        ("json", json.dumps([{"x": "\N{LATIN SMALL LETTER A WITH GRAVE}" * 256}] * 32, ensure_ascii=False)),
        ("json", "[" * 1500 + "]" * 1500),
    ],
)
def test_malformed_or_over_budget_samples_raise_domain_error(fmt: str, text: str) -> None:
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        sample.parse_sample(text, fmt)


def test_limits_include_the_boundary_and_count_utf8_bytes() -> None:
    text = json.dumps([{str(c): "v" * 256 if c == 11 else 0 for c in range(12)}] * 30)
    padded = text.ljust(16 * 1024)
    assert len(sample.parse_sample(padded, "json")["rows"]) == 30
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        sample.parse_sample(padded.replace('"v', '"\N{LATIN SMALL LETTER A WITH GRAVE}', 1), "json")


@pytest.mark.parametrize(("source", "target", "label"), [("z", "b", "rel"), ("a", "a", "rel"), ("a", "b", " ")])
def test_mapping_requires_two_existing_columns_and_an_authored_label(source: str, target: str, label: str) -> None:
    parsed = sample.parse_sample("a,b\n1,2", "csv")
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        sample.validate_mapping(parsed, source, target, label)


def test_first_answer_and_undecided_hints_have_inspectable_non_sample_sources() -> None:
    state = dialogue.empty()
    dialogue.save_answer(state["answers"], "domain", "Shelf")
    first = sample.graph(state)
    assert len(first["nodes"]) == 1
    assert (
        first["nodes"][0].items()
        >= {
            "kind": "interview-answer",
            "label": "Shelf",
        }.items()
    )
    assert first["nodes"][0]["sources"] == [{"kind": "answer", "key": "domain", "value": "Shelf"}]
    assert not first["edges"]
    state["answers"] = deepcopy(ANSWERS)
    state["sample"] = sample.parse_sample("a,b\nShelf,Copy", "csv")
    state["mapping"] = sample.validate_mapping(state["sample"], "a", "b", "contains")
    actual = sample.graph(state)
    assert {node["kind"] for node in actual["nodes"] if node["label"] == "Shelf"} == {
        "interview-answer",
        "entity-hint",
        "sample-value",
    }
    hint = next(node for node in actual["nodes"] if node["kind"] == "entity-hint" and node["label"] == "Shelf")
    assert {"kind": "answer", "key": "stage2_notes", "index": 0, "value": ANSWERS["stage2_notes"][0]} in hint["sources"]
    assert {edge["kind"] for edge in actual["edges"]} == {"relationship-hint", "sample-link"}
    relation = next(edge for edge in actual["edges"] if edge["kind"] == "relationship-hint")
    assert relation["sources"] == [
        {"kind": "answer", "key": "relationships", "index": 0, "value": ANSWERS["relationships"][0]}
    ]
    assert {edge[k] for edge in actual["edges"] for k in ("from", "to")} <= {item["id"] for item in actual["nodes"]}


def test_repeated_cells_self_links_and_provenance_only_differences() -> None:
    state = dialogue.empty()
    state["sample"] = sample.parse_sample("left,right\nSame,Same", "csv")
    assert not sample.graph(state)["edges"]
    state["mapping"] = sample.validate_mapping(state["sample"], "left", "right", "appeared alongside")
    assert state["mapping"] == {"source": "left", "target": "right", "label": "appeared alongside"}
    before = sample.graph(state)
    (node,) = before["nodes"]
    (edge,) = before["edges"]
    assert node["id"] == edge["from"] == edge["to"]
    assert node["sources"] == [
        {"kind": "cell", "format": "csv", "row": 1, "column": column, "value": "Same"} for column in ("left", "right")
    ]
    assert edge["sources"] == [
        {
            "kind": "row",
            "format": "csv",
            "row": 1,
            "source": {"column": "left", "value": "Same"},
            "target": {"column": "right", "value": "Same"},
        }
    ]
    state["sample"] = sample.parse_sample("left,right\nSame,Same\nSame,Same", "csv")
    after = sample.graph(state)
    assert len(after["nodes"][0]["sources"]) == 4
    assert len(after["edges"][0]["sources"]) == 2
    delta = sample.diff(before, after)
    assert delta["added"] == delta["removed"] == []
    assert {item["id"] for item in delta["changed"]} == {node["id"], edge["id"]}
    assert all(set(item) == {"id", "label", "kind"} for item in delta["changed"])
    assert sample.diff(after, sample.graph(deepcopy(state))) == {"added": [], "removed": [], "changed": []}
    assert (
        sample.diff(before, {"nodes": [], "edges": []})["removed"]
        == sample.diff({"nodes": [], "edges": []}, before)["added"]
    )


def test_sparse_null_or_blank_cells_do_not_generate_synthetic_links() -> None:
    state = dialogue.empty()
    state["sample"] = sample.parse_sample('[{"a":false,"b":0},{"a":"false","b":null},{"b":"  "}]', "json")
    state["mapping"] = sample.validate_mapping(state["sample"], "a", "b", "compared")
    graph = sample.graph(state)
    assert len(graph["edges"]) == 1
    assert len(graph["nodes"]) == 3
    assert graph["edges"][0]["from"] != graph["edges"][0]["to"]
    assert {source["row"] for n in graph["nodes"] for source in n["sources"]} == {1, 2}


@pytest.mark.parametrize("state", [{}, {**dialogue.empty(), "mapping": {}}, {**dialogue.empty(), "sample": {}}])
def test_invalid_graph_inputs_raise_a_named_error(state: dict) -> None:
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        sample.graph(state)


def test_invalid_diff_does_not_report_an_evidence_free_addition() -> None:
    with pytest.raises(KnowledgeCreationError, match=r".+"):
        sample.diff(
            {"nodes": [], "edges": []}, {"nodes": [{"id": "x", "label": "X", "kind": "sample-value"}], "edges": []}
        )
