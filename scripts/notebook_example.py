"""Write a synthetic full notebook to stdout, using only a new temporary store."""

import json
import os
import sys
import tempfile

from knowledge_creation import lib


def exercise() -> bytes:
    view = lib.interview("create_interview", {})

    def save(operation: str, **args: object) -> None:
        nonlocal view
        view = lib.interview(operation, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **args})

    def model(relation: str) -> dict:
        return {
            "dialect_text": json.dumps(
                {
                    "format": "source-dialect/v1",
                    "name": "Fictional library ledger",
                    "version": "1" if relation == "RECORDED" else "REPORTED_RETURN",
                    "node_types": ["Copy", "Entry"],
                    "relationship_types": [relation],
                    "witnesses": [
                        {"id": "line-1", "label": "Synthetic ledger line", "fields": {"copy": "Green", "tray": "A"}}
                    ],
                    "nodes": [
                        {"id": "green", "type": "Copy", "name": "Green copy"},
                        {"id": "entry", "type": "Entry", "name": "Tray A entry"},
                    ],
                    "edges": [
                        {
                            "id": "entry-for",
                            "from": "entry",
                            "to": "green",
                            "relation": relation,
                            "witness_ids": ["line-1"],
                        }
                    ],
                },
                indent=2,
            )
        }

    save("save_answer", key="domain", value="Fictional library returns")
    save("save_sample", format="csv", text="copy,tray\nGreen,A\n")
    save("save_mapping", source="copy", target="tray", label="listed at")
    save("save_checkpoint", name="Ledger entry", model=model("RECORDED"))
    save("save_notebook_model", model=model("REPORTED_RETURN"))
    ids = [
        entry["id"]
        for entry in view["evidence_catalog"]
        if entry["layer"] == "source-dialect" and entry["kind"] in {"raw", "edge"}
    ]
    for decision, text in [
        ("accept", "The synthetic ledger links this entry to the Green copy. It does not establish condition."),
        ("reject", "A tray entry alone proves the book was undamaged."),
        (None, "Was the copy inspected when it reached the returns tray?"),
    ]:
        save("save_evidence_note", kind="comment" if decision else "question", text=text, selection=ids)
        if decision:
            save("save_evidence_review", note_id=view["evidence_notes"][-1]["id"], decision=decision)
    save("save_checkpoint", name="Reviewed return", model={"carried": True})
    return lib.export_notebook(view["domain_id"])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        os.environ["KNOWLEDGE_CREATION_HOME"] = root
        sys.stdout.buffer.write(exercise())
