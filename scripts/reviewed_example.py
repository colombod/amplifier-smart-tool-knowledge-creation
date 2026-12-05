"""Print a synthetic export from the installed library, never an existing notebook.

Run with the wheel environment's Python. All notebook files live in a temporary directory.
"""

import json
import os
import tempfile

from knowledge_creation import lib


def exercise() -> dict:
    call = lib.interview
    shared = {"source": "runner-a", "call": "c1", "attempt": 1, "revision": "demo-r4", "environment": "sandbox"}
    dialect = {
        "format": "source-dialect/v1",
        "name": "Synthetic invocation ledger",
        "version": "4",
        "node_types": ["Invocation", "Result"],
        "relationship_types": ["RETURNED"],
        "witnesses": [
            {"id": "s", "label": "Start observation", "fields": {**shared, "event": "started"}},
            {"id": "r", "label": "Terminal observation", "fields": {**shared, "event": "returned", "exit_code": 2}},
        ],
        "nodes": [
            {"id": "i", "type": "Invocation", "name": "Compile source", "witness_ids": ["s"]},
            {"id": "o", "type": "Result", "name": "Compiler rejected input", "witness_ids": ["r"]},
        ],
        "edges": [{"id": "e", "from": "i", "to": "o", "relation": "RETURNED", "witness_ids": ["s", "r"]}],
    }
    source = call("create_interview", {})
    key = {"domain_id": source["domain_id"]}
    pin = call(
        "save_checkpoint",
        {**key, "name": "Invocation ledger r4", "expected_revision": 0, "model": {"dialect_text": json.dumps(dialect)}},
    )
    target = call(
        "derive_interview",
        {
            **key,
            "expected_revision": pin["revision"],
            "checkpoint_id": pin["checkpoints"][0]["id"],
            "target_domain": "Build verification",
        },
    )
    target_key = {"domain_id": target["domain_id"]}
    items = {e["record"]["id"]: e["id"] for e in target["evidence_catalog"] if e["layer"] == "source-dialect"}
    selection = list(items.values())
    note = call(
        "save_evidence_note",
        {
            **target_key,
            "expected_revision": target["revision"],
            "kind": "answer",
            "text": "The compiler returned a result on this attempt. It did not meet the zero-exit criterion.",
            "selection": selection,
            "rule": "Use the linked invocation and result for this source, call, attempt, revision and environment.",
            "required_inputs": [
                {
                    "name": "Invocation/result binding",
                    "status": "witnessed",
                    "detail": "RETURNED binds these two instances.",
                    "evidence_ids": [items[i] for i in ("i", "e", "o", "s", "r")],
                },
                *[
                    {
                        "name": name,
                        "status": "witnessed",
                        "detail": "Compare the terminal observation to the candidate.",
                        "evidence_ids": [items["r"]],
                        "match": {"evidence_id": items["r"], "field": name, "equals": shared[name]},
                    }
                    for name in ("revision", "environment")
                ],
                {
                    "name": "Local compile criterion",
                    "status": "contradicted",
                    "detail": "This environment requires exit_code 0.",
                    "evidence_ids": [items["r"]],
                    "match": {"evidence_id": items["r"], "field": "exit_code", "equals": 0},
                },
            ],
            "counterexample": "A zero exit on a different revision or attempt would not establish a pass here.",
        },
    )
    assert call("export_evidence", target_key)["evidence_notes"] == []
    reviewed = call(
        "save_evidence_review",
        {
            **target_key,
            "expected_revision": note["revision"],
            "note_id": note["evidence_notes"][0]["id"],
            "decision": "accept",
        },
    )
    assert reviewed["answers"] == {"domain": "Build verification"}
    output = call("export_evidence", target_key)
    (accepted,) = output["evidence_notes"]
    assert accepted["status"] == "accepted"
    assert accepted["coverage"] == "partial"
    assert accepted["required_inputs"][-1]["match_result"] == "mismatched"
    assert {e["kind"] for e in accepted["evidence"]} == {"raw", "node", "edge"}
    assert len(call("export_handoff", target_key)["handoff_note"]) == 8
    assert all(v["domain_id"] not in json.dumps(output) for v in (target, source))
    return output


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as private:
        os.environ["KNOWLEDGE_CREATION_HOME"] = private
        print(json.dumps(exercise(), indent=2))
