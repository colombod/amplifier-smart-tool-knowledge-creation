"""Project a supplied Knowledge Designer artifact without treating it as approved or opening a notebook."""

from typing import Any

import yaml
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent, NodeEvent
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from knowledge_creation.schemas import KnowledgeCreationError

LIMIT = 65536


def schema() -> dict:
    return {
        "type": "object",
        "properties": {"text": {"type": "string", "minLength": 1, "maxLength": LIMIT}, "example": {"const": True}},
        "additionalProperties": False,
        "oneOf": [{"required": ["text"]}, {"required": ["example"]}],
    }


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise KnowledgeCreationError(message)


def _plain(n: Node) -> Any:
    # Never construct YAML objects. Preserve scalar spellings in labels, quotes, and source refs.
    if isinstance(n, ScalarNode):
        return n.value
    if isinstance(n, SequenceNode):
        return [_plain(i) for i in n.value]
    if isinstance(n, MappingNode):
        out = {}
        for key, val in n.value:
            _require(isinstance(key, ScalarNode), "Use scalar keys in the model.")
            key = key.value
            _require(key not in out and key != "<<", "Use unique keys and no YAML merge keys.")
            out[key] = _plain(val)
        return out
    raise KnowledgeCreationError("Use ordinary map, list and scalar model data.")


def _parse(text: str) -> dict:
    try:
        _require(0 < len(text.encode("utf-8")) <= LIMIT, "Supply at most 64 KiB of UTF-8 model text.")
        depth = 0
        for count, event in enumerate(yaml.parse(text, Loader=yaml.BaseLoader), 1):
            if isinstance(event, CollectionStartEvent):
                depth += 1
            if isinstance(event, CollectionEndEvent):
                depth -= 1
            _require(count <= 10000 and depth <= 20, "Use a smaller or less deeply nested artifact.")
            _require(
                not isinstance(event, AliasEvent)
                and not (isinstance(event, NodeEvent) and event.anchor is not None)
                and getattr(event, "tag", None) is None,
                "Remove YAML aliases, anchors and explicit tags before preview.",
            )
        node = yaml.compose(text, Loader=yaml.BaseLoader)
        if not isinstance(node, MappingNode):
            raise KnowledgeCreationError("Paste a YAML or JSON model object, not DOT, HTML, or a path.")
        return _plain(node)
    except (yaml.YAMLError, UnicodeError, RecursionError):
        raise KnowledgeCreationError("Supply one well-formed UTF-8 YAML or JSON model.") from None


def _text(value: object, limit: int = 1024) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise KnowledgeCreationError(f"Use nonempty text of at most {limit} characters for model fields.")
    return value


def _items(value: Any, limit: int) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise KnowledgeCreationError(f"Use an array of at most {limit} items.")
    return value


def _obj(value: Any) -> dict:
    if not isinstance(value, dict):
        raise KnowledgeCreationError("Each model, element and grounding record must be an object.")
    return value


def _grounding(value: Any) -> dict:
    g = _obj(value)
    result: dict[str, Any] = {k: _text(g[k], 4096) for k in ("tier", "rationale", "human_annotation") if k in g}
    if "sources" in g:
        sources = [_obj(s) for s in _items(g["sources"], 32)]
        result["sources"] = [{"ref": _text(s.get("ref")), "quote": _text(s.get("quote"), 4096)} for s in sources]
    if "derived_from" in g:
        result["derived_from"] = [_text(s, 256) for s in _items(g["derived_from"], 64)]
    return result


def _example() -> dict:
    def evidence(line: int, quote: str) -> dict:
        return {
            "tier": "direct_evidence",
            "rationale": "Illustrative classification from a fictional seed exchange.",
            "sources": [{"ref": f"Synthetic field notes, line {line}", "quote": quote}],
        }

    nodes = [
        ("record", "Count seeds", "e", "The keeper counts the seeds."),
        ("seal", "Seal packet", "e", "Then the keeper seals a packet."),
        ("packet", "Packet", "t", "The paper packet holds dry seeds."),
        ("tray", "Tray", "t", "The packet rests beside a tray."),
        ("reserve", "Reserve stock", "c", "A sealed packet denotes reserve stock."),
        ("mark", "Pencil mark", "?", "The register mentions a pencil mark but not what it represents."),
    ]
    edges = [
        ("count-first", "record", "seal", "ST1", "precedes", "forward", "The count comes before sealing."),
        ("needs-count", "seal", "record", "ST1", "depends_on", "reverse", "Sealing depends on the count."),
        ("uses-packet", "seal", "packet", "ST2", "uses", "forward", "Sealing uses a packet."),
        ("at-tray", "packet", "tray", "ST0", "beside", "symmetric", "The tray sits beside the packet."),
        ("signifies", "packet", "reserve", "ST3", "denotes", "forward", "The packet denotes reserve stock."),
    ]
    return {
        "nodes": [
            {"id": i, "name": n, "sst_type": t, "grounding": evidence(j, q)} for j, (i, n, t, q) in enumerate(nodes, 1)
        ],
        "edges": [
            {
                "id": i,
                "from": a,
                "to": b,
                "edge_type": t,
                "semantic_label": label,
                "direction": direct,
                "grounding": evidence(j, q),
            }
            for j, (i, a, b, t, label, direct, q) in enumerate(edges, len(nodes) + 1)
        ],
    }


def _flag(value: object) -> bool:
    _require(value in (True, False, "true", "false"), "Use true or false for an uncertainty flag.")
    return value is True or value == "true"


def preview(args: dict) -> dict:
    example = args == {"example": True} and args.get("example") is True
    if example:
        data = _example()
    elif set(args) == {"text"} and isinstance(args["text"], str):
        data = _parse(args["text"])
    else:
        raise KnowledgeCreationError("Supply exactly one of text or example:true. No file paths or notebook keys.")
    model = _obj(data.get("unified_model", data))
    nodes, edges, ids, endpoint_ids = [], [], set(), set()
    for kind, limit in (("nodes", 120), ("edges", 240)):
        for item in _items(model.get(kind), limit):
            obj = _obj(item)
            ident = _text(obj.get("id"), 256)
            _require(ident not in ids, "Use globally unique node and edge IDs.")
            ids.add(ident)
            record: dict[str, Any] = {"id": ident}
            uncertain = _flag(obj.get("uncertain", False))
            if kind == "nodes":
                node_type = _text(obj.get("sst_type"), 20)
                uncertain |= node_type.startswith("?-") or node_type in ("?", "unknown")
                node_type = node_type.removeprefix("?-")
                _require(node_type in ("e", "t", "c", "?", "unknown"), "Use e/t/c, ?-e/?-t/?-c, or ? as node type.")
                record.update(name=_text(obj.get("name", ident)), sst_type="?" if node_type == "unknown" else node_type)
                endpoint_ids.add(ident)
                nodes.append(record)
            else:
                a, b = _text(obj.get("from"), 256), _text(obj.get("to"), 256)
                _require(a in endpoint_ids and b in endpoint_ids, "Every edge must reference two supplied node IDs.")
                etype = _text(obj.get("edge_type"), 16)
                _require(etype in ("ST0", "ST1", "ST2", "ST3"), "Use ST0, ST1, ST2 or ST3 as edge_type.")
                direction = obj.get("direction", "symmetric" if etype == "ST0" else "forward")
                allowed = {"ST0": ("symmetric",), "ST1": ("forward", "reverse")}.get(etype, ("forward",))
                _require(direction in allowed, "Use a direction compatible with the supplied edge type.")
                record.update(
                    {
                        "from": a,
                        "to": b,
                        "edge_type": etype,
                        "direction": direction,
                        "semantic_label": _text(obj.get("semantic_label")),
                    }
                )
                edges.append(record)
            if uncertain:
                record["uncertain"] = True
            if "grounding" in obj:
                record["grounding"] = _grounding(obj["grounding"])
    unresolved = []
    for entry in _items(data.get("divergence_register", []), 100):
        entry = _obj(entry)
        if entry.get("status") != "resolved":
            unresolved.append(
                {
                    k: _text(entry[k], 4096)
                    for k in ("d_nn_id", "status", "node_or_edge", "claim_prescriptive", "claim_diagnostic")
                    if k in entry
                }
            )
    return {"example": example, "nodes": nodes, "edges": edges, "unresolved": unresolved}
