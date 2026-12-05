"""Projection goldens and batched parity with the actual packaged browser engine."""

import builtins
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from knowledge_creation.capabilities.interview import playground
from knowledge_creation.schemas import KnowledgeCreationError

type Item = dict[str, Any]

_ENGINE = Path(__file__).resolve().parents[1] / "src/knowledge_creation/ui/playground_engine.js"
_LITERAL: Item = {
    "kind": "literal",
    "field": "event",
    "equals": "example",
    "source": "left",
    "target": "right",
    "relation": "points to",
}
_NODE = r"""
const fs = require('node:fs');
global.window = {};
require(process.argv[1]);
globalThis.__playgroundExecuted = false;
global.eval = global.Function = () => { throw Error('Evidence must not execute'); };
const prototype = JSON.stringify(Reflect.ownKeys(Object.prototype));
const results = JSON.parse(fs.readFileSync(0, 'utf8')).map(args => {
    const before = JSON.stringify(args);
    let output;
    try { output = {result: window.playgroundEngine.project(args)}; }
    catch (error) { output = {error: String(error.message || error)}; }
    if (JSON.stringify(args) !== before) throw Error('Input mutated');
    if (globalThis.__playgroundExecuted) throw Error('Evidence executed');
    if (JSON.stringify(Reflect.ownKeys(Object.prototype)) !== prototype) throw Error('Prototype mutated');
    return output;
});
process.stdout.write(JSON.stringify(results));
"""


def _row(ident: str, **fields: Any) -> Item:
    return {"id": ident, "layer": "observed", "label": ident, "fields": fields}


def _case(rows: list[Item], kind: Any = "usage", **rule: Any) -> Item:
    return {"records": rows, "rule": {"kind": kind, **rule}}


def _js(cases: list[Item]) -> list[Item]:
    assert _ENGINE.is_file(), f"Missing packaged engine: {_ENGINE}"
    proc = subprocess.run(
        ["node", "--eval", _NODE, str(_ENGINE)],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    assert not proc.stderr
    return json.loads(proc.stdout)


def _projects(*cases: Item) -> list[Item]:
    before = json.dumps(cases)
    results = [playground.project(case) for case in cases]
    assert json.dumps(cases) == before
    assert _js(list(cases)) == [{"result": result} for result in results]
    for case, result in zip(cases, results, strict=True):
        assert set(result) == {"nodes", "edges", "matches"}
        ids = [row["id"] for row in case["records"]]
        assert [m["id"] for m in result["matches"]] == ids
        for match in result["matches"]:
            assert set(match) == {"id", "matched", "reason"}
            assert type(match["matched"]) is bool
            assert isinstance(match["reason"], str)
            assert match["reason"].strip()
        for group, keys in (("nodes", {"id", "name", "sources"}), ("edges", {"id", "from", "to", "label", "sources"})):
            assert len({item["id"] for item in result[group]}) == len(result[group])
            for item in result[group]:
                assert set(item) == keys
                assert item["sources"]
                assert item["sources"] == [ident for ident in ids if ident in item["sources"]]
    return results


def _empty(result: Item) -> None:
    assert result["nodes"] == result["edges"] == []
    assert not any(m["matched"] for m in result["matches"])


def _edge(result: Item, ids: list[str], source: str = "E", target: str = "T", label: str = "used tool") -> None:
    (edge,) = result["edges"]
    assert edge["from"] != edge["to"]
    assert (edge["label"], edge["sources"]) == (label, ids)
    assert {n["id"]: (n["name"], n["sources"]) for n in result["nodes"]} == {
        edge["from"]: (source, ids),
        edge["to"]: (target, ids),
    }
    assert [m["id"] for m in result["matches"] if m["matched"]] == ids


def _usage(request: bool = False, **start: Any) -> list[Item]:
    call = {"scope": "s", "episode": "E", "tool": "T", "call_id": "c"}
    rows = [
        _row("e", event="episode.known", scope="s", episode="E"),
        _row("t", event="tool.class", scope="s", tool="T"),
    ]
    if request:
        rows.append(_row("q", event="tool.requested", **call))
    rows.append(_row("s", event="tool.started", **{**call, **start}))
    return rows


def test_schema_empty_and_inclusive_budgets() -> None:
    schema = playground.schema()
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"records", "rule"}
    records = schema["properties"]["records"]
    assert records["maxItems"] == 160
    assert records["items"]["properties"]["fields"]["maxProperties"] == 12
    assert records["items"]["properties"]["label"]["maxLength"] == 1024
    rules = schema["properties"]["rule"]["oneOf"]
    assert {r["properties"]["kind"]["const"] for r in rules} == {"literal", "usage", "origin"}
    assert all(r["additionalProperties"] is False for r in rules)
    text = "\N{GRINNING FACE}" * 1024
    rows = [_row(str(i), **{str(j): j for j in range(12)}) for i in range(160)]
    rows[0].update(id=text, label=text, layer="scratch")
    rows[0]["fields"]["0"] = text
    cases = [_case([], kind) for kind in ("usage", "origin")]
    for result in _projects(*cases, _case([], **_LITERAL), _case(rows)):
        _empty(result)
    records["maxItems"] = 16
    assert playground.schema()["properties"]["records"]["maxItems"] == 160


def test_literal_types_absence_and_endpoint_identity() -> None:
    values = [False, 0, "false", "0", None]
    rows = [_row(str(i), event=v, left=v, right="R") for i, v in enumerate(values)]
    rows.append(_row("absent", left="L", right="R"))
    cases = [_case(rows, **{**_LITERAL, "equals": v}) for v in values]
    for i, result in enumerate(_projects(*cases)):
        if i == 4:
            _empty(result)
        else:
            _edge(result, [str(i)], ["false", "0", "false", "0"][i], "R", "points to")
    null_rows = [_row("null", event=None, left="L", right="R"), rows[-1]]
    _edge(_projects(_case(null_rows, **{**_LITERAL, "equals": None}))[0], ["null"], "L", "R", "points to")
    result = _projects(_case(rows[:4], **{**_LITERAL, "field": "right", "equals": "R"}))[0]
    assert len({e["from"] for e in result["edges"]}) == 4
    assert len(result["nodes"]) == 5


def test_literal_arbitrary_names_are_inert_and_duplicate_provenance_retracts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builtins, "_playground_executed", False, raising=False)
    code = "__import__('builtins').setattr(__import__('builtins'), '_playground_executed', True)"
    js = "(()=>{globalThis.__playgroundExecuted=true})()"
    for field, left, right in [("__proto__", "constructor", "toString"), ("a.b", "x[0]", "hasOwnProperty")]:
        rule = {**_LITERAL, "field": field, "equals": code, "source": left, "target": right, "relation": js}
        rows = [_row(ident, **{field: code, left: code, right: js}) for ident in ("z", "__proto__")]
        rows[1]["layer"] = "scratch"
        both, single = _projects(_case(rows, **rule), _case(rows[1:], **rule))
        _edge(both, ["z", "__proto__"], code, js, js)
        _edge(single, ["__proto__"], code, js, js)
        assert both["edges"][0]["id"] == single["edges"][0]["id"]
        del rows[0]["fields"][left]
        _empty(_projects(_case(rows[:1], **rule))[0])
    assert vars(builtins)["_playground_executed"] is False


def test_origin_requires_nonblank_names_and_exact_false() -> None:
    fields = {"event": "kind.declared", "kind": "native.sounding", "version": "v1", "native_event": False}
    variants = [fields, *[{**fields, "native_event": v} for v in (True, None, 0, "false")]]
    variants += [
        {k: v for k, v in fields.items() if k != "native_event"},
        {**fields, "kind": " "},
        {**fields, "version": 1},
    ]
    rows = [_row(str(i), **v) for i, v in enumerate(variants)]
    _edge(_projects(_case(rows, "origin"))[0], ["0"], "native.sounding", "v1", "Core kind at")


def test_mapped_start_alone_and_agreeing_requests_are_witnesses() -> None:
    rows = _usage(True)
    rows.insert(0, _row("extra", **rows[2]["fields"]))
    full, alone = _projects(_case(rows), _case(_usage()))
    _edge(full, ["extra", "e", "t", "q", "s"])
    _edge(alone, ["e", "t", "s"])
    assert full["edges"][0]["id"] == alone["edges"][0]["id"]
    missing = [
        _case([r for r in rows if r["fields"]["event"] != event])
        for event in ("tool.started", "episode.known", "tool.class")
    ]
    for result in _projects(*missing):
        _empty(result)


def test_request_supplies_only_an_absent_tool_not_a_malformed_one() -> None:
    absent = _usage(True)
    del absent[-1]["fields"]["tool"]
    cases = [_case(absent), *[_case(_usage(True, tool=v)) for v in (None, False, 0, " ")]]
    results = _projects(*cases)
    _edge(results[0], ["e", "t", "q", "s"])
    for result in results[1:]:
        _empty(result)


def test_attempt_identity_is_typed_optional_and_never_borrows() -> None:
    cases = []
    for start, request in [
        ({}, {"attempt": 0}),
        ({"attempt": 0}, {"attempt": "0"}),
        ({"attempt": 0}, {"attempt": 1}),
        ({"attempt": 0}, {"attempt": 0}),
    ]:
        rows = _usage(True, **start)
        del rows[-1]["fields"]["tool"]
        rows[2]["fields"].update(request)
        cases.append(_case(rows))
    results = _projects(*cases)
    for result in results[:3]:
        _empty(result)
    _edge(results[3], ["e", "t", "q", "s"])


def test_attempt_conflicts_block_but_separate_attempts_do_not_conflate() -> None:
    rows = _usage(attempt=0)
    rows += [_row("u", event="tool.class", scope="s", tool="U"), _row("other", **{**rows[-1]["fields"], "tool": "U"})]
    conflict = _case(deepcopy(rows))
    rows[-1]["fields"]["attempt"] = 1
    blocked, separate = _projects(conflict, _case(rows))
    _empty(blocked)
    assert len(separate["edges"]) == 2
    assert {tuple(e["sources"]) for e in separate["edges"]} == {("e", "t", "s"), ("e", "u", "other")}
    assert len({e["to"] for e in separate["edges"]}) == 2
    rows = _usage(True)
    rows[2]["fields"]["episode"] = "other"
    _empty(_projects(_case(rows))[0])


def test_attempt_values_must_be_nonblank_text_or_nonnegative_safe_integers() -> None:
    values = [False, None, -1, 0.5, 2**53, " ", 0, "0", 2**53 - 1]
    for value, result in zip(values, _projects(*[_case(_usage(attempt=v)) for v in values]), strict=True):
        if (type(value) is str and value.strip()) or (type(value) is int and 0 <= value <= 2**53 - 1):
            _edge(result, ["e", "t", "s"])
        else:
            _empty(result)


def test_native_starts_are_unclassified_unless_absent_or_exact_false() -> None:
    cases = [_case(_usage(native_event=v)) for v in (True, None, 0, "false", False)]
    results = _projects(*cases, _case(_usage()))
    for result in results[:4]:
        _empty(result)
    for result in results[4:]:
        _edge(result, ["e", "t", "s"])


def test_native_requests_cannot_fill_but_do_not_veto_a_standalone_mapped_start() -> None:
    cases = []
    for flag in (True, None, 0, "false", False):
        rows = _usage(True)
        rows[2]["fields"]["native_event"] = flag
        cases.append(_case(deepcopy(rows)))
        del rows[-1]["fields"]["tool"]
        cases.append(_case(rows))
    results = _projects(*cases)
    for i in range(0, 8, 2):
        _edge(results[i], ["e", "t", "s"])
        _empty(results[i + 1])
    for result in results[8:]:
        _edge(result, ["e", "t", "q", "s"])


def test_projection_flags_distinguish_false_bad_type_and_unrelated_context() -> None:
    cases = []
    for index in range(4):
        rows = _usage(True)
        rows[index]["fields"]["tool_projection"] = False
        cases.append(_case(rows))
    cases.append(_case([*_usage(), _row("context", scope="s", episode="E", tool_projection=False)]))
    for result in _projects(*cases):
        _empty(result)
    cases = [_case(_usage(tool_projection=v)) for v in (False, 0, "false", None)]
    results = _projects(*cases)
    false_reason = results[0]["matches"][-1]["reason"]
    for result in results[1:]:
        _empty(result)
        assert result["matches"][-1]["reason"] != false_reason
        assert any(word in result["matches"][-1]["reason"].lower() for word in ("type", "boolean"))
    unrelated = _row("unrelated", scope="s", episode="E", tool_projection="false")
    _edge(_projects(_case([*_usage(), unrelated]))[0], ["e", "t", "s"])


def test_scopes_episodes_and_returns_never_supply_missing_usage_identity() -> None:
    rows = _usage()
    rows.append(_row("return", **{**rows[-1]["fields"], "event": "tool.returned", "success": True}))
    rows[-2]["fields"]["scope"] = "other"
    _empty(_projects(_case(rows))[0])
    second = _usage(episode="E2", call_id="c2")
    second[0]["fields"]["episode"] = "E2"
    second[0]["id"], second[-1]["id"] = "e2", "s2"
    result = _projects(_case([*_usage(), second[0], second[-1]]))[0]
    assert len({e["from"] for e in result["edges"]}) == 2
    assert {tuple(e["sources"]) for e in result["edges"]} == {("e", "t", "s"), ("t", "e2", "s2")}


def test_identically_named_episodes_and_tools_in_other_scopes_remain_distinct() -> None:
    first, second = _usage(), _usage()
    for row in second:
        row["fields"]["scope"] = "another"
        row["id"] = "another:" + row["id"]
    (result,) = _projects(_case([*first, *second]))
    assert len(result["nodes"]) == 4
    assert {tuple(e["sources"]) for e in result["edges"]} == {tuple(r["id"] for r in rows) for rows in (first, second)}
    assert len({e[k] for e in result["edges"] for k in ("from", "to")}) == 4


def test_request_or_return_without_a_start_explains_uncertainty() -> None:
    rows = _usage(True)[:-1]
    rows.append(_row("return", **{**rows[-1]["fields"], "event": "tool.returned", "success": True}))
    (result,) = _projects(_case(rows))
    _empty(result)
    reasons = {m["id"]: m["reason"] for m in result["matches"]}
    assert "start" in reasons["q"]
    assert "success" in reasons["return"]


def test_invalid_envelopes_and_budgets_raise_useful_errors_in_both_engines() -> None:
    cases = [_case([], "unsupported"), _case([_row("same"), {**_row("same"), "layer": "scratch"}])]
    cases += [_case([_row(str(i)) for i in range(161)]), _case([_row("r", **{str(i): 0 for i in range(13)})])]
    cases += [_case([_row("r", x="x" * 1025)]), _case([_row("r", x={})]), {"records": []}]
    cases += [_case([], **{**_LITERAL, "source": "right"}), _case([_row(" ")]), _case([_row("r", x=10**400)])]
    for case in cases:
        before = json.dumps(case)
        with pytest.raises(KnowledgeCreationError) as exc:
            playground.project(case)
        assert str(exc.value).strip()
        assert json.dumps(case) == before
    for result in _js(cases):
        assert set(result) == {"error"}
        assert result["error"].strip()
    for value in (float("nan"), float("inf"), 10**400):
        with pytest.raises(KnowledgeCreationError):
            playground.project(_case([_row("r", x=value)]))


def test_finite_large_numbers_are_cells_not_safe_numeric_identities() -> None:
    rows = [_row("r", event="example", left="L", right="R", unused=sys.float_info.max)]
    normal, unsafe, quoted = deepcopy(rows), deepcopy(rows), deepcopy(rows)
    unsafe[0]["fields"]["left"] = 2**53
    quoted[0]["fields"]["left"] = str(2**53)
    results = _projects(*[_case(r, **_LITERAL) for r in (normal, unsafe, quoted)])
    _edge(results[0], ["r"], "L", "R", "points to")
    _empty(results[1])
    assert "text" in results[1]["matches"][0]["reason"].lower()
    _edge(results[2], ["r"], str(2**53), "R", "points to")
