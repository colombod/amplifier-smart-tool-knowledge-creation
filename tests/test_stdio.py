"""Exercise the installed stdio server, outside the repository and without a provider."""

from importlib.resources import files
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from knowledge_creation import lib

_URI = "ui://knowledge-creation/interview.html"
_MIME = "text/html;profile=mcp-app"
_VERSION = "2025-11-25"


def _rpc(method: str, ident: int | str, params: dict | None = None) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "method": method, "params": {} if params is None else params}


def _initialize(version: str = _VERSION) -> dict:
    return _rpc(
        "initialize",
        0,
        {
            "protocolVersion": version,
            "clientInfo": {"name": "protocol-test", "version": "1"},
            "capabilities": {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [_MIME]}}},
        },
    )


_READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def _call(name: str, ident: int, **arguments: Any) -> dict:
    return _rpc("tools/call", ident, {"name": name, "arguments": arguments})


def _exchange(tmp: Path, *frames: dict | bytes) -> list[dict]:
    payload = b"".join((f if isinstance(f, bytes) else json.dumps(f).encode("utf-8")) + b"\n" for f in frames)
    proc = subprocess.run(
        [sys.executable, "-m", "knowledge_creation.mcp_server"],
        cwd=tmp,
        env={**os.environ, "KNOWLEDGE_CREATION_HOME": str(tmp / "private")},
        input=payload,
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert proc.stderr == b""
    responses = [json.loads(line) for line in proc.stdout.splitlines()]
    assert all(r["jsonrpc"] == "2.0" and ("result" in r) != ("error" in r) for r in responses)
    return responses


def test_negotiation_and_notifications_never_perform_tool_calls(tmp_path: Path) -> None:
    no_id = _call("create_interview", 5)
    del no_id["id"]
    responses = _exchange(
        tmp_path,
        _rpc("server/discover", 1),
        _READY,
        _call("create_interview", 2),
        _rpc("initialize", 3, {"protocolVersion": _VERSION}),
        _initialize("unrecognized-version"),
        _call("create_interview", 4),
        _READY,
        no_id,
        _rpc("ping", "ping-6"),
    )
    assert [r["id"] for r in responses] == [1, 2, 3, 0, 4, "ping-6"]
    assert [r["error"]["code"] for r in responses if "error" in r] == [-32601, -32600, -32602, -32600]
    assert responses[3]["result"]["protocolVersion"] == _VERSION
    assert responses[-1]["result"] == {}
    assert _exchange(tmp_path, _initialize("2025-06-18"))[0]["result"]["protocolVersion"] == "2025-06-18"
    assert not (tmp_path / "private").exists()


def test_exact_catalog_public_launcher_and_fixed_packaged_resource(tmp_path: Path) -> None:
    init, catalog, launch, listed, read, templates = _exchange(
        tmp_path,
        _initialize(),
        _READY,
        _rpc("tools/list", 1),
        _call("open_interview", 2),
        _rpc("resources/list", 3),
        _rpc("resources/read", 4, {"uri": _URI}),
        _rpc("resources/templates/list", 5),
    )
    assert init["result"]["capabilities"] == {"tools": {}, "resources": {}}
    tools = {t["name"]: t for t in catalog["result"]["tools"]}
    schemas = lib.interview_schemas()
    assert set(tools) == {
        "open_interview",
        "create_interview",
        "derive_interview",
        "save_evidence_note",
        "save_evidence_review",
        "export_evidence",
        "save_notebook_model",
        "export_notebook_chunk",
        "open_notebook_begin",
        "open_notebook_chunk",
        "open_notebook_finish",
        "open_notebook_cancel",
        "read_interview",
        "save_answer",
        "save_sample",
        "save_mapping",
        "export_handoff",
        "save_decision",
        "save_seed",
        "inspect_source",
        "reason_evidence",
        "preview_ontology",
        "project_rule",
        "save_checkpoint",
        "read_checkpoint",
        "compare_checkpoint",
        "reflect_checkpoint",
        "fork_checkpoint",
    }
    for name, tool in tools.items():
        read_only = name in {
            "open_interview",
            "read_interview",
            "export_handoff",
            "export_evidence",
            "export_notebook_chunk",
            "inspect_source",
            "preview_ontology",
            "project_rule",
            "read_checkpoint",
            "compare_checkpoint",
            "reflect_checkpoint",
        }
        assert tool["annotations"] == {
            "readOnlyHint": read_only,
            "destructiveHint": name.startswith("save_") and name != "save_checkpoint",
            "idempotentHint": read_only and name != "inspect_source",
            "openWorldHint": name in {"inspect_source", "reason_evidence"},
        }
        ui = tool["_meta"]["ui"]
        if name == "open_interview":
            assert set(ui["visibility"]) == {"model", "app"}
            assert ui["resourceUri"] == _URI
            assert set(tool["inputSchema"]["properties"]) == {"seed"}
            assert tool["inputSchema"] == schemas[name]
            assert not tool["inputSchema"]["additionalProperties"]
        else:
            assert ui == {"visibility": ["app"]}
            assert tool["inputSchema"] == schemas[name]
    assert launch["result"]["structuredContent"] == {"resourceUri": _URI}
    (resource,) = listed["result"]["resources"]
    (content,) = read["result"]["contents"]
    assert resource["uri"] == content["uri"] == _URI
    assert resource["mimeType"] == content["mimeType"] == _MIME
    ui = files("knowledge_creation").joinpath("ui")
    expected = ui.joinpath("interview.html").read_text(encoding="utf-8")
    for name in (
        "ontology",
        "working_graph",
        "checkpoint_panel",
        "playground_engine",
        "playground_panel",
        "evidence_panel",
        "notebook_file",
    ):
        expected = expected.replace(
            f"<!-- {name.upper()}_SCRIPT -->",
            "<script>" + ui.joinpath(name + ".js").read_text(encoding="utf-8") + "</script>",
        )
    assert content["text"] == expected
    assert templates["result"] == {"resourceTemplates": []}
    assert not (tmp_path / "private").exists()


def test_project_rule_over_stdio_is_stateless(tmp_path: Path) -> None:
    args = {
        "records": [
            {
                "id": "note-1",
                "label": "Synthetic record",
                "layer": "scratch",
                "fields": {"event": "kind.declared", "kind": "tool.returned", "version": "v1", "native_event": False},
            }
        ],
        "rule": {"kind": "origin"},
    }
    _, response = _exchange(tmp_path, _initialize(), _READY, _call("project_rule", 1, **args))
    projected = response["result"]["structuredContent"]
    assert projected == lib.interview("project_rule", args)
    assert [edge["sources"] for edge in projected["edges"]] == [["note-1"]]
    assert not (tmp_path / "private").exists()


def test_bad_frames_and_private_input_do_not_leak_or_desynchronize_stdio(tmp_path: Path) -> None:
    marker = "private-input-not-for-logs"
    responses = _exchange(
        tmp_path,
        _initialize(),
        _READY,
        b"not json: " + marker.encode(),
        b"\xff",
        b"[]",
        b" " * (1 << 20),
        b'{"jsonrpc":"2.0","id":false,"method":"ping"}',
        _rpc("resources/read", "unlisted", {"uri": (tmp_path / marker).as_uri()}),
        _rpc("resources/list", 2, {"cursor": marker}),
        _call("list_domains", 3),
        _call("open_interview", 4, **{marker: marker}),
        _call("create_interview", 5, **{marker: marker}),
        _rpc("ping", 6),
    )
    assert [r["error"]["code"] for r in responses if "error" in r] == [
        -32700,
        -32700,
        -32600,
        -32700,
        -32600,
        -32002,
        -32602,
        -32602,
    ]
    assert responses[-3]["result"]["isError"]
    assert responses[-2]["result"]["isError"]
    assert responses[-1] == {"jsonrpc": "2.0", "id": 6, "result": {}}
    assert marker not in json.dumps(responses)
    assert not (tmp_path / "private").exists()


def test_cited_and_gap_only_launches_are_ephemeral_and_do_not_echo_in_text(tmp_path: Path) -> None:
    passage = "The library tracks seed packet returns."
    seed = {
        "proposals": [
            {
                "key": "scope_in",
                "value": ["Seed packet returns"],
                "citations": [{"kind": "research", "locator": "synthetic.pdf p. 2", "excerpt": passage}],
            }
        ]
    }
    gap = {"proposals": [], "gaps": ["The source could not be accessed."]}
    for data in (seed, gap):
        response = _exchange(tmp_path, _initialize(), _READY, _call("open_interview", 1, seed=data))[1]["result"]
        assert response["structuredContent"] == {"resourceUri": _URI, "seed": data}
        assert passage not in json.dumps(response["content"])
    blocked = _exchange(tmp_path, _initialize(), _READY, _call("open_interview", 1, seed=seed, domain_id="b" * 32))
    assert blocked[1]["result"]["isError"]
    assert "b" * 32 not in json.dumps(blocked)
    assert not (tmp_path / "private").exists()


def test_private_tool_round_trip_is_durable_and_never_duplicated_in_text(tmp_path: Path) -> None:
    created = _exchange(tmp_path, _initialize(), _READY, _call("create_interview", 1))[1]["result"]
    key = created["structuredContent"]["domain_id"]
    domain = {"domain_id": key}
    value = "Community seed library"
    calls = [
        _call("save_answer", 1, **domain, expected_revision=0, key="domain", value=value),
        _call("save_answer", 2, **domain, expected_revision=0, key="domain", value="stale answer"),
        _call("read_interview", 3, **domain),
        _call("save_sample", 4, **domain, expected_revision=1, format="csv", text="tray,slot\nT1,S1"),
        _call("save_mapping", 5, **domain, expected_revision=2, source="tray", target="slot", label="occupies"),
        _call("export_handoff", 6, **domain),
    ]
    results = [
        r["result"]
        for r in _exchange(
            tmp_path,
            _initialize(),
            _READY,
            *calls,
            _call("open_interview", 7),
            _rpc("resources/list", 8),
            _rpc("tools/list", 9),
        )[1:]
    ]
    public = json.dumps(results[6:])
    assert key not in public
    assert value not in public
    answer, stale, resumed, sample, mapping, handoff = results[:6]
    assert answer["structuredContent"] == resumed["structuredContent"]
    assert resumed["structuredContent"]["answers"]["domain"] == value
    assert resumed["structuredContent"]["revision"] == 1
    assert stale["isError"]
    assert "revision" in stale["content"][0]["text"].lower()
    assert sample["structuredContent"]["revision"] == 2
    assert mapping["structuredContent"]["revision"] == 3
    assert mapping["structuredContent"]["graph"]["edges"]
    assert handoff["structuredContent"]["handoff_note"]["domain"] == value
    assert all(
        key not in json.dumps(r["content"]) and value not in json.dumps(r["content"]) for r in [created, *results[:6]]
    )


async def test_official_sdk_auto_negotiates_and_reads_app_when_installed(tmp_path: Path) -> None:
    sdk = pytest.importorskip("mcp", reason="The official MCP SDK is not a runtime dependency.")
    extensions = pytest.importorskip("mcp.client.extension")
    server = sdk.StdioServerParameters(
        command=sys.executable,
        args=["-m", "knowledge_creation.mcp_server"],
        cwd=tmp_path,
        env={"KNOWLEDGE_CREATION_HOME": str(tmp_path / "private")},
    )
    async with sdk.Client(
        server,
        read_timeout_seconds=10,
        cache=None,
        extensions=[extensions.advertise("io.modelcontextprotocol/ui", {"mimeTypes": [_MIME]})],
    ) as client:
        assert client.protocol_version == _VERSION
        tools = await client.list_tools()
        launcher = next(tool for tool in tools.tools if tool.name == "open_interview")
        assert launcher.meta["ui"]["resourceUri"] == _URI
        result = await client.call_tool("open_interview", {})
        assert not result.is_error
        assert result.structured_content == {"resourceUri": _URI}
        assert (await client.read_resource(_URI)).contents[0].mime_type == _MIME
    assert not (tmp_path / "private").exists()
