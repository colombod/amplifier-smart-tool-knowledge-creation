"""Bounded hypotheses from supplied flat evidence. No notebook, provider, or SST execution."""

from collections import defaultdict
from decimal import Decimal
import json
import sys
from typing import Any

from knowledge_creation.schemas import KnowledgeCreationError

MAX_RECORDS = 160
MAX_FIELDS = 12
MAX_TEXT = 1024
MAX_SAFE = 2**53 - 1

_LITERAL = ("kind", "field", "equals", "source", "target", "relation")
_ROW = ("id", "layer", "label", "fields")
_CALLS = ("tool.requested", "tool.started")
_SUPPRESSED = "tool_projection is false for this evidence. Usage is unknown (projection not served)."
_BAD_FLAG = "Usage unknown: when supplied, tool_projection must be a Boolean."
_UNSAFE = "Numeric identity is outside the safe range. Quote the value as text for exact projection."

type Item = dict[str, Any]
type Rows = dict[str, Item]
type Node = tuple[str, str, str, str, str]


def _object(properties: Item) -> Item:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def schema() -> Item:
    """Describe the three closed rule shapes and bounded evidence envelope."""
    text = {"type": "string", "maxLength": MAX_TEXT, "not": {"pattern": r"[\uD800-\uDFFF]"}}
    # JSON Schema uses ECMAScript patterns. Match the nonblank check in both engines.
    name = {
        **text,
        "pattern": r"[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]",
    }
    number = {"type": "number", "minimum": -sys.float_info.max, "maximum": sys.float_info.max}
    scalar = {"anyOf": [text, number, {"type": "boolean"}, {"type": "null"}]}
    row = _object(
        {
            "id": name,
            "layer": {"enum": ["observed", "scratch"]},
            "label": text,
            "fields": {
                "type": "object",
                "maxProperties": MAX_FIELDS,
                "propertyNames": name,
                "additionalProperties": scalar,
            },
        }
    )
    literal = _object(
        {
            "kind": {"const": "literal"},
            "field": name,
            "equals": scalar,
            "source": name,
            "target": name,
            "relation": name,
        }
    )
    return _object(
        {
            "records": {
                "type": "array",
                "maxItems": MAX_RECORDS,
                "items": row,
                "description": "Use unique row IDs across both layers.",
            },
            "rule": {
                "oneOf": [literal, _object({"kind": {"const": "usage"}}), _object({"kind": {"const": "origin"}})],
                "description": "Choose one rule. Literal source and target must name distinct fields. Quote large numeric identities as strings.",
            },
        }
    )


def _exact(value: Any, keys: tuple[str, ...]) -> bool:
    return type(value) is dict and value.keys() == set(keys)


def _text(value: Any, subject: str, nonblank: bool = False) -> str:
    if type(value) is not str or len(value) > MAX_TEXT or (nonblank and not value.strip()):
        kind = "nonblank text" if nonblank else "text"
        raise KnowledgeCreationError(f"Use {kind} of at most {MAX_TEXT} characters for {subject}.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise KnowledgeCreationError(f"Use valid Unicode for {subject}.") from None
    return value


def _scalar(value: Any) -> None:
    if type(value) is str:
        _text(value, "each literal or cell")
    elif (
        value is not None
        and type(value) is not bool
        and not (type(value) in (int, float) and -sys.float_info.max <= value <= sys.float_info.max)
    ):
        raise KnowledgeCreationError("Use flat JSON scalar values: text, null, booleans, or finite numbers.")


def _inputs(args: Item) -> tuple[Rows, Item]:
    if not _exact(args, ("records", "rule")):
        raise KnowledgeCreationError("Supply exactly records and rule. No notebook key is needed.")
    rule = args["rule"]
    if _exact(rule, _LITERAL) and rule["kind"] == "literal":
        for key in ("field", "source", "target", "relation"):
            _text(rule[key], f"rule.{key}", nonblank=True)
        _scalar(rule["equals"])
        if rule["source"] == rule["target"]:
            raise KnowledgeCreationError("Choose different source and target field names.")
    elif not (_exact(rule, ("kind",)) and rule["kind"] in ("usage", "origin")):
        raise KnowledgeCreationError(
            "Unsupported rule shape. Use literal with field, equals, source, target and relation, or just kind: usage or origin."
        )
    records = args["records"]
    if type(records) is not list or len(records) > MAX_RECORDS:
        raise KnowledgeCreationError(f"Supply an array of at most {MAX_RECORDS} evidence records.")
    rows = {}
    for row in records:
        if not _exact(row, _ROW):
            raise KnowledgeCreationError("Give each record exactly id, layer, label and fields.")
        key = _text(row["id"], "each row ID", nonblank=True)
        if key in rows:
            raise KnowledgeCreationError("Give each evidence row a unique ID, including across layers.")
        if row["layer"] not in ("observed", "scratch"):
            raise KnowledgeCreationError("Use observed or scratch for each input layer.")
        _text(row["label"], "each row label")
        fields = row["fields"]
        if type(fields) is not dict or len(fields) > MAX_FIELDS:
            raise KnowledgeCreationError(f"Supply a flat fields object with at most {MAX_FIELDS} named fields.")
        for field, value in fields.items():
            _text(field, "each field name", nonblank=True)
            _scalar(value)
        rows[key] = fields
    return rows, rule


def _id(prefix: str, *parts: str) -> str:
    return prefix + json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def _endpoint(mode: str, field: str, value: str | bool | int | float, scope: str = "") -> Node:
    if isinstance(value, str):
        tag, name = "string", value
    elif isinstance(value, bool):
        tag, name = "boolean", "true" if value else "false"
    elif isinstance(value, int) or value.is_integer():
        tag, name = "number", str(int(value))
    else:
        # ECMAScript displays fixed notation down to 1e-6 and no leading zero in the exponent.
        digits = repr(value)
        tag, name = "number", format(Decimal(digits), "f") if abs(value) >= 1e-6 else digits.replace("e-0", "e-")
    return mode, scope, field, tag, name


class _Projection:
    def __init__(self, rows: Rows) -> None:
        self.order = {key: i for i, key in enumerate(rows)}
        self.nodes: dict[str, Item] = {}
        self.edges: dict[str, Item] = {}
        self.matches: dict[str, Item] = {key: {"id": key, "matched": False, "reason": ""} for key in rows}

    def unknown(self, key: str, reason: str) -> None:
        if not self.matches[key]["matched"]:
            self.matches[key]["reason"] = reason

    def derive(self, start: Node, end: Node, relation: str, sources: list[str], reason: str) -> None:
        ids = []
        for entry in (start, end):
            ident = _id("node:", *entry)
            node = self.nodes.setdefault(ident, {"id": ident, "name": entry[-1], "sources": set()})
            node["sources"].update(sources)
            ids.append(ident)
        left, right = ids
        ident = _id("edge:", left, relation, right)
        edge = self.edges.setdefault(
            ident, {"id": ident, "from": left, "to": right, "label": relation, "sources": set()}
        )
        edge["sources"].update(sources)
        for key in sources:
            self.matches[key] = {"id": key, "matched": True, "reason": reason}

    def result(self) -> dict[str, list[Item]]:
        def ordered(items: dict[str, Item]) -> list[Item]:
            return [{**item, "sources": sorted(item["sources"], key=self.order.__getitem__)} for item in items.values()]

        return {"nodes": ordered(self.nodes), "edges": ordered(self.edges), "matches": list(self.matches.values())}


def _unsafe(value: Any) -> bool:
    return type(value) in (int, float) and abs(value) > MAX_SAFE


def _literal(g: _Projection, key: str, f: Item, rule: Item) -> None:
    predicate, literal = rule["field"], rule["equals"]
    if predicate not in f:
        return g.unknown(key, "This row is missing the predicate field.")
    observed = f[predicate]
    if _unsafe(literal) or _unsafe(observed):
        return g.unknown(key, _UNSAFE)
    if isinstance(observed, bool) != isinstance(literal, bool) or observed != literal:
        return g.unknown(key, "The observed value does not equal the typed literal.")
    for role in ("source", "target"):
        value = f.get(rule[role])
        if value is None or (isinstance(value, str) and not value.strip()):
            return g.unknown(key, f"This row needs a nonblank, non-null {role} field.")
        if _unsafe(value):
            return g.unknown(key, _UNSAFE)
    start, end = rule["source"], rule["target"]
    g.derive(
        _endpoint("literal", start, f[start]),
        _endpoint("literal", end, f[end]),
        rule["relation"],
        [key],
        "This row matches the typed literal and supplies both endpoints for the hypothesis.",
    )


def _named(f: Item, field: str) -> bool:
    return isinstance(f.get(field), str) and bool(f[field].strip())


def _origin(g: _Projection, key: str, f: Item) -> None:
    if f.get("event") != "kind.declared":
        return g.unknown(key, "Need a kind.declared observation; a kind's spelling does not establish origin.")
    if not (_named(f, "kind") and _named(f, "version")):
        return g.unknown(key, "Origin unclassified: supply a nonblank kind name and version as text.")
    if f.get("native_event") is True:
        return g.unknown(
            key, "Native kind: explicit translation evidence is required and is not evaluated by this rule."
        )
    if f.get("native_event") is not False:
        return g.unknown(key, "Origin unclassified: need a Boolean native_event declaration.")
    g.derive(
        _endpoint("origin", "kind", f["kind"]),
        _endpoint("origin", "version", f["version"]),
        "Core kind at",
        [key],
        "Declared native_event is false at this version; this supports the Core-origin hypothesis.",
    )


def _usage(g: _Projection, rows: Rows) -> None:
    episodes: dict[tuple[str, str], list[str]] = defaultdict(list)
    tools: dict[tuple[str, str], list[str]] = defaultdict(list)
    calls: dict[tuple[str, str, str | int | None], list[str]] = defaultdict(list)
    suppressed: set[tuple[str, str]] = set()
    for key, f in rows.items():
        event = f.get("event")
        if f.get("tool_projection") is False and _named(f, "scope") and _named(f, "episode"):
            suppressed.add((f["scope"], f["episode"]))
        if event not in ("episode.known", "tool.class", *_CALLS):
            reason = (
                "Not a supported usage witness. Return or emission order cannot establish use, success or contribution."
            )
        elif not _named(f, "scope"):
            reason = "Need a nonblank scope as text to join this witness."
        elif event in _CALLS:
            attempt = f.get("attempt")
            if "native_event" in f and f["native_event"] is not False:
                reason = "Unclassified event: use an explicitly mapped Core observation. Native events require translation evidence."
            elif "attempt" in f and not (
                _named(f, "attempt")
                or (
                    isinstance(attempt, (int, float))
                    and not isinstance(attempt, bool)
                    and 0 <= attempt <= MAX_SAFE
                    and int(attempt) == attempt
                )
            ):
                reason = "Need a nonblank text or nonnegative safe integer attempt, or omit it if undistinguished."
            elif not (_named(f, "call_id") and _named(f, "episode")):
                reason = "Need a nonblank call_id and episode as text on this observation."
            elif not _named(f, "tool") and (event == "tool.requested" or "tool" in f):
                reason = (
                    "Need a nonblank tool class name as text. Only an omitted start tool can be resolved via a request."
                )
            else:
                calls[f["scope"], f["call_id"], attempt].append(key)
                reason = "Need an explicitly mapped start; a request alone does not establish use."
        else:
            field = "episode" if event == "episode.known" else "tool"
            if _named(f, field):
                index = episodes if field == "episode" else tools
                index[f["scope"], f[field]].append(key)
                reason = "Declaration alone is not usage; need an explicitly mapped start in the same scope."
            else:
                reason = f"This declaration needs a nonblank {field} as text."
        if f.get("tool_projection") is False:
            reason = _SUPPRESSED
        elif "tool_projection" in f and not isinstance(f["tool_projection"], bool):
            reason = _BAD_FLAG
        g.unknown(key, reason)

    for (scope, _, _), members in calls.items():
        episode_names = {rows[key]["episode"] for key in members}
        tool_names = {rows[key]["tool"] for key in members if "tool" in rows[key]}
        if len(episode_names) > 1 or len(tool_names) > 1:
            for key in members:
                g.unknown(key, "Ambiguous scoped call/attempt: observations disagree about the episode or tool.")
            continue
        episode = episode_names.pop()
        requests = [key for key in members if rows[key]["event"] == "tool.requested"]
        for start in members:
            f = rows[start]
            if f["event"] != "tool.started":
                continue
            if "tool" not in f and not requests:
                g.unknown(
                    start,
                    "Start omits the tool; need a class-bearing request for this same scoped call, episode and attempt.",
                )
                continue
            tool = f["tool"] if "tool" in f else rows[requests[0]]["tool"]
            if not episodes.get((scope, episode)) or not tools.get((scope, tool)):
                g.unknown(
                    start,
                    "Need episode.known and tool.class declarations for these names in this scope; usage is unknown.",
                )
                continue
            sources = episodes[scope, episode] + tools[scope, tool] + requests + [start]
            if (scope, episode) in suppressed or any(rows[key].get("tool_projection") is False for key in sources):
                reason = _SUPPRESSED
            elif any(
                "tool_projection" in rows[key] and not isinstance(rows[key]["tool_projection"], bool) for key in sources
            ):
                reason = _BAD_FLAG
            else:
                g.derive(
                    _endpoint("usage", "episode", episode, scope),
                    _endpoint("usage", "tool", tool, scope),
                    "used tool",
                    sources,
                    "The scoped episode, tool class and mapped start support a usage hypothesis, not success or contribution.",
                )
                continue
            for key in sources:
                g.unknown(key, reason)


def project(args: Item) -> dict[str, list[Item]]:
    """Recompute candidate instances and their row-level witnesses, never accepted facts."""
    rows, rule = _inputs(args)
    graph = _Projection(rows)
    if rule["kind"] == "usage":
        _usage(graph, rows)
    else:
        for key, fields in rows.items():
            if rule["kind"] == "literal":
                _literal(graph, key, fields, rule)
            else:
                _origin(graph, key, fields)
    return graph.result()
