# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Exercise the packaged rule editor in an offline Chromium MCP Apps host, not Unified.

    uv run --offline --no-project scripts/playground_browser_smoke.py \
        --binary /path/to/installed/knowledge-creation-mcp --screenshots DIR

Optionally pass --chromium /path/to/chrome. All evidence is synthetic. The stdio
host allows only calls explicitly caused by a notebook action. The separate host
readbacks below are not calls made by the editor. No service or provider is used.
"""

from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import re
import shutil
import tempfile
import traceback

ck = (
    import_module(".checkpoint_browser_smoke", __package__)
    if __package__
    else import_module("checkpoint_browser_smoke")
)
smoke, expect = ck.smoke, ck.expect
DOMAIN = "Practice shelf register"
PENDING = "Pending amber route"
REJECTED = "Rejected willow route"
HINT = {"entity": "Spare bin", "type_hint": "ambiguous", "evidence": "The note names the bin but not its purpose."}
LINK = {"from": "Brass tag", "to": "Route card", "hint": "describes"}
CITE = {"kind": "file", "locator": "practice.txt#L1", "excerpt": "A practice register records shelf labels."}
SEED = {
    "proposals": [
        {"key": key, "value": value, "citations": [CITE]}
        for key, value in (
            ("domain", DOMAIN),
            ("stage2_notes", [HINT]),
            ("relationships", [LINK]),
            ("scope_in", [PENDING]),
            ("scope_out", [REJECTED]),
        )
    ],
    "gaps": [],
}
SAMPLE = "crate,shelf,finish\nCitrine,East,matte\nCobalt,West,gloss"
WITNESSES = ("demo:episode", "demo:class", "demo:request", "scratch:1")


def edges(app: smoke.App, label: str):
    return app.at(f'#play-network svg [data-edge-id][role=button][aria-label*="{label}" i]')


async def no_match(app: smoke.App) -> None:
    await expect(app.at("#play-count")).to_have_text("0 derived links")
    await expect(app.at("#play-network svg [data-edge-id]")).to_have_count(0)
    await ck.text(app.at("#play-network"), "No derived link")


async def records(app: smoke.App):
    reasons = app.at("#play-reasons")
    await ck.expand(reasons)
    return reasons


async def host_read(book: ck.Book, tool: str, args: dict) -> dict:
    assert tool in {"read_interview", "read_checkpoint", "export_handoff", "project_rule"}
    result = await book.gate.rpc.request("tools/call", {"name": tool, "arguments": args})
    assert not result.get("isError"), (tool, result["content"])
    return result["structuredContent"]


async def headless_parity(book: ck.Book) -> None:
    rpc = book.gate.rpc
    catalog = {t["name"]: t for t in (await rpc.request("tools/list", {}))["tools"]}
    tool = catalog["project_rule"]
    assert tool["_meta"]["ui"]["visibility"] == ["app"]
    assert tool["annotations"]["readOnlyHint"] is True
    assert tool["annotations"]["openWorldHint"] is False
    fields = {"event": "kind.declared", "kind": "practice kind", "version": "one", "native_event": False}
    args = {
        "rule": {"kind": "origin"},
        "records": [{"id": "r1", "label": "first", "layer": "scratch", "fields": fields}],
    }
    headless = await host_read(book, "project_rule", args)
    local = await book.at("body").evaluate(
        "(el, args) => el.ownerDocument.defaultView.playgroundEngine.project(args)", args
    )
    assert local == headless, "The installed headless and packaged browser projectors disagree"
    (edge,) = headless["edges"]
    assert (edge["label"], edge["sources"]) == ("Core kind at", ["r1"])


async def viewport(app: smoke.App, narrow: bool) -> None:
    width, height = (390, 844) if narrow else (1200, 860)
    theme = "dark" if narrow else "light"
    await app.page.set_viewport_size({"width": width, "height": height})
    await app.page.evaluate(
        "theme => document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',"
        "method:'ui/notifications/host-context-changed',params:{theme}}, '*')",
        theme,
    )
    await expect(app.at("html")).to_have_attribute("data-theme", theme)
    await expect(app.at("#play-source")).to_be_visible()
    dims = await app.at("html").evaluate("el => [innerWidth, el.scrollWidth]")
    assert dims[0] == width, dims
    assert dims[1] <= width + 1, (width, dims)


async def capture(app: smoke.App, directory: Path | None, name: str) -> dict:
    if directory is None:
        return {}
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"playground-{name}.png"
    # Anchor both sides of a retraction at the same visible heading and record the actual viewport.
    await app.at("#play-sentence").evaluate("el => el.scrollIntoView({block:'start'})")
    await expect(app.at("#play-count")).to_be_in_viewport(ratio=1)
    await expect(app.at("#play-network")).to_be_in_viewport()
    image = await app.page.screenshot(path=path, animations="disabled")
    return {str(path): sha256(image).hexdigest()}


async def scratch(app: smoke.App, fields: dict) -> None:
    await app.at("[data-scratch-json]").fill(json.dumps(fields, ensure_ascii=False))


async def literal(app: smoke.App, field: str, value: str, source: str, target: str, relation: str) -> None:
    await app.at("#play-rule").select_option("literal")
    await app.at("#play-type").select_option("string")
    for selector, text in (
        ("#play-field", field),
        ("#play-equals", value),
        ("#play-source-field", source),
        ("#play-target-field", target),
        ("#play-relation", relation),
    ):
        await app.at(selector).fill(text)
    await app.at("#play-relation").press("Tab")


async def exact_literals(app: smoke.App) -> None:
    await app.at("#play-add").click()
    fields = {"from": "Ledger", "to": "Shelf", "token": 0}
    await scratch(app, fields)
    await literal(app, "token", "0", "from", "to", "tested literal")
    await app.at("#play-type").select_option("number")
    link = edges(app, "tested literal")
    await expect(link).to_have_count(1)
    for token in ("1e-400", "1.0000000000000001"):
        await app.at("#play-equals").fill(token)
        await ck.text(app.at("#play-network"), re.compile("precision", re.I))
        await expect(link).to_have_count(0)
        await app.at("#play-equals").fill("0")
        await expect(link).to_have_count(1)
        await app.at("[data-scratch-json]").fill('{"token":' + token + ',"from":"Ledger","to":"Shelf"}')
        await ck.text(app.at("#play-network"), re.compile("precision", re.I))
        await expect(link).to_have_count(0)
        await scratch(app, fields)
    phrase = 'Shelf "A"\nlower row'
    await scratch(app, {**fields, "token": phrase})
    await app.at("#play-type").select_option("string")
    await app.at("#play-equals").fill(json.dumps(phrase))
    await expect(link).to_have_count(1)
    await app.at("#play-equals").fill(json.dumps(phrase.replace("\n", " ")))
    await no_match(app)
    await app.at("[data-remove-scratch]").click()


async def demo(book: ck.Book, home: Path, narrow: bool, directory: Path | None) -> dict:
    app = book.app
    await app.at("#landing-playground").click()
    await app.at("#play-source").select_option("demo")
    await viewport(app, narrow)
    await app.at("#play-rule").select_option("usage")
    usage = edges(app, "used tool")
    reason = await records(app)
    await ck.text(reason, "demo:request", "tool.requested", "tool.returned")
    await no_match(app)
    await ck.expand(app.at("#play-semantics"))
    await ck.text(app.at("#play-semantics"), re.compile("request", re.I), re.compile("success", re.I))
    await app.at("#play-add").click()
    data = json.loads(await app.at("[data-scratch-json]").input_value())
    assert data["event"] == "tool.started"
    await expect(usage).to_have_count(1)
    await usage.press("Enter")
    inspector = app.at("#play-network [data-ontology-inspector]")
    await ck.text(inspector, *WITNESSES, "tool.started")
    await expect(inspector).not_to_contain_text("demo:return", use_inner_text=True)
    for name in ("Session 12", "File reader"):
        await expect(app.at(f'#play-network svg [data-node-id][aria-label*="{name}"]')).to_have_count(1)
    size = "narrow-dark" if narrow else "desktop-light"
    images = await capture(app, directory, size + "-matched")
    # A fully identified start needs no request. The unmatched request must not explain this link.
    await scratch(app, {**data, "call_id": "other-start"})
    await expect(usage).to_have_count(1)
    await usage.press("Enter")
    await ck.text(inspector, "demo:episode", "demo:class", "scratch:1")
    await expect(inspector).not_to_contain_text("demo:request", use_inner_text=True)
    await scratch(app, {**data, "scope": "elsewhere"})
    await no_match(app)
    await scratch(app, data)
    await expect(usage).to_have_count(1)
    await scratch(app, {**data, "event": "tool.returned"})
    await no_match(app)
    await scratch(app, data)
    await expect(usage).to_have_count(1)
    await app.at("[data-remove-scratch]").click()
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await no_match(app)
    await expect(await records(app)).not_to_contain_text("scratch:1")
    images.update(await capture(app, directory, size + "-retracted"))

    await app.at("#play-rule").select_option("origin")
    core = edges(app, "Core kind at")
    await expect(core).to_have_count(1)
    original = await core.get_attribute("data-edge-id")
    await app.at("#play-add").click()
    declared = {"event": "kind.declared", "kind": "shelf.checked", "version": "v-local"}
    for native_event, count, why in (
        (False, 2, "Matched"),
        (True, 1, "translation"),
        (None, 1, "unclassified"),
        (False, 2, "Matched"),
    ):
        await scratch(app, {**declared, "native_event": native_event})
        await expect(core).to_have_count(count)
        row = (await records(app)).locator(".review-item").filter(has_text="shelf.checked")
        await ck.text(row, re.compile(why, re.I))
        if count == 1:
            assert await core.get_attribute("data-edge-id") == original, "Replaced the known core version"
    await app.at("[data-remove-scratch]").click()
    await expect(core).to_have_count(1)
    # A string that looks like a Boolean is not a native-event declaration with a Boolean value.
    await literal(app, "native_event", "false", "kind", "version", "demo literal")
    await no_match(app)
    await app.at("#play-type").select_option("boolean")
    await expect(edges(app, "demo literal")).to_have_count(1)
    await app.at("#play-type").select_option("null")
    await expect(app.at("#play-equals")).to_be_disabled()
    link = edges(app, "demo literal")
    await expect(link).to_have_count(1)
    await link.press("Enter")
    await ck.text(inspector, "demo:unclassified")
    await exact_literals(app)
    assert book.gate.expected is None
    assert not app.counts
    assert app.calls.empty()
    assert not (home / "interviews").exists(), "A local demo created a canonical notebook"
    return images


async def notebook(book: ck.Book, directory: Path | None) -> tuple[dict, dict]:
    app = book.app
    head = await book.click("#create-interview", "create_interview", {})
    head = await book.save("#save-seed", "save_seed", head, seed=SEED)
    for key in ("domain", "stage2_notes", "relationships"):
        head = await ck.accept(book, head, key)
    rejected = next(p for p in head["proposals"] if p["key"] == "scope_out")
    card = '[data-proposal-key="scope_out"]'
    head = await book.save(
        card + " [data-reject]", "save_decision", head, proposal_id=rejected["id"], decision="reject"
    )
    await expect(book.at(card)).to_have_attribute("data-status", "rejected")
    assert head["answers"] == {"domain": DOMAIN, "stage2_notes": [HINT], "relationships": [LINK]}
    assert {p["key"]: p["status"] for p in head["proposals"]}["scope_in"] == "pending"
    await book.at("#sample-format").select_option("csv")
    await book.at("#sample-text").fill(SAMPLE)
    head = await book.save("#save-sample", "save_sample", head, text=SAMPLE, format="csv")
    await book.at("#checkpoint-name").fill("Before mapping")
    head = await book.save("#checkpoint-save", "save_checkpoint", head, name="Before mapping")
    (pin,) = head["checkpoints"]
    args = {"domain_id": head["domain_id"]}
    pin_args = {**args, "checkpoint_id": pin["id"]}
    frozen = await host_read(book, "read_checkpoint", pin_args)
    handoff = await host_read(book, "export_handoff", args)
    assert set(handoff["handoff_note"]) == smoke.HANDOFF.keys()
    await book.at("#view-playground").click()
    await expect(book.at("#play-source")).to_have_value("notebook")
    reasons = await records(app)
    await ck.text(reasons, DOMAIN, HINT["entity"], LINK["from"], LINK["to"])
    for absent in (PENDING, REJECTED, "Citrine", "demo:request", head["domain_id"]):
        await expect(reasons).not_to_contain_text(absent)
    await literal(app, "key", "domain", "key", "value", "names register")
    edge = edges(app, "names register")
    await expect(edge).to_have_count(1)
    await edge.press("Enter")
    await ck.text(
        book.at("#play-network [data-ontology-inspector]"), "answer:domain:1", CITE["locator"], CITE["excerpt"]
    )
    assert await host_read(book, "read_interview", args) == head
    assert await host_read(book, "export_handoff", args) == handoff

    await literal(app, "finish", "matte", "crate", "shelf", "shelf test")
    await book.at("#play-add").click()
    extra = {"crate": "Lilac", "shelf": "South", "finish": "matte"}
    await scratch(app, extra)
    shelves = edges(app, "shelf test")
    await expect(shelves).to_have_count(1)
    # A genuine saved revision must refresh observed evidence without resetting the local experiment.
    await book.at("#mapping-source").select_option("crate")
    await book.at("#mapping-target").select_option("shelf")
    await book.at("#mapping-label").fill("stored on")
    mapped = await book.save("#save-mapping", "save_mapping", head, source="crate", target="shelf", label="stored on")
    assert mapped["revision"] == head["revision"] + 1
    await ck.text(book.at("#play-basis"), re.compile(rf"\brevision {mapped['revision']}\b", re.I), "stored on")
    await expect(book.at("#play-rule")).to_have_value("literal")
    assert json.loads(await book.at("[data-scratch-json]").input_value()) == extra
    await expect(shelves).to_have_count(2)
    # Reading is explicit, unlike typing, and must not replace the scratch row or rule.
    assert await book.click("#play-refresh", "read_interview", args) == mapped
    await expect(shelves).to_have_count(2)
    assert json.loads(await book.at("[data-scratch-json]").input_value()) == extra
    reasons = await records(app)
    await ck.text(reasons, "sample:1", "sample:2", "Citrine", "Cobalt", DOMAIN)
    await book.at("[data-remove-scratch]").click()
    await expect(shelves).to_have_count(1)
    await shelves.press("Enter")
    await ck.text(book.at("#play-network [data-ontology-inspector]"), "sample:1")
    images = await capture(app, directory, "notebook-mapped")
    await book.at("#play-equals").fill("gloss")
    await expect(shelves).to_have_count(1)
    await shelves.press("Enter")
    await ck.text(book.at("#play-network [data-ontology-inspector]"), "sample:2")
    await book.at("#play-equals").fill("unknown finish")
    await no_match(app)
    await book.at("#play-source").select_option("demo")
    await expect(await records(app)).not_to_contain_text("Citrine")
    await book.at("#play-source").select_option("notebook")
    await ck.text(await records(app), "sample:1", DOMAIN)
    assert mapped["checkpoints"] == [pin]
    assert await host_read(book, "read_interview", args) == mapped, "Local experiment changed the saved notebook"
    assert await host_read(book, "read_checkpoint", pin_args) == frozen, "Local experiment changed an earlier pin"
    assert (await host_read(book, "export_handoff", args))["handoff_note"] == handoff["handoff_note"]
    return {"revisions": [head["revision"], mapped["revision"]], "app_calls": dict(app.counts)}, images


async def run(binary: Path, chromium: Path | None, directory: Path | None) -> dict:
    async with smoke.pw.async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=chromium)
        try:
            images: dict[str, str] = {}
            resources: set[str] = set()
            with tempfile.TemporaryDirectory(prefix="knowledge-playground-") as tmp:
                home = Path(tmp)
                for narrow in (False, True):
                    async with ck.opened(browser, binary, home) as book:
                        images.update(await demo(book, home, narrow, directory))
                        resources.add(book.app.resource_sha256)
                        if not narrow:
                            await headless_parity(book)
                async with ck.opened(browser, binary, home, SEED) as book:
                    checks, mapped_image = await notebook(book, directory)
                    images.update(mapped_image)
                    resources.add(book.app.resource_sha256)
            assert len(resources) == 1
            return {
                "host": "offline Chromium MCP Apps test host (not Unified)",
                "chromium": browser.version,
                "server_binary": str(binary),
                "resource": smoke.URI,
                "resource_sha256": resources.pop(),
                "viewports": ["1200x860 light", "390x844 dark"],
                "notebook": checks,
                "headless_parity": "project_rule",
                "calls_from_local_edits": 0,
                "screenshot_sha256": images,
            }
        finally:
            await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", default="knowledge-creation-mcp", help="Installed MCP stdio executable")
    parser.add_argument("--chromium", type=Path, help="Use an existing Chromium executable")
    parser.add_argument("--screenshots", type=Path, metavar="DIR", help="Save synthetic rendered networks and SHA-256s")
    opts = parser.parse_args()
    binary = shutil.which(opts.binary)
    if not binary or not __debug__:
        parser.error("Run without -O and specify an installed --binary")
    try:
        result = asyncio.run(run(Path(binary).absolute(), opts.chromium, opts.screenshots))
    except Exception:
        raise SystemExit(re.sub(r"(?i)[0-9a-f]{32}", "[private id]", traceback.format_exc())) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
