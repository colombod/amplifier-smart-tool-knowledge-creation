"""Small pasted samples and a reproducible working graph. No model or storage access."""

import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
import json
import math
from typing import Any

from knowledge_creation.capabilities.interview import dialogue, review
from knowledge_creation.schemas import KnowledgeCreationError

MAX_BYTES = 16 * 1024
MAX_ROWS = 30
MAX_COLUMNS = 12
MAX_CELL = 256

type Record = dict[str, Any]
type Graph = dict[str, list[Record]]


def _bounded_text(value: object, limit: int, field: str) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise KnowledgeCreationError(f"Use at most {limit} characters for {field}.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise KnowledgeCreationError(f"Use valid Unicode for {field}.") from None
    return value


def _column(name: object) -> str:
    name = _bounded_text(name, MAX_CELL, "a column name")
    if not name.strip():
        raise KnowledgeCreationError("Give each sample column a nonblank name.")
    return name


def _json_object(pairs: list[tuple[str, Any]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise KnowledgeCreationError("Use unique keys in each sample record.")
    return obj


def _number(literal: str) -> int | float:
    if len(literal) > MAX_CELL:
        raise KnowledgeCreationError(f"Use at most {MAX_CELL} characters per numeric cell.")
    # An MCP App receives IEEE-754 numbers. Never show a rounded identifier as a source observation.
    number = float(literal)
    try:
        if not math.isfinite(number) or Decimal(literal) != Decimal(str(number)):
            raise KnowledgeCreationError("Quote high-precision numbers as JSON strings to preserve their exact value.")
    except InvalidOperation:
        raise KnowledgeCreationError("Use a finite JSON number or quote the exact value as text.") from None
    return number if "." in literal or "e" in literal.lower() else int(literal)


def _json_rows(text: str) -> tuple[list[str], list[dict]]:
    try:
        rows = json.loads(
            text, object_pairs_hook=_json_object, parse_int=_number, parse_float=_number, parse_constant=_number
        )
    except (ValueError, RecursionError):
        raise KnowledgeCreationError(
            "Paste a JSON array of flat objects, rather than nested or invalid JSON."
        ) from None
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS or not all(isinstance(r, dict) for r in rows):
        raise KnowledgeCreationError(f"Paste a JSON array with 1 to {MAX_ROWS} flat object records.")
    columns = list(dict.fromkeys(_column(key) for row in rows for key in row))
    return columns, rows


def _table_rows(text: str, delimiter: str) -> tuple[list[str], list[dict]]:
    reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        columns = [_column(value) for value in next(reader, [])]
        if len(set(columns)) != len(columns):
            raise KnowledgeCreationError("Give each sample column a unique name.")
        rows = []
        for row in reader:
            if len(row) != len(columns):
                raise KnowledgeCreationError("Give every record one cell per header column; quote embedded delimiters.")
            if len(rows) == MAX_ROWS:
                raise KnowledgeCreationError(f"Use at most {MAX_ROWS} data rows; the header does not count.")
            rows.append(dict(zip(columns, row, strict=True)))
        if not rows:
            raise KnowledgeCreationError("Paste a header and at least one data row.")
        return columns, rows
    except csv.Error:
        raise KnowledgeCreationError("Check the delimiters and quotes in the pasted table.") from None


def parse_sample(text: str, format: str) -> Record:
    """Return the unchanged paste and ordered records; sparse JSON stays sparse."""
    if not isinstance(text, str) or len(text) > MAX_BYTES:
        raise KnowledgeCreationError("Paste at most 16 KiB of UTF-8 sample text.")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise KnowledgeCreationError("Paste valid UTF-8 sample text.") from None
    if size > MAX_BYTES:
        raise KnowledgeCreationError("Paste at most 16 KiB of UTF-8 sample text.")
    if format == "json":
        columns, rows = _json_rows(text.removeprefix("\ufeff"))
    elif format in ("csv", "tsv"):
        columns, rows = _table_rows(text.removeprefix("\ufeff"), "," if format == "csv" else "\t")
    else:
        raise KnowledgeCreationError("Choose the sample format csv, tsv, or json.")
    if not 1 <= len(columns) <= MAX_COLUMNS:
        raise KnowledgeCreationError(f"Paste between 1 and {MAX_COLUMNS} columns.")
    for row in rows:
        for value in row.values():
            if isinstance(value, str):
                _bounded_text(value, MAX_CELL, "each sample cell")
            elif value is not None and not isinstance(value, (int, float)):
                raise KnowledgeCreationError("Use only text, finite numbers, booleans or null in each JSON cell.")
    return {"format": format, "text": text, "columns": columns, "rows": rows}


def _read_sample(sample: object) -> Record:
    if not isinstance(sample, dict):
        raise KnowledgeCreationError("Save a sample before choosing its mapping.")
    text, fmt = sample.get("text"), sample.get("format")
    if not isinstance(text, str) or not isinstance(fmt, str):
        raise KnowledgeCreationError("Save the original sample text and its format before mapping it.")
    parsed = parse_sample(text, fmt)
    if parsed != sample:
        raise KnowledgeCreationError("The stored table disagrees with its paste. Save the sample again.")
    return parsed


def _mapping(columns: list[str], source: str, target: str, label: str) -> dict[str, str]:
    if source not in columns or target not in columns or source == target:
        raise KnowledgeCreationError("Choose two different columns from this sample for the source and target.")
    if not _bounded_text(label, MAX_CELL, "the connection label").strip():
        raise KnowledgeCreationError("Name the connection between the two columns.")
    return {"source": source, "target": target, "label": label}


def validate_mapping(sample: dict, source: str, target: str, label: str) -> dict[str, str]:
    """Bind an authored connection label to two exact column names."""
    return _mapping(_read_sample(sample)["columns"], source, target, label)


def _id(kind: str, *parts: Any) -> str:
    # JSON keeps tuple boundaries and scalar types: false, 0 and "false" are different observations.
    payload = json.dumps(parts, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return f"{kind}:{sha256(payload).hexdigest()[:32]}"


class _Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, Record] = {}
        self.edges: dict[str, Record] = {}

    def node(self, kind: str, label: str, identity: tuple, source: Record) -> str:
        ident = _id(kind, *identity)
        node = self.nodes.setdefault(ident, {"id": ident, "kind": kind, "label": label, "sources": []})
        node["sources"].append(source)
        return ident

    def edge(self, kind: str, label: str, start: str, end: str, source: Record) -> None:
        ident = _id(kind, start, label, end)
        edge = self.edges.setdefault(
            ident, {"id": ident, "kind": kind, "label": label, "from": start, "to": end, "sources": []}
        )
        edge["sources"].append(source)


def _interview_graph(g: _Graph, answers: dict) -> None:
    for key, value in dialogue.handoff(answers).items():
        if isinstance(value, str):
            if value:
                g.node("interview-answer", value, (key,), {"kind": "answer", "key": key, "value": value})
            continue
        for index, entry in enumerate(value):
            source = {"kind": "answer", "key": key, "index": index, "value": entry}
            if key == "stage2_notes":
                name = entry["entity"]
                g.node("entity-hint", name, (name,), source)
            elif key == "relationships":
                start = g.node("entity-hint", entry["from"], (entry["from"],), source)
                end = (
                    start
                    if entry["from"] == entry["to"]
                    else g.node("entity-hint", entry["to"], (entry["to"],), source)
                )
                g.edge("relationship-hint", entry["hint"], start, end, source)
            else:
                g.node("interview-answer", entry, (key, entry), source)


def _sample_graph(g: _Graph, parsed: Record, mapping: Record) -> None:
    columns = (mapping["source"], mapping["target"])
    for number, row in enumerate(parsed["rows"], start=1):
        location = {"format": parsed["format"], "row": number}
        ids = []
        cells = []
        for column in columns:
            value = row.get(column)
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            label = value if isinstance(value, str) else json.dumps(value)
            cell = {"column": column, "value": value}
            ids.append(g.node("sample-value", label, (value,), {"kind": "cell", **location, **cell}))
            cells.append(cell)
        if len(ids) == 2:
            evidence = {"kind": "row", **location, "source": cells[0], "target": cells[1]}
            g.edge("sample-link", mapping["label"], ids[0], ids[1], evidence)


def graph(state: dict) -> Graph:
    """Keep narration, undecided user hints, and mapped sample observations in distinct namespaces."""
    if not isinstance(state, dict) or not {"answers", "sample", "mapping"} <= state.keys():
        raise KnowledgeCreationError("Use an interview state with answers, sample, and mapping.")
    g = _Graph()
    _interview_graph(g, state["answers"])
    supplied = state["mapping"]
    if state["sample"] is not None or supplied is not None:
        parsed = _read_sample(state["sample"])
        if supplied is not None:
            if not isinstance(supplied, dict) or set(supplied) != {"source", "target", "label"}:
                raise KnowledgeCreationError("Map the sample with a source, target, and label.")
            _sample_graph(
                g, parsed, _mapping(parsed["columns"], supplied["source"], supplied["target"], supplied["label"])
            )
    result = {"nodes": list(g.nodes.values()), "edges": list(g.edges.values())}
    review.attach_citations(result, state.get("proposals", []))
    return result


def _by_id(projection: Graph) -> dict[str, Record]:
    if not isinstance(projection, dict) or not all(isinstance(projection.get(k), list) for k in ("nodes", "edges")):
        raise KnowledgeCreationError("Compare graph projections containing nodes and edges.")
    result = {}
    for item in (*projection["nodes"], *projection["edges"]):
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("id", "label", "kind")):
            raise KnowledgeCreationError("Each graph item needs an id, label, and kind.")
        sources = item.get("sources")
        if not isinstance(sources, list) or not sources or not all(isinstance(s, dict) for s in sources):
            raise KnowledgeCreationError("Each graph item must cite the answer or sample that supports it.")
        if item["id"] in result:
            raise KnowledgeCreationError("Compare graphs with distinct item IDs.")
        result[item["id"]] = item
    nodes = {node["id"] for node in projection["nodes"]}
    for edge in projection["edges"]:
        if not all(isinstance(edge.get(k), str) and edge[k] in nodes for k in ("from", "to")):
            raise KnowledgeCreationError("Compare graphs with both endpoints present for every edge.")
    return result


def diff(before_graph: Graph, after_graph: Graph) -> dict[str, list[Record]]:
    """A provenance-only revision is a change even if the displayed label stays the same."""
    before, after = _by_id(before_graph), _by_id(after_graph)

    def brief(item: Record) -> Record:
        return {k: item[k] for k in ("id", "label", "kind")}

    return {
        "added": [brief(item) for key, item in after.items() if key not in before],
        "removed": [brief(item) for key, item in before.items() if key not in after],
        "changed": [brief(item) for key, item in after.items() if key in before and before[key] != item],
    }
