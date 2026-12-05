# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Test scratch and pin-derived evidence interviews against an installed MCP App.

    uv run --offline --no-project scripts/evidence_browser_smoke.py \
        --binary /path/to/knowledge-creation-mcp --chromium /path/to/chrome --screenshots DIR

Uses real stdio and the installed HTML, not product imports or a mock app. The
server has a temporary private home and no provider credentials. Chromium is
offline. Fixture setup and independent readbacks use stdio; every interaction in
the app uses Tab and keyboard, never locator.focus(), click(), fill() or DOM
event dispatch. Screenshots mask private keys; failures redact them.

Integration contract: derive_interview, save_evidence_note, save_evidence_review
and export_evidence are app-visible tools. Generic pins accept model.dialect_text.
Evidence controls use the IDs documented in the delegated UI brief. Exact scalar
criteria are entered as JSON (0 is numeric, '"0"' is a string).
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import traceback
from typing import Any

smoke = import_module(".browser_smoke", __package__) if __package__ else import_module("browser_smoke")
expect = smoke.expect
REQUIRED_TOOLS = (
    smoke.TOOLS
    | smoke.PIN_TOOLS
    | {
        "derive_interview",
        "save_evidence_note",
        "save_evidence_review",
        "export_evidence",
    }
)
SOURCE = "Practice dye bath observations"
TARGET = "When is a dye bath reading locally acceptable?"
PIN = "Pinned numeric and textual zero"
LIVE_ONLY = "LIVE ONLY violet observation, not in selected pin"
CONCLUSION = "Numeric zero was recorded for Trial 7; acceptance remains partial without the environment."
RULE = "Use this trial's recorded numeric reading, not containment or a string that looks like zero."
COUNTEREXAMPLE = "A reading of string zero, another trial, or an unknown environment cannot establish acceptance."
DRAFT = "Unsaved clarification about the environment and the duplicated trial label."
FORK_ONLY = "Independent fork annotation"
PENDING_COMMENT = "Pending annotation: containment is not a witnessed observation attempt."
SAMPLE_ROWS: list[dict[str, Any]] = [
    {"trial": "Trial 7", "reading": 0, "sheet": "Pinned numeric zero"},
    {"trial": "Trial 8", "reading": "0", "sheet": "Pinned textual zero"},
]
DIALECT: dict[str, Any] = {
    "format": "source-dialect/v1",
    "name": "Practice laboratory register",
    "version": "synthetic-1",
    "node_types": ["Trial", "Observation", "Container", "Calibration"],
    "relationship_types": ["RECORDED", "CONTAINS"],
    "witnesses": [
        {"id": "w-numeric", "label": "Pinned numeric zero", "fields": SAMPLE_ROWS[0]},
        {"id": "w-textual", "label": "Pinned textual zero", "fields": SAMPLE_ROWS[1]},
    ],
    "nodes": [
        {"id": "trial-7", "type": "Trial", "name": "Trial 7", "witness_ids": ["w-numeric"]},
        {
            "id": "observation-0",
            "type": "Observation",
            "name": "Numeric zero",
            "fields": {"reading": 0},
            "witness_ids": ["w-numeric"],
        },
        {"id": "container", "type": "Container", "name": "Practice tray"},
    ],
    "edges": [
        {
            "id": "recorded",
            "from": "trial-7",
            "to": "observation-0",
            "relation": "RECORDED",
            "witness_ids": ["w-numeric"],
        },
        {
            "id": "contained",
            "from": "container",
            "to": "trial-7",
            "relation": "CONTAINS",
            "witness_ids": ["w-textual"],
        },
    ],
}


def redact(text: str) -> str:
    return re.sub(r"(?i)(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", "[private id]", text)


def guarded(head: dict, **fields: Any) -> dict:
    return {"domain_id": head["domain_id"], "expected_revision": head["revision"], **fields}


def field_map(item: dict) -> dict:
    record = item["record"]
    return record if item["layer"] == "sample" else record.get("fields", {})


def note_with(view: dict, text: str) -> dict:
    return next(note for note in view["evidence_notes"] if note["text"] == text)


def fork_links(before: dict, after: dict) -> dict[str, str]:
    """Check rekeyed references without rewriting source-native IDs or lineage."""

    def entries(view: dict) -> dict[str, dict]:
        result = {entry["id"]: entry for entry in view["evidence_catalog"]}
        for note in view["evidence_notes"]:
            for entry in note["evidence"]:
                if entry["id"] in result:
                    assert result[entry["id"]] == entry
                result[entry["id"]] = entry
        return result

    def signature(entry: dict) -> str:
        return json.dumps(
            {key: value for key, value in entry.items() if key not in {"id", "witness_ids"}}, sort_keys=True
        )

    old_entries, new_entries = entries(before), entries(after)
    assert old_entries.keys().isdisjoint(new_entries), "Fork reused notebook-local citation IDs"
    indexed = {signature(entry): entry for entry in new_entries.values()}
    assert len(indexed) == len(new_entries), "Ambiguous semantic fixture records"
    remap = {ident: indexed[signature(entry)]["id"] for ident, entry in old_entries.items()}
    assert len(set(remap.values())) == len(remap)
    for ident, entry in old_entries.items():
        expected = {
            **entry,
            "id": remap[ident],
            **(
                {"witness_ids": [remap[ref] for ref in entry["witness_ids"]]}
                if entry.get("witness_ids") is not None
                else {}
            ),
        }
        assert new_entries[remap[ident]] == expected
    old_notes, new_notes = before["evidence_notes"], after["evidence_notes"]
    assert len(new_notes) == len(old_notes)
    assert {note["id"] for note in old_notes}.isdisjoint(note["id"] for note in new_notes)
    for previous, current in zip(old_notes, new_notes, strict=True):
        expected = json.loads(json.dumps(previous))
        expected["id"] = current["id"]
        expected["selection"] = [remap[ident] for ident in previous["selection"]]
        expected["evidence"] = [new_entries[remap[entry["id"]]] for entry in previous["evidence"]]
        for requirement in expected["required_inputs"]:
            requirement["evidence_ids"] = [remap[ident] for ident in requirement["evidence_ids"]]
            if match := requirement.get("match"):
                match["evidence_id"] = remap[match["evidence_id"]]
        assert current == expected, "Fork changed note semantics, origin, decisions or criterion"
        assert current["selection"] == [entry["id"] for entry in current["evidence"]]
        for requirement in current["required_inputs"]:
            assert set(requirement["evidence_ids"]) <= set(current["selection"])
            if match := requirement.get("match"):
                assert match["evidence_id"] in requirement["evidence_ids"]
    assert after["derivation"] == before["derivation"]
    return remap


async def tool(rpc: smoke.Stdio, name: str, args: dict, error: bool = False) -> dict:
    result = await rpc.request("tools/call", {"name": name, "arguments": args})
    assert bool(result.get("isError")) == error, (name, result)
    return result if error else result["structuredContent"]


@asynccontextmanager
async def server(binary: Path, home: Path) -> AsyncGenerator[smoke.Stdio]:
    process = await asyncio.create_subprocess_exec(
        binary,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=2**20,
        cwd=home,
        env={
            "PATH": os.defpath,
            "HOME": str(home),
            "KNOWLEDGE_CREATION_HOME": str(home / "interviews"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        },
    )
    assert process.stderr is not None
    stderr = bytearray()

    async def drain() -> None:
        assert process.stderr is not None
        while chunk := await process.stderr.read(4096):
            stderr.extend(chunk)
            del stderr[:-16384]

    reader = asyncio.create_task(drain())
    rpc = smoke.Stdio(process)
    try:
        yield rpc
    finally:
        rpc.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 5)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise RuntimeError("MCP server did not exit on stdin EOF") from None
        finally:
            await reader
        if process.returncode:
            raise RuntimeError(redact(f"MCP server exited {process.returncode}: {stderr.decode(errors='replace')}"))


class App:
    """A keyboard-only UI driver with an explicit one-action/one-call admission gate."""

    def __init__(self, page: Any, rpc: smoke.Stdio, resource_hash: str):
        self.page, self.rpc = page, rpc
        self.at = page.frame_locator("iframe").locator
        self.resource_hash = resource_hash
        self.expected: tuple[str, dict] | None = None
        self.calls: asyncio.Queue[tuple[str, dict, dict]] = asyncio.Queue()
        self.counts: Counter[str] = Counter()
        self.tabs: list[dict] = []
        self.images: dict[str, str] = {}

    async def tab_to(self, selector: str, budget: int = 240) -> int:
        target = self.at(selector)
        await expect(target).to_have_count(1)
        await expect(target).to_be_visible()
        plan = await target.evaluate("""target => {
          const doc=target.ownerDocument, active=doc.activeElement;
          if(active===target) return {count:0,key:'Tab'};
          const controls=[...doc.querySelectorAll(
            'a[href],button,input,select,textarea,summary,[tabindex],[contenteditable=true]'
          )].filter(el=>el.tabIndex>=0 && !el.matches(':disabled') &&
            !el.closest('[inert]') && el.checkVisibility({checkVisibilityCSS:true}));
          const ordered=controls.map((el,index)=>({el,index})).sort((a,b)=>
            (a.el.tabIndex || Infinity)-(b.el.tabIndex || Infinity) || a.index-b.index
          ).map(row=>row.el);
          const end=ordered.indexOf(target), start=ordered.indexOf(active);
          if(end<0) return null;
          if(start>=0) return end>start ? {count:end-start,key:'Tab'} :
            {count:start-end,key:'Shift+Tab'};
          const next=ordered.findIndex(el=>active.compareDocumentPosition(el)&4);
          const split=next<0 ? ordered.length : next;
          return end>=split ? {count:end-split+1,key:'Tab'} :
            {count:split-end,key:'Shift+Tab'};
        }""")
        if plan is not None and plan["count"] <= budget:
            for _ in range(plan["count"]):
                await self.page.keyboard.press(plan["key"])
            if await target.evaluate("el => el === el.ownerDocument.activeElement"):
                await expect(target).to_be_in_viewport()
                self.tabs.append({"selector": selector, "tabs": plan["count"], "key": plan["key"]})
                return plan["count"]
        for count in range(budget + 1):
            if await target.evaluate("el => el === el.ownerDocument.activeElement"):
                await expect(target).to_be_in_viewport()
                self.tabs.append({"selector": selector, "tabs": count})
                return count
            await self.page.keyboard.press("Tab")
        raise AssertionError(f"Keyboard cannot reach {selector} within {budget} Tabs")

    async def press(self, selector: str, key: str = "Enter", budget: int = 240) -> None:
        await self.tab_to(selector, budget)
        await self.page.keyboard.press(key)

    async def type(self, selector: str, text: str) -> None:
        await self.tab_to(selector)
        await self.page.keyboard.press("ControlOrMeta+A")
        await self.page.keyboard.insert_text(text)

    async def select(self, selector: str, value: str) -> None:
        await self.tab_to(selector)
        values = await self.at(selector).locator("option").evaluate_all("els => els.map(el => el.value)")
        assert value in values, (selector, value, values)
        await self.page.keyboard.press("Home")
        for _ in range(values.index(value)):
            await self.page.keyboard.press("ArrowDown")
        await self.page.keyboard.press("Tab")
        await expect(self.at(selector)).to_have_value(value)

    async def enter_value(self, selector: str, value: str) -> None:
        if await self.at(selector).evaluate("el => el.tagName") == "SELECT":
            await self.select(selector, value)
        else:
            await self.type(selector, value)

    async def action(self, selector: str, name: str, args: dict, error: bool = False) -> tuple[dict, dict]:
        assert self.expected is None
        assert self.calls.empty()
        self.expected = (name, args)
        await self.press(selector)
        try:
            actual_name, actual_args, result = await asyncio.wait_for(self.calls.get(), 12)
        except TimeoutError:
            bridge_errors = await self.page.evaluate("window.bridgeErrors")
            raise AssertionError(f"No {name} response after keyboard action on {selector}: {bridge_errors}") from None
        assert actual_name == name
        assert self.expected is None
        assert bool(result.get("isError")) == error, (name, result)
        self.counts[name] += 1
        await expect(self.at("#landing")).not_to_have_attribute("inert", "")
        await expect(self.at("#notebook")).not_to_have_attribute("inert", "")
        return (result if error else result["structuredContent"]), actual_args

    async def save(self, head: dict, selector: str, operation: str, **fields: Any) -> dict:
        view, _ = await self.action(selector, operation, guarded(head, **fields))
        await expect(self.at("#revision")).to_contain_text(re.compile(rf"\b{view['revision']}\b"))
        return view

    async def resume(self, head: dict) -> None:
        await self.type("#resume-id", head["domain_id"])
        view, _ = await self.action("#resume-interview", "read_interview", {"domain_id": head["domain_id"]})
        assert view == head, "Resume changed saved evidence or loaded another notebook"
        await expect(self.at("#domain-id")).to_have_value(head["domain_id"])

    async def evidence(self) -> None:
        await self.press("#evidence-open")
        await expect(self.at("#evidence-heading")).to_be_visible()

    async def check(self, selector: str, checked: bool = True) -> None:
        if await self.at(selector).is_checked() != checked:
            await self.press(selector, "Space")
        await expect(self.at(selector)).to_be_checked(checked=checked)

    async def selection(self, ids: list[str]) -> None:
        for checkbox in await self.at("#evidence-catalog input:checked").all():
            evidence_id = await checkbox.get_attribute("data-evidence-id")
            assert evidence_id is not None
            if evidence_id not in ids:
                await self.check(f'#evidence-catalog input[data-evidence-id="{evidence_id}"]', False)
        for evidence_id in ids:
            await self.check(f'#evidence-catalog input[data-evidence-id="{evidence_id}"]')
        assert set(await self.selected()) == set(ids)

    async def selected(self) -> list[str]:
        return await self.at("#evidence-catalog input:checked").evaluate_all(
            "els => els.map(el => el.dataset.evidenceId)"
        )

    async def expand(self, selector: str) -> None:
        if not await self.at(selector).evaluate("el => el.open"):
            await self.press(selector + " >> :scope > summary")

    async def leave(self) -> None:
        await self.expand("#private-panel")
        await self.press("#leave")
        if await self.at("#leave-warning").is_visible():
            await self.press("#discard-leave")
        await expect(self.at("#landing")).to_be_visible()

    async def capture(self, directory: Path | None, name: str) -> dict:
        focused = await self.at("body").evaluate("""el => {
          const a=el.ownerDocument.activeElement, s=getComputedStyle(a), r=a.getBoundingClientRect();
          return {id:a.id, tag:a.tagName, focusVisible:a.matches(':focus-visible'),
            outlineStyle:s.outlineStyle, outlineWidth:s.outlineWidth, outlineColor:s.outlineColor,
            x:r.x,y:r.y,width:r.width,height:r.height};
        }""")
        assert focused["focusVisible"], focused
        assert focused["outlineStyle"] != "none", focused
        assert float(focused["outlineWidth"].removesuffix("px")) > 0, focused
        assert focused["outlineColor"] not in {"transparent", "rgba(0, 0, 0, 0)"}, focused
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"evidence-{name}.png"
            image = await self.page.screenshot(
                path=path,
                animations="disabled",
                mask=[self.at('input[type="password"], #domain-id')],
            )
            self.images[str(path)] = sha256(image).hexdigest()
        return focused


@asynccontextmanager
async def mounted(browser: Any, rpc: smoke.Stdio) -> AsyncGenerator[App]:
    await rpc.request(
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "clientInfo": {"name": "evidence-browser-smoke", "version": "1"},
            "capabilities": {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [smoke.MIME]}}},
        },
    )
    await rpc.send({"method": "notifications/initialized"})
    catalog = {entry["name"]: entry for entry in (await rpc.request("tools/list", {}))["tools"]}
    assert catalog.keys() >= REQUIRED_TOOLS, (
        f"Integrated executable is missing tools: {sorted(REQUIRED_TOOLS - catalog.keys())}"
    )
    allowed = {
        name for name, entry in catalog.items() if entry.get("_meta", {}).get("ui", {}).get("visibility") == ["app"]
    }
    assert REQUIRED_TOOLS - {"open_interview"} <= allowed
    opening = await rpc.request("tools/call", {"name": "open_interview", "arguments": {}})
    assert not opening.get("isError"), opening
    (resource,) = (await rpc.request("resources/read", {"uri": smoke.URI}))["contents"]
    assert (resource["uri"], resource["mimeType"]) == (smoke.URI, smoke.MIME)
    html = resource["text"]
    context = await browser.new_context(offline=True, service_workers="block", viewport={"width": 1280, "height": 900})
    errors: list[str] = []
    try:

        async def block_network(route: Any) -> None:
            errors.append(f"Unexpected network request: {route.request.url}")
            await route.abort()

        await context.route("**/*", block_network)
        page = await context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        app = App(page, rpc, sha256(html.encode()).hexdigest())

        async def call(source: dict, params: dict) -> dict:
            name, args = params.get("name"), params.get("arguments", {})
            if (
                source["frame"] != page.main_frame
                or name not in allowed
                or name in {"inspect_source", "reason_evidence"}
            ):
                raise ValueError("Only declared, explicitly armed offline UI actions may call stdio")
            assert app.expected is not None, f"Unprompted app call: {name}"
            expected_name, expected_args = app.expected
            assert name == expected_name, (name, expected_name)
            assert all(args.get(k) == v for k, v in expected_args.items()), (name, args)
            app.expected = None
            result = await rpc.request("tools/call", params)
            app.calls.put_nowait((name, args, result))
            return result

        await page.expose_binding("callStdio", call)
        await page.evaluate(smoke.MOUNT, {"html": html, "opening": opening, "launchArgs": {}, "hostMessage": False})
        await page.wait_for_function("window.appReady === true")
        yield app
        assert app.expected is None
        assert app.calls.empty()
        assert not (issues := errors + await page.evaluate("window.bridgeErrors")), issues
    finally:
        await context.close()


async def fixture(app: App) -> tuple[dict, dict, dict]:
    """Preload source data over stdio, but author and inspect its dialect pin by keyboard."""
    head = await tool(app.rpc, "create_interview", {})
    head = await tool(app.rpc, "save_answer", guarded(head, key="domain", value=SOURCE))
    head = await tool(app.rpc, "save_sample", guarded(head, text=json.dumps(SAMPLE_ROWS), format="json"))
    await app.resume(head)
    await app.press("#open-checkpoints")
    await app.type("#checkpoint-name", PIN)
    await app.expand("#checkpoint-dialect")
    await app.select("#checkpoint-dialect-mode", "dialect")
    dialect_text = json.dumps(DIALECT)
    await app.type("#checkpoint-dialect-text", dialect_text)
    head = await app.save(head, "#checkpoint-save", "save_checkpoint", name=PIN, model={"dialect_text": dialect_text})
    pin = head["checkpoints"][-1]
    assert pin["has_model"] is True
    frozen, _ = await app.action(
        f'[data-checkpoint-id="{pin["id"]}"]',
        "read_checkpoint",
        {"domain_id": head["domain_id"], "checkpoint_id": pin["id"]},
    )
    assert frozen["snapshot"]["sample"]["rows"] == SAMPLE_ROWS
    assert frozen["model"]["example"] is False
    assert frozen["model"]["unresolved"] == []
    assert frozen["model"]["nodes"][0]["fields"] == {}
    assert frozen["model"]["nodes"][2]["witness_ids"] == []
    await app.press("#checkpoint-show-model")
    await app.expand("#checkpoint-model-output > details >> nth=0")
    await expect(app.at("#checkpoint-model-output")).to_contain_text("Calibration")
    await app.expand("#checkpoint-model-output > details >> nth=2")
    await app.press('#checkpoint-model-output button:has-text("trial-7 -> observation-0 / RECORDED")')
    for term in ("RECORDED", "trial-7", "observation-0", "w-numeric"):
        await expect(app.at("#checkpoint-evidence")).to_contain_text(term, use_inner_text=False)
    await app.press("#checkpoint-back")
    await app.leave()
    head = await tool(app.rpc, "save_sample", guarded(head, text=json.dumps([{"trial": LIVE_ONLY}]), format="json"))
    head = await tool(app.rpc, "save_checkpoint", guarded(head, name="Later pin without source dialect"))
    assert len(head["checkpoints"]) == 2
    return head, pin, frozen


async def working_selection(app: App, head: dict, text: str) -> list[str]:
    """Add exact saved graph records without replacing a raw selection or saving a draft."""
    local = [
        item for item in head["evidence_catalog"] if item["origin"]["kind"] == "notebook" and item["layer"] == "working"
    ]
    (raw,) = [
        item for item in head["evidence_catalog"] if item["kind"] == "raw" and item["origin"]["kind"] == "notebook"
    ]
    (edge,) = [item for item in local if item["kind"] == "edge"]
    (node,) = [item for item in local if item["kind"] == "node" and item["record"]["id"] == edge["record"]["from"]]
    assert raw["layer"] == "sample"
    assert all(raw["id"] in item["witness_ids"] for item in (node, edge))
    await app.selection([raw["id"]])
    await app.select("#evidence-kind", "comment")
    await app.type("#evidence-text", text)
    selection = [raw["id"]]
    before = app.counts.copy()
    for item in (node, edge):
        records = head["graph"]["nodes" if item["kind"] == "node" else "edges"]
        assert [record for record in records if record["id"] == item["record"]["id"]] == [item["record"]]
        await app.select("#graph-picker", f"{item['kind']}:{item['record']['id']}")
        await expect(app.at("#working-local")).to_be_visible()
        await expect(app.at('#working-local button[aria-pressed="true"]')).to_have_count(1)
        await expect(app.at("#use-working-evidence")).to_be_enabled()
        await app.press("#use-working-evidence")
        selection.append(item["id"])
        await expect(app.at("#evidence-heading")).to_be_visible()
        await expect(app.at("#evidence-kind")).to_be_focused()
        await expect(app.at("#evidence-kind")).to_be_in_viewport()
        await expect(app.at("#evidence-kind")).to_have_value("comment")
        await expect(app.at("#evidence-text")).to_have_value(text)
        assert set(await app.selected()) == set(selection), "Graph action replaced or broadened the existing selection"
        assert await tool(app.rpc, "read_interview", {"domain_id": head["domain_id"]}) == head, (
            "Adding working evidence saved the draft or changed the notebook"
        )
    await app.press("#view-playground")
    await expect(app.at("#playground-panel")).to_be_visible()
    projected_picker = '#play-network select[aria-label="Inspect a graph element"]'
    option = app.at(f'{projected_picker} option[value^="edge:"]')
    await expect(option).to_have_count(1)
    projected_id = await option.get_attribute("value")
    assert projected_id is not None
    await app.select(projected_picker, projected_id)
    await expect(app.at("#play-network [data-ontology-inspector]")).to_be_visible()
    await expect(app.at("#use-working-evidence")).not_to_be_visible()
    await expect(app.at("#playground-panel #use-working-evidence")).to_have_count(0)
    assert set(await app.selected()) == set(selection), "A playground projection entered the evidence selection"
    await expect(app.at("#evidence-text")).to_have_value(text)
    assert await tool(app.rpc, "read_interview", {"domain_id": head["domain_id"]}) == head
    assert app.counts == before, "Inspecting or adding graph evidence called a persistence tool"
    await app.press("#view-sketch")
    return selection


async def original(app: App) -> dict:
    await expect(app.at("#create-interview")).to_be_enabled()
    head, _ = await app.action("#create-interview", "create_interview", {})
    await app.type("#answer-value", "Practice original interview")
    head = await app.save(head, "#save-answer", "save_answer", key="domain", value="Practice original interview")
    assert head["derivation"] is None
    assert not any(item["kind"] == "raw" for item in head["evidence_catalog"])
    await app.leave()
    head = await tool(app.rpc, "save_sample", guarded(head, text=json.dumps(SAMPLE_ROWS[:1]), format="json"))
    head = await tool(app.rpc, "save_mapping", guarded(head, source="trial", target="sheet", label="recorded on"))
    await app.resume(head)
    await app.evidence()
    text = "This original notebook has no imported source dialect."
    selection = await working_selection(app, head, text)
    previous = head
    head = await app.save(head, "#evidence-save", "save_evidence_note", kind="comment", text=text, selection=selection)
    note = note_with(head, text)
    assert note["status"] == "pending"
    assert note["selection"] == selection
    assert note["evidence"] == [
        next(item for item in previous["evidence_catalog"] if item["id"] == ident) for ident in selection
    ]
    assert note["reviewed_revision"] is None
    assert head["revision"] == previous["revision"] + 1
    assert head["evidence_notes"] == [*previous["evidence_notes"], note]
    for field in ("answers", "graph", "sample", "mapping", "derivation", "evidence_catalog"):
        assert head[field] == previous[field], f"Saving a pending graph note changed {field}"
    assert head["answers"] == {"domain": "Practice original interview"}
    await expect(app.at(f'#evidence-notes [data-note-id="{note["id"]}"]')).to_have_attribute("data-status", "pending")
    assert await tool(app.rpc, "read_interview", {"domain_id": head["domain_id"]}) == head
    await app.leave()
    return head


async def derive(app: App, source: dict, pin: dict) -> dict:
    before = app.counts.copy()
    await app.press("#derive-start", budget=20)
    hint = app.at("#derive-no-key-help")
    await expect(hint).to_be_visible()
    await expect(hint).to_contain_text(re.compile(r"start from scratch", re.I))
    await expect(hint).to_contain_text(re.compile(r"checkpoint", re.I))
    await expect(hint).to_contain_text(re.compile(r"\bnam(?:e|ed)\b.{0,30}\b(?:pin|checkpoint)\b", re.I))
    await expect(app.at("#derive-key")).to_have_value("")
    await expect(app.at("#derive-key")).to_have_attribute(
        "aria-describedby", re.compile(r"(?:^|\s)derive-no-key-help(?:\s|$)")
    )
    await expect(app.at("#derive-load")).to_be_disabled()
    assert app.counts == before, "Showing first-time guidance must not read or create a notebook"
    await app.type("#derive-name", TARGET)
    await expect(app.at("#derive-name")).to_have_value(TARGET)
    assert app.counts == before, "Naming the target must not read or create a notebook"
    await app.type("#derive-key", source["domain_id"])
    loaded, _ = await app.action("#derive-load", "read_interview", {"domain_id": source["domain_id"]})
    assert loaded == source
    await expect(app.at("#derive-pin")).to_contain_text(PIN)
    await app.select("#derive-pin", pin["id"])
    head, args = await app.action(
        "#derive-create",
        "derive_interview",
        guarded(source, checkpoint_id=pin["id"], target_domain=TARGET),
    )
    assert args == guarded(source, checkpoint_id=pin["id"], target_domain=TARGET)
    assert app.counts - before == Counter(read_interview=1, derive_interview=1), (
        "Derivation rebuilt or forked the source"
    )
    assert head["domain_id"] != source["domain_id"]
    assert head["answers"] == {"domain": TARGET}
    assert head["derivation"]["target_domain"] == TARGET
    assert head["derivation"]["source"]["id"] == pin["id"]
    assert head["derivation"]["source"]["name"] == PIN
    assert head["derivation"]["source"]["revision"] == pin["revision"]
    artifact = head["derivation"]["source"]["artifact"]
    assert artifact["format"] == "source-dialect/v1"
    assert artifact["node_types"] == DIALECT["node_types"]
    assert artifact["relationship_types"] == DIALECT["relationship_types"]
    assert "Calibration" not in {node["type"] for node in DIALECT["nodes"]}
    await expect(app.at("#notebook-title")).to_contain_text(TARGET)
    await app.evidence()
    vocabulary = app.at("#evidence-vocabulary")
    for term in (*DIALECT["node_types"], *DIALECT["relationship_types"]):
        await expect(vocabulary).to_contain_text(term)
    catalog = json.dumps(head["evidence_catalog"])
    assert LIVE_ONLY not in catalog, "Derivation silently read live source rows rather than the named pin"
    for row in SAMPLE_ROWS:
        assert row["sheet"] in catalog
    pinned_rows = [item for item in head["evidence_catalog"] if item["kind"] == "raw" and item["layer"] == "sample"]
    assert [item["record"] for item in pinned_rows] == SAMPLE_ROWS
    assert all(item["origin"]["id"] == pin["id"] for item in pinned_rows)
    return head


async def add_input(
    app: App, name: str, status: str, detail: str, evidence_ids: list[str], criterion: tuple[str, str] | None = None
) -> None:
    count = await app.at("[data-input-row]").count()
    await app.press("#evidence-add-input")
    await expect(app.at("[data-input-row]")).to_have_count(count + 1)
    row = app.at("[data-input-row]").nth(count)
    await expect(row.locator('[data-part="name"]')).to_be_focused()
    prefix = f"[data-input-row] >> nth={count}"
    await app.type(prefix + ' >> [data-part="name"]', name)
    await app.select(prefix + ' >> [data-part="status"]', status)
    await app.type(prefix + ' >> [data-part="detail"]', detail)
    for evidence_id in evidence_ids:
        await app.check(prefix + f' >> [data-input-evidence][value="{evidence_id}"]')
    if criterion is not None:
        evidence_id, literal = criterion
        await app.enter_value(prefix + ' >> [data-part="match-record"]', evidence_id)
        await app.enter_value(prefix + ' >> [data-part="match-field"]', "reading")
        await app.type(prefix + ' >> [data-part="match-equals"]', literal)


async def mixed_answer(app: App, head: dict) -> tuple[dict, dict, list[str]]:
    source_items = [item for item in head["evidence_catalog"] if item["origin"]["kind"] == "checkpoint"]
    raw = next(
        item
        for item in source_items
        if item["kind"] == "raw"
        and item["layer"] == "source-dialect"
        and type(field_map(item).get("reading")) is int
        and field_map(item)["reading"] == 0
    )
    textual = next(
        item
        for item in source_items
        if item["kind"] == "raw" and item["layer"] == "source-dialect" and field_map(item).get("reading") == "0"
    )
    selection = [raw["id"], textual["id"]]
    for kind, field, vocabulary in (
        ("node", "type", DIALECT["node_types"]),
        ("edge", "relation", DIALECT["relationship_types"]),
    ):
        candidates = [item for item in source_items if item["kind"] == kind and item["record"].get(field) in vocabulary]
        selection.extend(item["id"] for item in candidates[:2])
    assert Counter(
        next(item["kind"] for item in head["evidence_catalog"] if item["id"] == ident) for ident in selection
    ) == Counter(raw=2, node=2, edge=2)
    await app.selection(selection)
    for kind in ("raw", "node", "edge"):
        await expect(app.at(f'#evidence-catalog input[data-kind="{kind}"]:checked')).to_have_count(2)
    for item in head["evidence_catalog"]:
        if item["id"] not in selection or item["kind"] != "edge":
            continue
        prefix = f'#evidence-catalog .ev-item:has(input[data-evidence-id="{item["id"]}"])'
        for endpoint in item["endpoints"].values():
            await expect(app.at(prefix)).to_contain_text(endpoint["name"])
            await expect(app.at(prefix)).to_contain_text(endpoint["type"])
        await app.expand(prefix + " > details")
        for witness_id in item["witness_ids"]:
            witness = next(entry for entry in head["evidence_catalog"] if entry["id"] == witness_id)
            await expect(app.at(prefix + " > details")).to_contain_text(witness["label"])
    await app.select("#evidence-kind", "answer")
    await app.type("#evidence-text", CONCLUSION)
    await app.type("#evidence-rule", RULE)
    await add_input(
        app,
        "Exact local reading",
        "witnessed",
        "Only numeric zero is the chosen criterion.",
        [raw["id"]],
        (raw["id"], "0"),
    )
    await add_input(app, "Environment", "missing", "No environment was recorded at the selected pin.", [])
    await add_input(
        app,
        "Trial identity",
        "ambiguous",
        "A tray contains the trial but does not identify an observation attempt.",
        selection[:2],
    )
    await app.type("#evidence-counterexample", COUNTEREXAMPLE)
    saved, args = await app.action(
        "#evidence-save",
        "save_evidence_note",
        guarded(head, kind="answer", text=CONCLUSION, selection=selection, rule=RULE, counterexample=COUNTEREXAMPLE),
    )
    requirements = args["required_inputs"]
    assert [(item["name"], item["status"]) for item in requirements] == [
        ("Exact local reading", "witnessed"),
        ("Environment", "missing"),
        ("Trial identity", "ambiguous"),
    ]
    criterion = requirements[0]["match"]
    assert criterion == {"evidence_id": raw["id"], "field": "reading", "equals": 0}
    assert type(criterion["equals"]) is int
    assert all(set(item["evidence_ids"]) <= set(selection) for item in requirements)
    note = note_with(saved, CONCLUSION)
    assert note["status"] == "pending"
    assert note["coverage"] == "partial"
    assert set(note["selection"]) == set(selection)
    assert note["required_inputs"][0]["match_result"] == "matched"
    assert {item["id"]: item for item in note["evidence"]} == {
        item["id"]: item for item in head["evidence_catalog"] if item["id"] in selection
    }
    assert saved["answers"] == head["answers"], "A pending evidence answer silently became a discovery answer"
    card = app.at(f'#evidence-notes article[data-note-id="{note["id"]}"]')
    await expect(card).to_have_attribute("data-status", "pending")
    await expect(card).to_have_attribute("data-coverage", "partial")
    for term in ("pending", "partial", "missing", "ambiguous", CONCLUSION, COUNTEREXAMPLE):
        await expect(card).to_contain_text(re.compile(re.escape(term), re.I))
    return saved, note, selection


async def scalar_counterexample(app: App, head: dict, positive: dict) -> dict:
    raw_id = positive["required_inputs"][0]["match"]["evidence_id"]
    text = "Deliberate counterexample: a string zero is not a numeric zero."
    await app.selection([raw_id])
    await app.select("#evidence-kind", "answer")
    await app.type("#evidence-text", text)
    await app.type("#evidence-rule", RULE)
    await add_input(
        app,
        "Type-sensitive reading",
        "witnessed",
        "Try a string against the same numeric witness.",
        [raw_id],
        (raw_id, '"0"'),
    )
    await app.type("#evidence-counterexample", COUNTEREXAMPLE)
    rejected, args = await app.action(
        "#evidence-save",
        "save_evidence_note",
        guarded(head, kind="answer", text=text, selection=[raw_id]),
        error=True,
    )
    assert "does not match" in json.dumps(rejected)
    assert args["required_inputs"][0]["match"]["equals"] == "0"
    assert await tool(app.rpc, "read_interview", {"domain_id": head["domain_id"]}) == head
    await expect(app.at("#error")).to_be_visible()
    await expect(app.at("#evidence-text")).to_have_value(text)
    await expect(app.at("#evidence-rule")).to_have_value(RULE)
    await expect(app.at("#evidence-counterexample")).to_have_value(COUNTEREXAMPLE)
    assert await app.selected() == [raw_id]
    row = "[data-input-row] >> nth=0"
    await expect(app.at(row + " >> [data-input-evidence]:checked")).to_have_value(raw_id)
    await expect(app.at(row + ' >> [data-part="match-record"]')).to_have_value(raw_id)
    await expect(app.at(row + ' >> [data-part="match-field"]')).to_have_value("reading")
    await expect(app.at(row + ' >> [data-part="match-equals"]')).to_have_value('"0"')
    await app.select(row + ' >> [data-part="status"]', "contradicted")
    saved, corrected_args = await app.action(
        "#evidence-save", "save_evidence_note", guarded(head, kind="answer", text=text, selection=[raw_id])
    )
    assert corrected_args["required_inputs"] == [{**args["required_inputs"][0], "status": "contradicted"}]
    note = note_with(saved, text)
    assert note["status"] == "pending"
    assert note["coverage"] == "partial"
    assert note["required_inputs"][0]["status"] == "contradicted"
    assert note["required_inputs"][0]["match_result"] == "mismatched"
    assert note["required_inputs"][0]["match"] == {"evidence_id": raw_id, "field": "reading", "equals": "0"}
    return await app.save(
        saved,
        f'#evidence-notes [data-note-id="{note["id"]}"] [data-decision="reject"]',
        "save_evidence_review",
        note_id=note["id"],
        decision="reject",
    )


async def layout_matrix(app: App, directory: Path | None, surface: str = "author") -> list[dict]:
    results: list[dict] = []
    focus_selector = "#create-interview" if surface == "landing" else "#evidence-kind"
    controls = (
        ("#create-interview", "#derive-start", "#resume-id")
        if surface == "landing"
        else ("#evidence-kind", "#evidence-text", "#evidence-catalog", "#evidence-save")
    )
    for width, height in ((1280, 900), (390, 844)):
        for theme in ("light", "dark"):
            retained = await app.at(focus_selector).evaluate("el => el === el.ownerDocument.activeElement")
            await app.page.set_viewport_size({"width": width, "height": height})
            await app.page.evaluate(
                """theme => document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',
                  method:'ui/notifications/host-context-changed',params:{theme}}, '*')""",
                theme,
            )
            await expect(app.at("html")).to_have_attribute("data-theme", theme)
            if retained and surface == "author":
                await expect(app.at(focus_selector)).to_be_focused()
                await expect(app.at(focus_selector)).to_be_in_viewport()
            # Exercise fresh keyboard navigation in each layout, not just the retained DOM focus.
            if await app.at(focus_selector).evaluate("el => el === el.ownerDocument.activeElement"):
                await app.page.keyboard.press("Tab")
            await app.tab_to(focus_selector, budget=20 if surface == "landing" else 240)
            dimensions = await app.at("html").evaluate("""el => ({
              viewport:innerWidth, document:el.scrollWidth, body:el.ownerDocument.body.scrollWidth
            })""")
            assert dimensions["viewport"] == width
            assert max(dimensions["document"], dimensions["body"]) <= width + 1, dimensions
            for selector in controls:
                bounds = await app.at(selector).bounding_box()
                assert bounds is not None, selector
                assert bounds["x"] >= 0, (selector, bounds)
                assert bounds["x"] + bounds["width"] <= width + 1, (selector, bounds)
            focus = await app.capture(directory, f"{width}-{theme}-{surface}-focus")
            results.append(
                {
                    "surface": surface,
                    "width": width,
                    "height": height,
                    "theme": theme,
                    "overflow": dimensions,
                    "focus": focus,
                }
            )
    return results


async def review_and_export(app: App, head: dict, note: dict) -> tuple[dict, dict, dict]:
    head = await app.save(
        head,
        f'#evidence-notes [data-note-id="{note["id"]}"] [data-decision="accept"]',
        "save_evidence_review",
        note_id=note["id"],
        decision="accept",
    )
    accepted = note_with(head, CONCLUSION)
    assert accepted["status"] == "accepted"
    assert accepted["coverage"] == "partial"
    card = app.at(f'#evidence-notes [data-note-id="{note["id"]}"]')
    await expect(card).to_contain_text(re.compile("partial", re.I))
    assert head["answers"] == {"domain": TARGET}, "Review silently promoted an evidence note into the legacy handoff"
    await app.selection(note["selection"])
    await app.select("#evidence-kind", "question")
    await app.type("#evidence-text", "Which environment and attempt does this reading describe?")
    questioned, _ = await app.action(
        "#evidence-save",
        "save_evidence_note",
        guarded(head, kind="question", text="Which environment and attempt does this reading describe?"),
    )
    question = questioned["evidence_notes"][-1]
    head = await app.save(
        questioned,
        f'#evidence-notes [data-note-id="{question["id"]}"] [data-decision="reject"]',
        "save_evidence_review",
        note_id=question["id"],
        decision="reject",
    )
    assert next(item for item in head["evidence_notes"] if item["id"] == question["id"])["status"] == "rejected"
    await app.selection(note["selection"])
    await app.select("#evidence-kind", "comment")
    await app.type("#evidence-text", PENDING_COMMENT)
    head = await app.save(
        head, "#evidence-save", "save_evidence_note", kind="comment", text=PENDING_COMMENT, selection=note["selection"]
    )
    assert note_with(head, PENDING_COMMENT)["status"] == "pending"
    legacy, _ = await app.action("#export-handoff", "export_handoff", {"domain_id": head["domain_id"]})
    expected = {
        key: head["answers"].get(key, "" if isinstance(value, str) else []) for key, value in smoke.HANDOFF.items()
    }
    assert legacy["handoff_note"] == expected
    await expect(app.at("#handoff-json")).not_to_have_value("")
    assert json.loads(await app.at("#handoff-json").input_value()) == expected
    enriched, _ = await app.action("#export-evidence", "export_evidence", {"domain_id": head["domain_id"]})
    await expect(app.at("#evidence-json")).not_to_have_value("")
    rendered = json.loads(await app.at("#evidence-json").input_value())
    assert rendered == enriched, "Displayed evidence export differs from the real server result"
    assert enriched["evidence_notes"] == [accepted], "Export included a pending or rejected note"
    exported_text = json.dumps(enriched)
    for term in (TARGET, PIN, CONCLUSION, "accepted", "partial", COUNTEREXAMPLE):
        assert term in exported_text, term
    for ident in note["selection"]:
        assert ident in exported_text
    assert head["domain_id"] not in exported_text, "Evidence export leaked the target resume key"
    return head, legacy, enriched


async def stale_draft(app: App, head: dict, selection: list[str]) -> dict:
    await app.selection(selection)
    await app.select("#evidence-kind", "comment")
    await app.type("#evidence-text", DRAFT)
    newer = await tool(app.rpc, "save_answer", guarded(head, key="intent", value="Concurrent synthetic edit"))
    denied, args = await app.action(
        "#evidence-save",
        "save_evidence_note",
        guarded(head, kind="comment", text=DRAFT, selection=selection),
        error=True,
    )
    assert "Revision conflict" in json.dumps(denied)
    assert args["expected_revision"] == head["revision"]
    await expect(app.at("#error")).to_be_visible()
    await expect(app.at("#evidence-text")).to_have_value(DRAFT)
    assert set(await app.selected()) == set(selection)
    assert await tool(app.rpc, "read_interview", {"domain_id": head["domain_id"]}) == newer
    refreshed, _ = await app.action("#refresh-state", "read_interview", {"domain_id": head["domain_id"]})
    assert refreshed == newer
    assert newer["evidence_notes"] == head["evidence_notes"]
    assert newer["derivation"] == head["derivation"]
    assert {item["id"] for item in newer["evidence_catalog"]}.issuperset(selection)
    await expect(app.at("#evidence-text")).to_have_value(DRAFT)
    assert not await app.selected(), "A changed revision silently reused a stale selection"
    await expect(app.at("#evidence-notice")).to_contain_text("Reselect evidence")
    await app.selection(selection)
    return newer


async def pin_and_fork(app: App, head: dict) -> tuple[dict, dict]:
    await app.press("#open-checkpoints")
    await app.type("#checkpoint-name", "Reviewed partial conclusion")
    if await app.at("#checkpoint-model").is_enabled():
        await app.select("#checkpoint-model", "exclude")
    pinned = await app.save(head, "#checkpoint-save", "save_checkpoint", name="Reviewed partial conclusion")
    pin = pinned["checkpoints"][-1]
    viewed, _ = await app.action(
        f'[data-checkpoint-id="{pin["id"]}"]',
        "read_checkpoint",
        {"domain_id": head["domain_id"], "checkpoint_id": pin["id"]},
    )
    assert viewed["snapshot"]["evidence_notes"] == head["evidence_notes"]
    assert viewed["snapshot"]["derivation"] == head["derivation"]
    material = app.at("#checkpoint-material")
    for position in range(await material.locator("details").count()):
        await app.expand(f"#checkpoint-material details >> nth={position}")
    await expect(material).to_contain_text(CONCLUSION, use_inner_text=False)
    await expect(material).not_to_contain_text(DRAFT, use_inner_text=False)
    await app.press("#checkpoint-fork")
    fork = await app.save(pinned, "#checkpoint-confirm-fork", "fork_checkpoint", checkpoint_id=pin["id"])
    assert fork["domain_id"] != head["domain_id"]
    assert fork["revision"] == 0
    remap = fork_links(viewed["snapshot"], fork)
    await app.evidence()
    await expect(app.at("#evidence-text")).not_to_have_value(DRAFT)
    assert not await app.selected(), "A source notebook's unsaved selection transferred to a fork"
    original_raw = note_with(head, CONCLUSION)["required_inputs"][0]["match"]["evidence_id"]
    fork_raw = remap[original_raw]
    await app.selection([fork_raw])
    await app.select("#evidence-kind", "comment")
    await app.type("#evidence-text", FORK_ONLY)
    fork, _ = await app.action(
        "#evidence-save", "save_evidence_note", guarded(fork, kind="comment", text=FORK_ONLY, selection=[fork_raw])
    )
    assert note_with(fork, FORK_ONLY)["selection"] == [fork_raw]
    assert note_with(fork, FORK_ONLY)["evidence"][0]["origin"] == next(
        item["origin"] for item in head["evidence_catalog"] if item["id"] == original_raw
    )
    assert await tool(app.rpc, "read_interview", {"domain_id": head["domain_id"]}) == pinned
    return pinned, fork


async def run(binary: Path, chromium: Path | None, screenshots: Path | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="knowledge-evidence-smoke-") as directory:
        home = Path(directory)
        async with smoke.pw.async_playwright() as playwright:
            browser = await playwright.chromium.launch(executable_path=chromium)
            apps: list[App] = []
            try:
                async with server(binary, home) as rpc, mounted(browser, rpc) as app:
                    apps.append(app)
                    await expect(app.at("#create-interview")).to_be_enabled()
                    matrix = await layout_matrix(app, screenshots, surface="landing")
                    source, pin, frozen = await fixture(app)
                    original_head = await original(app)
                    head = await derive(app, source, pin)
                    head, note, selection = await mixed_answer(app, head)
                    matrix.extend(await layout_matrix(app, screenshots))
                    head = await scalar_counterexample(app, head, note)
                    head, _, _ = await review_and_export(app, head, note)
                    head = await stale_draft(app, head, selection)
                    pinned, fork = await pin_and_fork(app, head)
                    await app.leave()
                    await app.resume(original_head)
                    await app.evidence()
                    await expect(app.at("#evidence-text")).to_have_value("")
                    assert not await app.selected(), "Evidence selections crossed into an unrelated original notebook"
                    assert CONCLUSION not in json.dumps(original_head)
                    await app.leave()
                    await app.resume(source)
                    assert (
                        await tool(
                            rpc, "read_checkpoint", {"domain_id": source["domain_id"], "checkpoint_id": pin["id"]}
                        )
                        == frozen
                    )
                    assert await tool(rpc, "read_interview", {"domain_id": source["domain_id"]}) == source
                async with server(binary, home) as rpc, mounted(browser, rpc) as reopened:
                    apps.append(reopened)
                    assert await tool(rpc, "read_interview", {"domain_id": original_head["domain_id"]}) == original_head
                    await reopened.resume(pinned)
                    await reopened.evidence()
                    await expect(reopened.at("#evidence-notes")).to_contain_text(CONCLUSION)
                    await expect(reopened.at("#evidence-notes")).not_to_contain_text(FORK_ONLY)
                    await expect(reopened.at("#evidence-text")).to_have_value("")
                    assert not await reopened.selected()
                    assert note_with(pinned, CONCLUSION)["status"] == "accepted"
                    assert note_with(pinned, CONCLUSION)["coverage"] == "partial"
                    assert DRAFT not in json.dumps(pinned["evidence_notes"])
                    await reopened.leave()
                    await reopened.resume(fork)
                    await reopened.evidence()
                    await expect(reopened.at("#evidence-notes")).to_contain_text(FORK_ONLY)
                    await expect(reopened.at("#evidence-text")).to_have_value("")
                    assert not await reopened.selected()
                    inherited = {
                        **fork,
                        "evidence_notes": [note for note in fork["evidence_notes"] if note["text"] != FORK_ONLY],
                    }
                    fork_links(pinned, inherited)
                    assert await tool(rpc, "read_interview", {"domain_id": source["domain_id"]}) == source
                    assert (
                        await tool(
                            rpc, "read_checkpoint", {"domain_id": source["domain_id"], "checkpoint_id": pin["id"]}
                        )
                        == frozen
                    )
                assert len({entry.resource_hash for entry in apps}) == 1
                return {
                    "host": "offline Chromium MCP Apps test host (not Unified)",
                    "chromium": browser.version,
                    "server_binary": str(binary),
                    "resource": smoke.URI,
                    "resource_sha256": app.resource_hash,
                    "app_initiated_calls": dict(sum((entry.counts for entry in apps), Counter())),
                    "keyboard_only": True,
                    "tab_routes": [route for entry in apps for route in entry.tabs],
                    "mixed_selection": {"raw": 2, "node": 2, "edge": 2},
                    "viewport_theme_focus_evidence": matrix,
                    "screenshots_sha256": {path: digest for entry in apps for path, digest in entry.images.items()},
                    "verified": [
                        "original authoring",
                        "keyboard working node and edge additions preserve raw selection and unsaved writing",
                        "exact working citations saved pending without answer or graph promotion",
                        "playground projections cannot add note evidence",
                        "first-time derivation guidance before source lookup",
                        "target-first named-pin derivation",
                        "generic dialect vocabulary",
                        "keyboard generic pin inclusion and relationship inspector",
                        "explicit pin rows rather than later live rows",
                        "numeric versus string scalar criterion",
                        "witnessed mismatch rejected; corrected contradiction saved",
                        "pending and accepted partial answer",
                        "explicit rejection",
                        "both exports",
                        "stale save preserves writing; refresh requires reselection",
                        "no cross-notebook draft or selection transfer",
                        "pin review and independent fork",
                        "fork citation and note identities rekeyed with preserved origin",
                        "resume after server restart",
                        "source head and pin unchanged",
                    ],
                }
            finally:
                await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", required=True, help="Integrated, installed MCP stdio executable")
    parser.add_argument("--chromium", type=Path, help="Use an existing Chromium executable")
    parser.add_argument("--screenshots", type=Path, metavar="DIR", help="Save masked synthetic viewport/focus evidence")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary or not __debug__:
        parser.error("Run without -O and specify an installed --binary")
    try:
        result = asyncio.run(run(Path(binary).absolute(), args.chromium, args.screenshots))
    except Exception:
        raise SystemExit(redact(traceback.format_exc())) from None
    print(redact(json.dumps(result, indent=2)))


if __name__ == "__main__":
    main()
