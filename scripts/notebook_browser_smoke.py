# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Exercise portable notebooks against an installed MCP App, with real stdio.

    uv run --offline --no-project scripts/notebook_browser_smoke.py \
        --binary /path/to/installed/knowledge-creation-mcp --chromium /path/to/chrome

Optional: --screenshots DIR, --require-keyboard-clipboard. The latter fails rather
than reporting unavailable native clipboard support. No product modules or source
HTML are imported. Fresh temporary stores, an offline Chromium browser and the
shared opaque-origin host are used throughout. Only the primary download case
opts into allow-downloads; the default sandbox is tested separately. This is not
Unified coverage. No settings, real notebooks, provider calls or deployments.

The downloaded file lives only in the temporary directory. The JSON report keeps
its hash and size, never its private contents. Pure harness checks can be run with
pytest scripts/notebook_browser_smoke.py in an environment with Playwright.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from collections import Counter
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import re
import shutil
import tempfile
import traceback
from typing import Any

smoke = import_module(".browser_smoke", __package__) if __package__ else import_module("browser_smoke")
evidence = (
    import_module(".evidence_browser_smoke", __package__) if __package__ else import_module("evidence_browser_smoke")
)
checkpoint = (
    import_module(".checkpoint_browser_smoke", __package__)
    if __package__
    else import_module("checkpoint_browser_smoke")
)
expect = smoke.expect
CHUNK_BYTES = 72 * 1024
MAX_BYTES = 128 * 1024 * 1024
DOMAIN = "Synthetic portable crate notebook"
PENDING = "PRIVATE saved pending proposal: unissued copper route"
REJECTED = "PRIVATE saved rejected proposal: abandoned cobalt route"
DRAFT_ANSWER = "UNSAVED amber answer must not travel"
DRAFT_SAMPLE = "crate,aisle\nUNSAVED_SAMPLE,Nowhere"
DRAFT_NOTE = "UNSAVED evidence note must not travel"
DRAFT_MODEL = "The third log records a tin lid."
OTHER = "Independent green notebook, never the copper export"
FIELDS = ("answers", "sample", "mapping", "gaps")


def guarded(head: dict, **fields: Any) -> dict:
    return evidence.guarded(head, **fields)


def decoded_chunk(result: dict, offset: int, total: int | None = None) -> bytes:
    """Validate byte offsets, bounded decoded chunks and one immutable total."""
    assert type(result["total_bytes"]) is int
    assert 0 < result["total_bytes"] <= MAX_BYTES
    assert total is None or result["total_bytes"] == total, "Export total changed during transfer"
    raw = base64.b64decode(result["chunk"], validate=True)
    assert 0 < len(raw) <= CHUNK_BYTES
    assert type(result["next_offset"]) is int
    assert result["next_offset"] == offset + len(raw) <= result["total_bytes"]
    return raw


def graph_state(graph: dict) -> dict:
    """Compare saved graph semantics without prescribing notebook-local identities."""
    labels = {item["id"]: item["label"] for item in graph["nodes"]}
    assert len(set(labels.values())) == len(labels), "Fixture needs unique node labels"
    nodes = [{key: value for key, value in item.items() if key != "id"} for item in graph["nodes"]]
    edges = [
        {
            **{key: value for key, value in item.items() if key not in {"id", "from", "to"}},
            "from": labels[item["from"]],
            "to": labels[item["to"]],
        }
        for item in graph["edges"]
    ]
    return {"nodes": sorted(nodes, key=lambda item: item["label"]), "edges": sorted(edges, key=json_key)}


def json_key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def saved_state(view: dict) -> dict:
    return {
        **{key: view[key] for key in FIELDS},
        "graph": graph_state(view["graph"]),
        "proposals": [{key: value for key, value in item.items() if key != "id"} for item in view["proposals"]],
    }


class Gate:
    """Admit only an armed UI action, including its ordered streaming calls."""

    def __init__(self, rpc: smoke.Stdio):
        self.rpc = rpc
        self.mode: str | None = "single"
        self.expected: tuple[str, dict] = ("open_interview", {})
        self.calls: Counter[str] = Counter()
        self.raw = bytearray()
        self.total: int | None = None
        self.offset = 0
        self.transfer_id: str | None = None
        self.cancel_id: str | None = None
        self.import_bytes = b""
        self.head: dict = {}
        self.transfers: list[dict] = []

    async def send(self, message: dict) -> None:
        await self.rpc.send(message)

    def arm(self, name: str, args: dict) -> None:
        assert self.mode is None, "Previous action has not finished"
        self.mode, self.expected = "single", (name, args)

    def export(self, head: dict) -> None:
        assert self.mode is None
        self.mode, self.head = "export", head
        self.raw, self.total, self.offset = bytearray(), None, 0

    def opening(self, raw: bytes) -> None:
        assert self.mode is None
        assert 0 < len(raw) <= MAX_BYTES
        self.mode, self.import_bytes = "begin", raw
        self.offset, self.transfer_id = 0, None

    async def request(self, method: str, params: dict, timeout: int = 10) -> dict:
        if method != "tools/call":
            return await self.rpc.request(method, params, timeout)
        name, args = params["name"], params["arguments"]
        mode = self.mode
        if name == "open_notebook_cancel" and self.cancel_id is not None:
            assert args == {"transfer_id": self.cancel_id}
            self.cancel_id = None
        elif mode == "single":
            assert (name, args) == self.expected, f"Unexpected tool/arguments: {name}"
            self.mode = None
        elif mode == "export":
            assert name == "export_notebook_chunk"
            assert args == guarded(self.head, offset=self.offset), "Export used another notebook or revision"
        elif mode == "begin":
            assert name == "open_notebook_begin"
            assert args == {"total_bytes": len(self.import_bytes)}
        elif mode == "upload":
            assert name == "open_notebook_chunk"
            assert set(args) == {"transfer_id", "offset", "chunk"}
            assert args["transfer_id"] == self.transfer_id
            assert args["offset"] == self.offset
            part = base64.b64decode(args["chunk"], validate=True)
            assert 0 < len(part) <= CHUNK_BYTES
            assert part == self.import_bytes[self.offset : self.offset + len(part)], "UI changed chosen bytes"
        elif mode == "finish":
            assert name == "open_notebook_finish"
            assert args == {"transfer_id": self.transfer_id}
        else:
            raise AssertionError(f"Unprompted UI call: {name}")
        assert name not in {"inspect_source", "reason_evidence"}, "No network or model calls permitted"
        result = await self.rpc.request(method, params, timeout)
        self.calls[name] += 1
        if result.get("isError"):
            self.cancel_id = self.transfer_id if mode in {"upload", "finish"} else None
            self.mode = None
            return result
        out = result["structuredContent"]
        if name == "open_notebook_cancel":
            assert out == {"cancelled": True}
        elif mode == "export":
            part = decoded_chunk(out, self.offset, self.total)
            self.raw.extend(part)
            self.offset, self.total = out["next_offset"], out["total_bytes"]
            if self.offset == self.total:
                self.mode = None
                self.transfers.append({"kind": "export", "bytes": self.total})
        elif mode == "begin":
            self.transfer_id = out["transfer_id"]
            assert isinstance(self.transfer_id, str)
            assert self.transfer_id
            self.mode = "upload"
        elif mode == "upload":
            self.offset += len(base64.b64decode(args["chunk"], validate=True))
            assert out == {"next_offset": self.offset}
            self.mode = "finish" if self.offset == len(self.import_bytes) else "upload"
        elif mode == "finish":
            self.mode = None
            self.transfers.append({"kind": "open", "bytes": len(self.import_bytes)})
        return result


class Book:
    def __init__(self, app: smoke.App, gate: Gate):
        self.app, self.gate, self.at = app, gate, app.at
        self.downloads: list[Any] = []
        app.page.on("download", lambda download: self.downloads.append(download))

    async def action(self, selector: str, name: str, args: dict) -> dict:
        self.gate.arm(name, args)
        return await self.app.click(selector, name)

    async def resume(self, head: dict) -> None:
        await self.at("#resume-id").fill(head["domain_id"])
        view = await self.action("#resume-interview", "read_interview", {"domain_id": head["domain_id"]})
        assert view == head
        await expect(self.at("#domain-id")).to_have_value(head["domain_id"])

    async def prepare(self, head: dict, error: bool = False) -> bytes:
        await self.at("#download-notebook").click()
        panel = self.at("#notebook-export")
        await expect(panel).to_be_visible()
        for term in (r"private|sensitive", r"reject", r"draft|unsaved", r"model", r"pin|checkpoint"):
            await expect(panel).to_contain_text(re.compile(term, re.I))
        self.gate.export(head)
        await self.at("#prepare-notebook").click()
        while True:
            name, _, result = await asyncio.wait_for(self.app.calls.get(), 12)
            assert name == "export_notebook_chunk"
            self.app.counts[name] += 1
            if result.get("isError"):
                assert error, result
                await expect(self.at("#error")).to_be_visible()
                await self.no_export()
                return b""
            assert not error, "Expected a stale-revision failure, but export returned notebook data"
            if self.gate.mode is None and self.app.calls.empty():
                break
        await expect(self.at("#save-notebook-file")).to_be_visible()
        await expect(self.at("#save-notebook-file")).to_have_attribute("href", re.compile(r"^blob:"))
        raw = bytes(self.gate.raw)
        assert json.loads(raw)["format"] == "sst-notebook/v1"
        return raw

    async def no_export(self) -> None:
        assert not await self.at("#save-notebook-file").get_attribute("href"), "Stale download URL survived"
        await expect(self.at("#notebook-copy-text")).to_have_value("")

    async def fallback(self, raw: bytes) -> None:
        await self.at("#show-notebook-text").click()
        control = self.at("#notebook-copy-text")
        await expect(control).to_be_visible()
        await expect(control).to_have_attribute("readonly", "")
        assert (await control.input_value()).encode() == raw, "Fallback is not the complete downloaded JSON"
        assert await control.evaluate("el => el === el.ownerDocument.activeElement"), "Fallback was not focused"
        assert await control.evaluate("el => el.selectionStart === 0 && el.selectionEnd === el.value.length")

    async def import_panel(self) -> None:
        await self.at("#open-notebook").click()
        await expect(self.at("#notebook-import")).to_be_visible()
        await expect(self.at("#notebook-paste")).to_be_visible()
        await expect(self.at("#notebook-import")).to_contain_text(re.compile(r"draft|unsaved", re.I))

    async def choose(self, path: Path) -> None:
        async with self.app.page.expect_file_chooser() as event:
            await self.at("#notebook-file").click()
        await (await event.value).set_files(path)

    async def open_bytes(self, raw: bytes, selector: str) -> dict:
        self.gate.opening(raw)
        await self.at(selector).click()
        while True:
            name, _, result = await asyncio.wait_for(self.app.calls.get(), 12)
            assert name in {"open_notebook_begin", "open_notebook_chunk", "open_notebook_finish"}, name
            self.app.counts[name] += 1
            assert not result.get("isError"), (name, result)
            if name == "open_notebook_finish":
                head = result["structuredContent"]
                break
        await expect(self.at("#domain-id")).to_have_value(head["domain_id"])
        await expect(self.at("#notebook-import")).to_be_hidden()
        await expect(self.at("#notebook-file")).to_have_value("")
        await expect(self.at("#notebook-paste")).to_have_value("")
        await self.no_export()
        return head

    async def leave(self) -> None:
        await checkpoint.expand(self.at("#private-panel"))
        await self.at("#leave").click()
        if await self.at("#leave-warning").is_visible():
            await self.at("#discard-leave").click()
        await expect(self.at("#landing")).to_be_visible()

    async def screenshot(self, directory: Path | None, name: str) -> None:
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            await self.app.page.screenshot(
                path=directory / f"notebook-{name}.png",
                animations="disabled",
                mask=[self.at('input[type="password"], #domain-id, #notebook-copy-text, #notebook-paste')],
            )


@asynccontextmanager
async def opened(browser: Any, binary: Path, home: Path, downloads: bool = False) -> AsyncGenerator[Book]:
    home.mkdir(mode=0o700)
    async with evidence.server(binary, home) as rpc:
        gate = Gate(rpc)
        async with smoke.mount(browser, gate, allow_downloads=downloads) as app:
            book = Book(app, gate)
            await expect(app.page.locator("iframe")).to_have_attribute(
                "sandbox", "allow-scripts allow-downloads" if downloads else "allow-scripts"
            )
            yield book
            assert gate.mode is None
            assert gate.calls == app.counts + Counter(open_interview=1)
            assert not await app.page.evaluate("window.hostMessages.length"), "Notebook bytes were sent to host chat"


async def fixture(rpc: smoke.Stdio) -> tuple[dict, list[dict]]:
    """Use existing synthetic fixture data, never a product import or exported-envelope layout."""
    await evidence.tool(rpc, "open_notebook_begin", {"total_bytes": MAX_BYTES + 1}, error=True)
    head = await evidence.tool(rpc, "create_interview", {})
    for key, value in (("domain", DOMAIN), ("intent", "Locate the saved synthetic crate")):
        head = await evidence.tool(rpc, "save_answer", guarded(head, key=key, value=value))
    head = await evidence.tool(rpc, "save_sample", guarded(head, text=smoke.SAMPLE, format="csv"))
    head = await evidence.tool(rpc, "save_mapping", guarded(head, source="crate", target="aisle", label="shelved at"))
    seed = {
        "proposals": [
            {"key": key, "value": [value], "citations": [checkpoint.CITE]}
            for key, value in (("scope_out", PENDING), ("principles", REJECTED))
        ],
        "gaps": [checkpoint.GAP],
    }
    head = await evidence.tool(rpc, "save_seed", guarded(head, seed=seed))
    rejected = next(item for item in head["proposals"] if item["key"] == "principles")
    head = await evidence.tool(rpc, "save_decision", guarded(head, proposal_id=rejected["id"], decision="reject"))
    pins = []
    # Repeated small, valid pins exercise chunking without bypassing input bounds.
    for index in range(16):
        model = {"text": checkpoint.artifact(1)} if index % 2 == 0 else {}
        head = await evidence.tool(
            rpc,
            "save_checkpoint",
            guarded(head, name=f"Synthetic portable pin {index + 1:02}", **({"model": model} if model else {})),
        )
        pins.append(
            await evidence.tool(
                rpc, "read_checkpoint", {"domain_id": head["domain_id"], "checkpoint_id": head["checkpoints"][-1]["id"]}
            )
        )
    return head, pins


async def compare_saved(book: Book, expected: dict, pins: list[dict], actual: dict) -> None:
    assert actual["domain_id"] != expected["domain_id"], "Opening reused the original resume key"
    assert saved_state(actual) == saved_state(expected), "Open did not restore the explicit saved notebook state"
    assert len(actual["checkpoints"]) == len(pins)
    assert actual["derivation"] == expected["derivation"]
    assert actual["carried_model"] == expected["carried_model"]
    assert actual["evidence_notes"] == expected["evidence_notes"] == []
    for summary, previous in zip(actual["checkpoints"], pins, strict=True):
        assert {key: value for key, value in summary.items() if key != "id"} == {
            key: value for key, value in previous["checkpoint"].items() if key != "id"
        }
        current = await evidence.tool(
            book.gate.rpc, "read_checkpoint", {"domain_id": actual["domain_id"], "checkpoint_id": summary["id"]}
        )
        assert saved_state(current["snapshot"]) == saved_state(previous["snapshot"])
        assert current["model"] == previous["model"], "Pinned model did not travel exactly"
    assert await evidence.tool(book.gate.rpc, "read_interview", {"domain_id": actual["domain_id"]}) == actual
    await expect(book.at("#notebook-title")).to_contain_text(DOMAIN)
    await expect(book.at("#sample-preview")).to_contain_text("Citrine-01")
    await expect(book.at("#mapping-target")).to_have_value("aisle")


async def drafts(book: Book) -> None:
    await book.at("#answer-value").fill(DRAFT_ANSWER)
    await book.at("#sample-text").fill(DRAFT_SAMPLE)
    await book.at("#evidence-open").click()
    await book.at("#evidence-text").fill(DRAFT_NOTE)
    await book.at("#view-ontology").click()
    await checkpoint.expand(book.at("#ontology-import"))
    text = checkpoint.artifact(3)
    await book.at("#ontology-text").fill(text)
    await book.action("#preview-ontology", "preview_ontology", {"text": text})
    await book.at("#view-sketch").click()


async def assert_drafts(book: Book) -> None:
    for selector, value in (
        ("#answer-value", DRAFT_ANSWER),
        ("#sample-text", DRAFT_SAMPLE),
        ("#evidence-text", DRAFT_NOTE),
        ("#ontology-text", checkpoint.artifact(3)),
    ):
        await expect(book.at(selector)).to_have_value(value)


async def invalid_open(book: Book, head: dict, downloaded: Path) -> None:
    """Neither malformed JSON nor an incomplete envelope may replace live work."""
    before = await book.at("#graph").inner_html()
    await book.import_panel()
    for index, malformed in enumerate((b"not JSON", b'{"format":"sst-notebook/v1"}')):
        await book.at("#notebook-paste").fill(malformed.decode())
        if index:
            await expect(book.at("#error")).to_be_hidden()
        book.gate.opening(malformed)
        await book.at("#open-notebook-paste").click()
        while True:
            name, _, result = await asyncio.wait_for(book.app.calls.get(), 12)
            book.app.counts[name] += 1
            assert name in {"open_notebook_begin", "open_notebook_chunk", "open_notebook_finish"}
            if name == "open_notebook_finish":
                assert result.get("isError"), "An invalid notebook opened successfully"
                break
            assert not result.get("isError"), (name, result)
        await expect(book.at("#error")).to_be_visible()
        await assert_drafts(book)
        await expect(book.at("#notebook-import")).to_be_visible()
        await expect(book.at("#domain-id")).to_have_value(head["domain_id"])
        assert await book.at("#graph").inner_html() == before
        assert await evidence.tool(book.gate.rpc, "read_interview", {"domain_id": head["domain_id"]}) == head
        # The error is shown after any best-effort transfer cancellation completes.
        while not book.app.calls.empty():
            name, _, result = book.app.calls.get_nowait()
            assert name == "open_notebook_cancel"
            assert not result.get("isError")
            book.app.counts[name] += 1
        book.gate.cancel_id = None
    await book.choose(downloaded)
    await expect(book.at("#error")).to_be_hidden()
    await book.at("#close-notebook-file").click()
    await expect(book.at("#notebook-import")).to_be_hidden()
    await book.import_panel()
    await expect(book.at("#error")).to_be_hidden()
    await book.at("#close-notebook-file").click()


async def blocked_download(book: Book, head: dict) -> dict:
    await book.resume(head)
    raw = await book.prepare(head)
    await expect(book.app.page.locator("iframe")).to_have_attribute("sandbox", "allow-scripts")
    try:
        async with book.app.page.expect_download(timeout=1500):
            await book.at("#save-notebook-file").click()
    except smoke.pw.TimeoutError:
        pass
    else:
        raise AssertionError("Default sandbox unexpectedly emitted a download")
    assert not book.downloads, "Default sandbox unexpectedly allowed a download"
    await book.fallback(raw)
    await book.at("#close-notebook-file").click()
    return {"attempted_anchor_click": True, "sandbox": "allow-scripts", "no_download_event_within_ms": 1500}


async def stale_and_cross_notebook(book: Book, head: dict) -> dict:
    raw = await book.prepare(head)
    await book.fallback(raw)
    newer = await evidence.tool(
        book.gate.rpc, "save_answer", guarded(head, key="intent", value="Concurrent saved edit after download")
    )
    await book.prepare(head, error=True)
    await assert_drafts(book)
    assert await evidence.tool(book.gate.rpc, "read_interview", {"domain_id": head["domain_id"]}) == newer
    await book.at("#close-notebook-file").click()
    refreshed = await book.action("#refresh-state", "read_interview", {"domain_id": head["domain_id"]})
    assert refreshed == newer
    await book.fallback(await book.prepare(newer))
    await book.leave()
    assert not await book.at("#download-notebook").is_visible(), "Landing offered export without an active notebook"
    await book.no_export()
    other = await book.action("#create-interview", "create_interview", {})
    await book.at("#answer-value").fill(OTHER)
    other = await book.action("#save-answer", "save_answer", guarded(other, key="domain", value=OTHER))
    await book.no_export()
    raw = await book.prepare(other)
    assert OTHER in raw.decode()
    assert REJECTED not in raw.decode()
    assert DOMAIN not in raw.decode()
    await book.at("#close-notebook-file").click()
    return newer


async def run(binary: Path, chromium: Path | None, screenshots: Path | None, require_clipboard: bool = False) -> dict:
    with tempfile.TemporaryDirectory(prefix="knowledge-notebook-smoke-") as directory:
        root = Path(directory)
        async with smoke.pw.async_playwright() as playwright:
            browser = await playwright.chromium.launch(executable_path=chromium)
            books: list[Book] = []
            try:
                async with opened(browser, binary, root / "source", downloads=True) as source:
                    books.append(source)
                    head, pins = await fixture(source.gate.rpc)
                    await source.resume(head)
                    await drafts(source)
                    await source.at("#download-notebook").click()
                    await expect(source.at("#save-notebook-model")).to_be_visible()
                    await expect(source.at("#prepare-notebook")).to_contain_text("without saving this preview")
                    excluded = await source.prepare(head)
                    assert len(excluded) > CHUNK_BYTES, "Fixture must cross the 72 KiB transfer boundary"
                    assert source.app.counts["export_notebook_chunk"] > 1
                    text = excluded.decode()
                    assert PENDING in text, "Portable file lost a saved pending proposal"
                    assert REJECTED in text, "Portable file lost a saved rejected proposal"
                    for draft in (DRAFT_ANSWER, "UNSAVED_SAMPLE", DRAFT_NOTE, DRAFT_MODEL):
                        assert draft not in text, "Export leaked an unsubmitted draft"
                    await assert_drafts(source)
                    assert (
                        await evidence.tool(source.gate.rpc, "read_interview", {"domain_id": head["domain_id"]}) == head
                    )
                    old = head
                    head = await source.action(
                        "#save-notebook-model",
                        "save_notebook_model",
                        guarded(head, model={"text": checkpoint.artifact(3)}),
                    )
                    assert head["revision"] == old["revision"] + 1
                    assert head["domain_id"] == old["domain_id"]
                    assert saved_state(head) == saved_state(old)
                    assert head["checkpoints"] == old["checkpoints"]
                    assert DRAFT_MODEL in json.dumps(head["carried_model"])
                    await assert_drafts(source)
                    await expect(source.at("#save-notebook-model")).to_be_hidden()
                    await source.no_export()
                    raw = await source.prepare(head)
                    assert DRAFT_MODEL in raw.decode(), "Saved model did not travel"
                    for draft in (DRAFT_ANSWER, "UNSAVED_SAMPLE", DRAFT_NOTE):
                        assert draft not in raw.decode(), "Model save exported an unrelated draft"
                    async with source.app.page.expect_download() as event:
                        await source.at("#save-notebook-file").click()
                    download = await event.value
                    assert await download.failure() is None
                    assert download.suggested_filename.endswith(".sst-notebook.json")
                    saved = root / download.suggested_filename
                    await download.save_as(saved)
                    assert saved.read_bytes() == raw, "Download event did not save the exported bytes"
                    assert len(source.downloads) == 1
                    await source.fallback(raw)
                    await source.screenshot(screenshots, "export-warning-and-fallback")
                    await source.at("#close-notebook-file").click()
                    await invalid_open(source, head, saved)
                    latest = await stale_and_cross_notebook(source, head)
                    await drafts(source)
                    await source.import_panel()
                    await source.choose(saved)
                    active_head = await source.open_bytes(raw, "#open-notebook-file")
                    await compare_saved(source, head, pins, active_head)
                    assert (
                        await evidence.tool(source.gate.rpc, "read_interview", {"domain_id": head["domain_id"]})
                        == latest
                    ), "Opening a backup overwrote the original notebook"
                    await expect(source.at("#answer-value")).not_to_have_value(DRAFT_ANSWER)
                    await expect(source.at("#sample-text")).not_to_have_value(DRAFT_SAMPLE)
                    await expect(source.at("#evidence-text")).to_have_value("")
                    await expect(source.at("#ontology-text")).to_have_value("")
                async with opened(browser, binary, root / "file-target", downloads=True) as file_book:
                    books.append(file_book)
                    assert not (root / "file-target" / "interviews").exists()
                    await file_book.import_panel()
                    await file_book.choose(saved)
                    opened_head = await file_book.open_bytes(raw, "#open-notebook-file")
                    await compare_saved(file_book, head, pins, opened_head)
                    assert file_book.app.counts["open_notebook_chunk"] > 1
                    await file_book.screenshot(screenshots, "file-opened-fresh-store")
                    copied = await file_book.prepare(opened_head)
                    await file_book.fallback(copied)
                    await file_book.app.page.keyboard.press("ControlOrMeta+A")
                    await file_book.app.page.keyboard.press("ControlOrMeta+C")
                    async with opened(browser, binary, root / "paste-target") as paste_book:
                        books.append(paste_book)
                        await paste_book.import_panel()
                        await paste_book.at("#notebook-paste").click()
                        await paste_book.app.page.keyboard.press("ControlOrMeta+V")
                        pasted = await paste_book.at("#notebook-paste").input_value()
                        clipboard = "verified native Chromium select-all/copy/paste"
                        if not pasted:
                            assert not require_clipboard, "Native Chromium clipboard unavailable; no text pasted"
                            clipboard = "NOT RUN: native clipboard pasted no text; full visible fallback filled instead"
                            await paste_book.at("#notebook-paste").fill(copied.decode())
                        else:
                            assert pasted.encode() == copied, "Native clipboard changed or truncated the full JSON"
                        pasted_head = await paste_book.open_bytes(copied, "#open-notebook-paste")
                        await compare_saved(paste_book, head, pins, pasted_head)
                        assert len({head["domain_id"], opened_head["domain_id"], pasted_head["domain_id"]}) == 3
                        await expect(paste_book.at("#answer-value")).not_to_have_value(DRAFT_ANSWER)
                        await expect(paste_book.at("#evidence-text")).to_have_value("")
                        await expect(paste_book.at("#ontology-text")).to_have_value("")
                        await paste_book.screenshot(screenshots, "pasted-fresh-store")
                        changed = await evidence.tool(
                            paste_book.gate.rpc,
                            "save_answer",
                            guarded(pasted_head, key="intent", value="Independent paste edit"),
                        )
                        assert changed["answers"] != opened_head["answers"]
                        assert (
                            await evidence.tool(
                                file_book.gate.rpc, "read_interview", {"domain_id": opened_head["domain_id"]}
                            )
                            == opened_head
                        )
                    await file_book.at("#close-notebook-file").click()
                # A restarted server and a new default-sandbox host must retain the imported ordinary view.
                async with evidence.server(binary, root / "file-target") as rpc:
                    gate = Gate(rpc)
                    async with smoke.mount(browser, gate) as app:
                        blocked_book = Book(app, gate)
                        books.append(blocked_book)
                        blocked = await blocked_download(blocked_book, opened_head)
                        assert gate.mode is None
                        assert gate.calls == app.counts + Counter(open_interview=1)
                        assert not await app.page.evaluate("window.hostMessages.length")
                assert len({book.app.resource_sha256 for book in books}) == 1
                return {
                    "host": "offline opaque-origin Chromium shared MCP Apps host (not Unified)",
                    "server_binary": str(binary),
                    "chromium": browser.version,
                    "resource": smoke.URI,
                    "resource_sha256": source.app.resource_sha256,
                    "download": {"events": 1, "bytes": len(raw), "sha256": sha256(raw).hexdigest()},
                    "blocked_download": blocked,
                    "clipboard": clipboard,
                    "app_initiated_calls": dict(sum((book.app.counts for book in books), Counter())),
                    "transfers": [transfer for book in books for transfer in book.gate.transfers],
                    "verified": [
                        "real anchor download saved, then native file input in a fresh temporary store",
                        "multiple export and import chunks with exact offsets and bytes",
                        "128 MiB upload cap rejects oversized begin without allocating the file",
                        "explicit saved answers, sample, mapping, graph, proposals, gaps and all pins/models",
                        "warning about private rejected content, drafts and model pinning",
                        "saved pending/rejected data travels; all unsaved drafts stay private",
                        "syntax and backend failed opens preserve view and drafts; editing/selecting clears failure",
                        "full readonly selected JSON fallback and paste opens another independent key",
                        "independent edits and server restart",
                        "stale export has no URL/text; no cross-notebook export reuse",
                        "default sandbox actually blocks clicked download; fallback remains usable",
                        "no host chat, browser network or provider calls",
                    ],
                }
            finally:
                await browser.close()


def test_decoded_chunk_tracks_bytes_not_base64_characters() -> None:
    raw = b"\xc3\xa9" * (CHUNK_BYTES // 2)
    result = {"chunk": base64.b64encode(raw).decode(), "next_offset": CHUNK_BYTES, "total_bytes": CHUNK_BYTES + 1}
    assert decoded_chunk(result, 0) == raw
    result = {"chunk": "YQ==", "next_offset": CHUNK_BYTES + 1, "total_bytes": CHUNK_BYTES + 1}
    assert decoded_chunk(result, CHUNK_BYTES, CHUNK_BYTES + 1) == b"a"


def test_decoded_chunk_rejects_bad_offsets_totals_and_bounds() -> None:
    import pytest

    valid = {"chunk": "YQ==", "next_offset": 1, "total_bytes": 2}
    for changed in ({"next_offset": 2}, {"total_bytes": MAX_BYTES + 1}, {"chunk": ""}, {"next_offset": True}):
        with pytest.raises(AssertionError):
            decoded_chunk({**valid, **changed}, 0)
    with pytest.raises(AssertionError, match="total changed"):
        decoded_chunk(valid, 0, 3)
    with pytest.raises(AssertionError):
        decoded_chunk({**valid, "chunk": base64.b64encode(b"a" * (CHUNK_BYTES + 1)).decode()}, 0)


def test_saved_state_uses_saved_semantics_not_new_private_key() -> None:
    before = {
        "answers": {"domain": DOMAIN},
        "sample": None,
        "mapping": None,
        "gaps": [],
        "proposals": [],
        "graph": {"nodes": [{"id": "old", "label": DOMAIN}], "edges": []},
        "domain_id": "old-private-key",
    }
    after = {
        **before,
        "domain_id": "new-private-key",
        "graph": {"nodes": [{"id": "new", "label": DOMAIN}], "edges": []},
    }
    assert saved_state(before) == saved_state(after)
    assert saved_state(before) != saved_state({**after, "answers": {"domain": OTHER}})


async def test_shared_host_download_sandbox(tmp_path: Path) -> None:
    """Harness-only Chromium regression, not installed product coverage."""
    text = json.dumps({"fixture": "x" * (CHUNK_BYTES + 1)})
    html = (
        f'<textarea id="copy" readonly>{text}</textarea><textarea id="paste"></textarea>'
        '<a id="save" download="fixture.json">Download fixture</a><script>'
        "document.querySelector('#save').href=URL.createObjectURL(new Blob(["
        "document.querySelector('#copy').value],{type:'application/json'}));</script>"
    )
    async with smoke.pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            for allow in (False, True):
                context = await browser.new_context(offline=True, service_workers="block")
                try:
                    page = await context.new_page()
                    downloads: list[Any] = []
                    page.on("download", lambda download, target=downloads: target.append(download))
                    mount_args = {"html": html, "opening": {}, "launchArgs": {}, "hostMessage": False}
                    if allow:
                        mount_args["allowDownloads"] = True
                    await page.evaluate(smoke.MOUNT, mount_args)
                    at = page.frame_locator("iframe").locator
                    assert await at("body").evaluate("() => self.origin") == "null"
                    await expect(page.locator("iframe")).to_have_attribute(
                        "sandbox", "allow-scripts allow-downloads" if allow else "allow-scripts"
                    )
                    if allow:
                        async with page.expect_download() as event:
                            await at("#save").click()
                        download = await event.value
                        destination = tmp_path / "fixture.json"
                        await download.save_as(destination)
                        assert destination.read_text() == text
                        assert len(downloads) == 1
                    else:
                        try:
                            async with page.expect_download(timeout=1500):
                                await at("#save").click()
                        except smoke.pw.TimeoutError:
                            pass
                        else:
                            raise AssertionError("Default sandbox allowed the fixture download")
                        assert not downloads
                    assert not await page.evaluate("window.hostMessages.length")
                    assert not await page.evaluate("window.bridgeErrors")
                finally:
                    await context.close()
        finally:
            await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--binary", required=True, help="Integrated installed MCP stdio executable, not a source launcher"
    )
    parser.add_argument(
        "--chromium", type=Path, help="Existing Chromium executable; otherwise use Playwright's install"
    )
    parser.add_argument("--screenshots", type=Path, metavar="DIR", help="Keep masked screenshots of synthetic data")
    parser.add_argument(
        "--require-keyboard-clipboard", action="store_true", help="Fail if native keyboard paste is unavailable"
    )
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary or not __debug__:
        parser.error("Run without -O and specify an installed --binary")
    try:
        result = asyncio.run(
            run(Path(binary).absolute(), args.chromium, args.screenshots, args.require_keyboard_clipboard)
        )
    except Exception:
        raise SystemExit(evidence.redact(traceback.format_exc())) from None
    print(evidence.redact(json.dumps(result, indent=2)))


if __name__ == "__main__":
    main()
