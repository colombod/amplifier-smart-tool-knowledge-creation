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
    return app.at('#play-network select[aria-label="Inspect a graph element"] option[value^="edge:"]').filter(
        has_text=re.compile(re.escape(label), re.I)
    )


async def inspect(app: smoke.App, item) -> str:
    identity = await item.get_attribute("value")
    assert identity
    await app.at('#play-network select[aria-label="Inspect a graph element"]').select_option(identity)
    await ck.text(app.at("#play-network [data-ontology-inspector]"), identity)
    return identity


async def selected(app: smoke.App, identity: str) -> None:
    await expect(app.at('#play-network select[aria-label="Inspect a graph element"]')).to_have_value(identity)
    await ck.text(app.at("#play-network [data-ontology-inspector]"), identity)
    await expect(app.at("#play-network details.whole-model")).not_to_have_attribute("open", "")


async def add_scratch(app: smoke.App) -> None:
    await app.at("#play-add").click()
    text = app.at("[data-scratch-json]").last
    await expect(text).to_be_focused()
    await expect(text).to_be_in_viewport(ratio=1)


async def scratch_error(app: smoke.App, text, message: str | re.Pattern) -> None:
    await expect(text).to_have_attribute("aria-invalid", "true")
    described = await text.get_attribute("aria-describedby")
    assert described
    error = app.at(f"#{described}")
    await ck.text(error, message, re.compile("edit this row", re.I))
    assert await text.evaluate("el => el.nextElementSibling.id") == described
    await expect(app.at("#play-network [data-ontology-inspector]")).to_have_count(0)


async def no_match(app: smoke.App) -> None:
    await expect(app.at("#play-count")).to_have_text("0 derived links")
    await expect(app.at("#play-network svg [data-edge-id]")).to_have_count(0)
    await expect(app.at("#play-network [data-ontology-inspector]")).to_have_count(0)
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
    await add_scratch(app)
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
        await scratch_error(app, app.at("[data-scratch-json]"), re.compile("precision", re.I))
        await scratch(app, fields)
        await scratch_errors_recovered(app)
    phrase = 'Shelf "A"\nlower row'
    await scratch(app, {**fields, "token": phrase})
    await app.at("#play-type").select_option("string")
    await app.at("#play-equals").fill(json.dumps(phrase))
    await expect(link).to_have_count(1)
    await app.at("#play-equals").fill(json.dumps(phrase.replace("\n", " ")))
    await no_match(app)
    await app.at("[data-remove-scratch]").click()


async def scratch_errors_recovered(app: smoke.App) -> None:
    await expect(app.at("[data-scratch-json]")).not_to_have_attribute("aria-invalid", "true")
    await expect(app.at("[data-scratch-json]")).not_to_have_attribute("aria-describedby", re.compile("."))
    await expect(app.at("[data-scratch-error]")).to_be_hidden()


async def draft(app: smoke.App) -> dict:
    return await app.at("#playground-panel").evaluate(
        """el => ({
          values:Object.fromEntries(['rule','field','type','equals','source-field','target-field','relation','template']
            .map(id=>[id,el.querySelector('#play-'+id).value])),
          rows:[...el.querySelectorAll('[data-scratch-json]')].map(t=>({id:t.id,value:t.value}))
        })"""
    )


async def source_drafts(app: smoke.App, extra: dict, identity: str) -> None:
    before_calls = dict(app.counts)
    notebook_draft = await draft(app)
    await app.at("#view-sketch").click()
    await app.at("#view-playground").click()
    assert await draft(app) == notebook_draft, "Graph navigation reset the local experiment"
    await selected(app, identity)
    await app.at("#play-source").select_option("demo")
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await expect(app.at("#play-rule")).to_have_value("usage")
    await expect(await records(app)).not_to_contain_text("Lilac")
    await literal(app, "event", "tool.requested", "episode", "tool", "local demo rule")
    await add_scratch(app)
    demo_row = {"episode": "Demo draft", "tool": "Demo tool", "event": "tool.requested"}
    await scratch(app, demo_row)
    demo_id = await inspect(app, edges(app, "local demo rule").filter(has_text="Demo draft"))
    demo_draft = await draft(app)
    for _ in range(2):
        await app.at("#play-source").select_option("notebook")
        assert await draft(app) == notebook_draft, "Demo edits replaced the notebook draft"
        await selected(app, identity)
        await ck.text(await records(app), "Lilac", "sample:1")
        await expect(await records(app)).not_to_contain_text("Demo draft")
        await app.at("#play-source").select_option("demo")
        assert await draft(app) == demo_draft, "Notebook edits replaced the demo draft"
        await selected(app, demo_id)
    await app.at("[data-scratch-json]").fill('{"episode":')
    invalid_demo = await draft(app)
    await app.at("#play-source").select_option("notebook")
    assert await draft(app) == notebook_draft
    await app.at("[data-scratch-json]").fill('{"crate":')
    invalid_notebook = await draft(app)
    await app.at("#play-source").select_option("demo")
    assert await draft(app) == invalid_demo, "An incomplete demo edit was lost"
    await scratch_error(app, app.at("[data-scratch-json]"), "flat JSON object")
    await scratch(app, demo_row)
    await app.at("#play-source").select_option("notebook")
    assert await draft(app) == invalid_notebook, "An incomplete notebook edit was lost"
    await scratch_error(app, app.at("[data-scratch-json]"), "flat JSON object")
    await scratch(app, extra)
    await selected(app, identity)
    assert dict(app.counts) == before_calls, "Local edits or navigation caused an app tool call"
    assert app.calls.empty()


async def leave_and_identity(book: ck.Book, head: dict) -> None:
    app = book.app
    before = await draft(app)
    await ck.expand(app.at("#private-panel"))
    await app.at("#leave").click()
    await expect(app.at("#leave-warning")).to_be_visible()
    await app.at("#stay").click()
    assert await draft(app) == before, "Keeping edits discarded the experiment"
    await app.at("#leave").click()
    await app.at("#discard-leave").click()
    await expect(app.at("#landing")).to_be_visible()
    await app.at("#resume-id").fill(head["domain_id"])
    assert await book.click("#resume-interview", "read_interview", {"domain_id": head["domain_id"]}) == head
    await app.at("#view-playground").click()
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await expect(app.at("#play-relation")).to_have_value("stored on")
    await app.at("#play-source").select_option("demo")
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await expect(app.at("#play-rule")).to_have_value("usage")
    await app.at("#play-source").select_option("notebook")
    # A rule-only edit is dirty, even with no scratch rows.
    await app.at("#play-relation").fill("Unsaved rule only")
    await ck.expand(app.at("#private-panel"))
    await app.at("#leave").click()
    await expect(app.at("#leave-warning")).to_be_visible()
    await app.at("#stay").click()
    await expect(app.at("#play-relation")).to_have_value("Unsaved rule only")
    await app.at("#play-relation").fill("stored on")
    # An inactive source's scratch rows alone must also guard leaving.
    await app.at("#play-source").select_option("demo")
    await add_scratch(app)
    await app.at("#play-source").select_option("notebook")
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await app.at("#leave").click()
    await expect(app.at("#leave-warning")).to_be_visible()
    await app.at("#discard-leave").click()
    other = await book.click("#create-interview", "create_interview", {})
    assert other["domain_id"] != head["domain_id"]
    await app.at("#view-playground").click()
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await expect(app.at("#play-relation")).to_have_value("has answer")
    await expect(await records(app)).not_to_contain_text(DOMAIN)
    await app.at("#play-source").select_option("demo")
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await expect(app.at("#play-rule")).to_have_value("usage")
    # Merely looking at both sources is not a dirty edit.
    await ck.expand(app.at("#private-panel"))
    await app.at("#leave").click()
    await expect(app.at("#landing")).to_be_visible()
    await expect(app.at("#leave-warning")).to_be_hidden()
    assert await host_read(book, "read_interview", {"domain_id": head["domain_id"]}) == head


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
    await add_scratch(app)
    data = json.loads(await app.at("[data-scratch-json]").input_value())
    assert data["event"] == "tool.started"
    await expect(usage).to_have_count(1)
    initial_id = await usage.get_attribute("value")
    assert initial_id
    await selected(app, initial_id)
    usage_id = await inspect(app, usage)
    await selected(app, usage_id)
    inspector = app.at("#play-network [data-ontology-inspector]")
    await ck.text(inspector, *WITNESSES, "tool.started")
    await expect(inspector).not_to_contain_text("demo:return", use_inner_text=True)
    search = app.at('#play-network input[aria-label="Search graph"]')
    await search.fill("File reader")
    await expect(usage).to_have_count(1)
    await search.press("Enter")
    await ck.text(inspector, 'node:["usage","lab","tool","string","File reader"]')
    await search.fill("used tool")
    await search.press("Enter")
    await selected(app, usage_id)
    await search.fill("")
    for name in ("Session 12", "File reader"):
        await expect(
            app.at('#play-network select[aria-label="Inspect a graph element"] option[value^="node:"]').filter(
                has_text=name
            )
        ).to_have_count(1)
    await ck.text(app.at("#play-network [data-neighborhood]"), "Session 12", "File reader", "used tool")
    size = "narrow-dark" if narrow else "desktop-light"
    images = await capture(app, directory, size + "-matched")
    # A fully identified start needs no request. The unmatched request must not explain this link.
    await scratch(app, {**data, "call_id": "other-start"})
    await expect(usage).to_have_count(1)
    await selected(app, usage_id)
    await ck.text(inspector, "demo:episode", "demo:class", "scratch:1")
    await expect(inspector).not_to_contain_text("demo:request", use_inner_text=True)
    await scratch(app, {**data, "scope": "elsewhere"})
    await no_match(app)
    await ck.text(app.at("#play-selection"), "used tool", "retracted", "no longer support", "No derived link remains")
    await scratch(app, data)
    await expect(usage).to_have_count(1)
    await scratch(app, {**data, "event": "tool.returned"})
    await no_match(app)
    await scratch(app, data)
    await expect(usage).to_have_count(1)
    await inspect(app, usage)
    text = app.at("[data-scratch-json]")
    for invalid, message in (
        ('{"event":', "flat JSON object"),
        ('{"event":"tool.started","event":"tool.returned"}', "unique field names"),
        ('{"event":{"nested":"tool.started"}}', "flat JSON scalar"),
        ("[]", "flat fields object"),
    ):
        await text.fill(invalid)
        await expect(text).to_be_focused()
        await scratch_error(app, text, message)
        await expect(usage).to_have_count(0)
        await ck.text(app.at("#play-selection"), "unavailable", "invalid")
    await scratch(app, data)
    await scratch_errors_recovered(app)
    await selected(app, usage_id)
    await app.at("[data-remove-scratch]").click()
    await expect(app.at("[data-scratch-json]")).to_have_count(0)
    await no_match(app)
    await expect(await records(app)).not_to_contain_text("scratch:1")
    await ck.text(app.at("#play-selection"), "retracted", "used tool", "No derived link remains")
    await expect(app.at("#play-add")).to_be_focused()
    images.update(await capture(app, directory, size + "-retracted"))

    await app.at("#play-rule").select_option("origin")
    core = edges(app, "Core kind at")
    await expect(core).to_have_count(1)
    original = await inspect(app, core)
    await add_scratch(app)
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
            assert await core.get_attribute("value") == original, "Replaced the known core version"
        await selected(app, original)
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
    await inspect(app, link)
    await ck.text(inspector, "demo:unclassified")
    await exact_literals(app)
    assert book.gate.expected is None
    assert not app.counts
    assert app.calls.empty()
    assert not (home / "interviews").exists(), "A local demo created a canonical notebook"
    return images


async def notebook(book: ck.Book, directory: Path | None) -> tuple[dict, dict]:
    app = book.app
    await app.at("#landing-playground").click()
    await add_scratch(app)
    await scratch(app, {"before": "Pre-notebook demo draft"})
    await literal(app, "before", "Pre-notebook demo draft", "before", "after", "pre-notebook rule")
    assert not app.counts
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
    await expect(book.at("[data-scratch-json]")).to_have_count(0)
    await book.at("#play-source").select_option("demo")
    await expect(book.at("[data-scratch-json]")).to_have_count(0)
    await expect(book.at("#play-rule")).to_have_value("usage")
    await expect(book.at("#play-relation")).to_have_value("requested")
    await book.at("#play-source").select_option("notebook")
    reasons = await records(app)
    await ck.text(reasons, DOMAIN, HINT["entity"], LINK["from"], LINK["to"])
    for absent in (PENDING, REJECTED, "Citrine", "demo:request", head["domain_id"]):
        await expect(reasons).not_to_contain_text(absent)
    await literal(app, "key", "domain", "key", "value", "names register")
    edge = edges(app, "names register")
    await expect(edge).to_have_count(1)
    forward_id = await inspect(app, edge)
    await ck.text(
        book.at("#play-network [data-ontology-inspector]"), "answer:domain:1", CITE["locator"], CITE["excerpt"]
    )
    assert await host_read(book, "read_interview", args) == head
    assert await host_read(book, "export_handoff", args) == handoff
    await book.at("#play-source-field").fill("value")
    await book.at("#play-target-field").fill("key")
    reverse_id = await inspect(app, edge)
    assert reverse_id != forward_id, "Reversing endpoints retained the forward edge identity"
    inspector = book.at("#play-network [data-ontology-inspector]")
    await ck.text(inspector, f"From: {DOMAIN}", "To: domain", "Direction: forward")
    await book.at("#play-source-field").fill("key")
    await book.at("#play-target-field").fill("value")
    assert await inspect(app, edge) == forward_id, "Restoring endpoints changed the original edge identity"

    await literal(app, "finish", "matte", "crate", "shelf", "shelf test")
    await add_scratch(app)
    extra = {"crate": "Lilac", "shelf": "South", "finish": "matte"}
    await scratch(app, extra)
    shelves = edges(app, "shelf test")
    await expect(shelves).to_have_count(1)
    scratch_id = await inspect(app, shelves)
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
    await selected(app, scratch_id)
    # Reading is explicit, unlike typing, and must not replace the scratch row or rule.
    assert await book.click("#play-refresh", "read_interview", args) == mapped
    await expect(shelves).to_have_count(2)
    assert json.loads(await book.at("[data-scratch-json]").input_value()) == extra
    await selected(app, scratch_id)
    await source_drafts(app, extra, scratch_id)
    reasons = await records(app)
    await ck.text(reasons, "sample:1", "sample:2", "Citrine", "Cobalt", DOMAIN)
    await book.at("[data-remove-scratch]").click()
    await expect(shelves).to_have_count(1)
    await ck.text(book.at("#play-selection"), "Lilac", "retracted", "Showing another result")
    sample_id = await inspect(app, shelves)
    assert sample_id != scratch_id
    await ck.text(book.at("#play-network [data-ontology-inspector]"), "sample:1")
    images = await capture(app, directory, "notebook-mapped")
    await book.at("#play-equals").fill("gloss")
    await expect(shelves).to_have_count(1)
    assert await inspect(app, shelves) != sample_id
    await ck.text(book.at("#play-network [data-ontology-inspector]"), "sample:2")
    await book.at("#play-equals").fill("unknown finish")
    await no_match(app)
    await book.at("#play-source").select_option("demo")
    await expect(await records(app)).not_to_contain_text("Citrine")
    await book.at("#play-source").select_option("notebook")
    await ck.text(await records(app), "sample:1", DOMAIN)
    await expect(book.at("#play-equals")).to_have_value("unknown finish")
    await expect(book.at("[data-scratch-json]")).to_have_count(0)
    assert mapped["checkpoints"] == [pin]
    assert await host_read(book, "read_interview", args) == mapped, "Local experiment changed the saved notebook"
    assert await host_read(book, "read_checkpoint", pin_args) == frozen, "Local experiment changed an earlier pin"
    assert (await host_read(book, "export_handoff", args))["handoff_note"] == handoff["handoff_note"]
    before_pin = await draft(app)
    await book.at("#checkpoint-name").fill("While local experiments are dirty")
    pinned = await book.save("#checkpoint-save", "save_checkpoint", mapped, name="While local experiments are dirty")
    assert await draft(app) == before_pin, "Pinning reset the draft rule"
    latest_pin = pinned["checkpoints"][-1]
    during = await host_read(book, "read_checkpoint", {**args, "checkpoint_id": latest_pin["id"]})
    assert during["snapshot"]["revision"] == mapped["revision"]
    assert {k: during["snapshot"][k] for k in ck.DOC} == {k: mapped[k] for k in ck.DOC}
    assert await host_read(book, "read_checkpoint", pin_args) == frozen
    assert await host_read(book, "read_interview", args) == pinned
    assert (await host_read(book, "export_handoff", args))["handoff_note"] == handoff["handoff_note"]
    await leave_and_identity(book, pinned)
    assert book.gate.expected is None
    assert app.calls.empty()
    return {
        "revisions": [head["revision"], mapped["revision"], pinned["revision"]],
        "app_calls": dict(app.counts),
        "per_source_drafts": "valid and invalid edits retained without crossing sources",
        "dirty_leave": "rule-only and inactive-source scratch drafts guarded; discard clears both",
        "notebook_identity": "demo-to-notebook, resume and another notebook start clean",
        "pin_readback": "early pin unchanged; pin with dirty drafts contains only saved evidence",
        "selection": "retained on rerender; explained when support is removed",
    }, images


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
