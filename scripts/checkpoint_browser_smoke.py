# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Exercise live evidence, immutable checkpoints, comparisons and an independent fork.

    uv run --no-project scripts/checkpoint_browser_smoke.py --binary /path/to/installed/knowledge-creation-mcp

Optional: --chromium /path/to/chrome --screenshots DIR. Uses the installed MCP App
resource in an offline Chromium test host, not Unified. All notebook contents are
synthetic. Never inspect a source, call a provider, or publish a notebook.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from importlib import import_module
import json
from pathlib import Path
import re
import shutil
import tempfile
import traceback

smoke = import_module(".browser_smoke", __package__) if __package__ else import_module("browser_smoke")
ontology = (
    import_module(".ontology_browser_smoke", __package__) if __package__ else import_module("ontology_browser_smoke")
)
expect = smoke.expect
DOMAIN = "Practice packing plans"
ACTIVITY = "Proposed crate count"
UNKNOWN = "Chalk ring"
PENDING = "Prepare the unissued route card"
GAP = "No record says whether the planned count took place."
CITE = {"kind": "file", "locator": "practice-plans.md#L2", "excerpt": "A proposed crate count is still only a plan."}
HINTS = [
    {"entity": ACTIVITY, "type_hint": "temporal", "evidence": "The practice plan describes a possible count."},
    {"entity": UNKNOWN, "type_hint": "ambiguous", "evidence": "The notes do not explain the mark."},
]
SEED = {
    "proposals": [
        {"key": "domain", "value": DOMAIN, "citations": [CITE]},
        {"key": "stage2_notes", "value": HINTS, "citations": [CITE]},
        {"key": "principles", "value": [PENDING], "citations": [CITE]},
    ],
    "gaps": [GAP],
}
EARLY_ANSWERS = {"domain": DOMAIN, "stage2_notes": HINTS, "intent": ""}
LATER = "Scarlet ledger recorded after the second pin"
FORK_ONLY = "Blue sleeve recorded in the independent notebook"
DRAFT = "Unsubmitted silver worksheet"
DOC = ("answers", "sample", "mapping", "proposals", "gaps", "question", "graph")


def artifact(edition: int) -> str:
    data = ontology.field_notes()
    model = data["unified_model"]
    model["nodes"].append({"id": "smudge", "name": "Unidentified smudge", "sst_type": "?"})
    if edition > 1:
        model["nodes"] = [n for n in model["nodes"] if n["id"] != "reserve"]
        model["edges"] = [e for e in model["edges"] if e["id"] != "marked"]
        model["nodes"].append({"id": "rack", "name": "Practice rack", "sst_type": "t"})
        model["edges"].append(
            {"id": "rack-link", "from": "rack", "to": "tin", "edge_type": "ST2", "semantic_label": "holds"}
        )
        tin = next(n for n in model["nodes"] if n["id"] == "tin")
        tin["grounding"]["sources"][0]["quote"] = {
            2: "The second log counts two tins.",
            3: "The third log records a tin lid.",
        }[edition]
        packing = next(e for e in model["edges"] if e["id"] == "packing")
        packing["grounding"]["sources"][0]["quote"] = "The second log cites a tin for packing."
        next(e for e in model["edges"] if e["id"] == "sequence")["direction"] = "reverse"
    return json.dumps(data, indent=2)


class Gate:
    """Allow one tools/call per explicit action, matching real wire arguments before forwarding."""

    def __init__(self, rpc: smoke.Stdio, seed: dict | None):
        self.rpc = rpc
        self.expected: tuple[str, dict] | None = ("open_interview", {"seed": seed} if seed is not None else {})
        self.calls: Counter[str] = Counter()

    async def send(self, message: dict) -> None:
        await self.rpc.send(message)

    async def request(self, method: str, params: dict, timeout: int = 10) -> dict:
        if method == "tools/call":
            name = params["name"]
            if name in {"inspect_source", "reason_evidence"} or (name, params["arguments"]) != self.expected:
                raise AssertionError(f"Unexpected stdio tool or arguments: {name}")
            self.expected = None
            self.calls[name] += 1
        return await self.rpc.request(method, params, timeout)


class Book:
    def __init__(self, app: smoke.App, gate: Gate):
        self.app, self.gate, self.at = app, gate, app.at

    async def click(self, selector: str, name: str, args: dict) -> dict:
        assert self.gate.expected is None
        self.gate.expected = (name, args)
        result = await self.app.click(selector, name)
        assert self.gate.expected is None
        return result

    async def save(self, selector: str, tool: str, head: dict, **fields) -> dict:
        return await self.click(selector, tool, {**revision_args(head), **fields})

    async def resume(self, head: dict) -> None:
        await self.at("#resume-id").fill(head["domain_id"])
        restored = await self.click("#resume-interview", "read_interview", {"domain_id": head["domain_id"]})
        assert restored == head, "Reopening changed the stored notebook"
        await expect(self.at("#notebook-title")).to_contain_text(DOMAIN)

    async def export(self, head: dict, answers: dict) -> dict:
        assert head["answers"] == answers
        out = await self.click("#export-handoff", "export_handoff", {"domain_id": head["domain_id"]})
        expected = {k: answers.get(k, "" if isinstance(v, str) else []) for k, v in smoke.HANDOFF.items()}
        assert out["handoff_note"] == expected, "Export changed the canonical eight-field handoff"
        control = self.at("#handoff-json")
        await expect(control).to_have_value(re.compile(r"\S"))
        assert json.loads(await control.input_value()) == expected
        return expected


@asynccontextmanager
async def opened(browser: smoke.pw.Browser, binary: Path, home: Path, seed: dict | None = None) -> AsyncGenerator[Book]:
    async with smoke.server(binary, home) as rpc:
        gate = Gate(rpc, seed)
        async with smoke.mount(browser, gate, seed=seed) as app:
            yield Book(app, gate)
            assert gate.calls == app.counts + Counter(open_interview=1)
            assert not await app.page.evaluate("window.hostMessages.length"), "Unexpected host message"


def revision_args(head: dict) -> dict:
    return {"domain_id": head["domain_id"], "expected_revision": head["revision"]}


def node(view: dict, label: str) -> dict:
    return next(n for n in view["graph"]["nodes"] if n["label"] == label)


def graph_item(book: Book, item: dict, graph: str = "#graph"):
    kind = "edge" if "from" in item else "node"
    return book.at(f'{graph} svg [data-{kind}-id="{item["id"]}"]')


async def text(control, *terms: str | re.Pattern) -> None:
    await expect(control).to_be_visible()
    for term in terms:
        await expect(control).to_contain_text(term, use_inner_text=True)


async def expand(panel) -> None:
    if not await panel.evaluate("el => el.open"):
        await panel.locator(":scope > summary").click()


async def accept(book: Book, head: dict, key: str) -> dict:
    proposal = next(p for p in head["proposals"] if p["key"] == key)
    card = f'[data-proposal-key="{key}"]'
    await expect(book.at(card)).to_have_attribute("data-status", "pending")
    out = await book.save(card + " [data-accept]", "save_decision", head, proposal_id=proposal["id"], decision="accept")
    await expect(book.at(card)).to_have_attribute("data-status", "accepted")
    return out


async def setup_graph(book: Book) -> dict:
    await text(book.at("#seed-preview"), PENDING)
    created = await book.click("#create-interview", "create_interview", {})
    queued = await book.save("#save-seed", "save_seed", created, seed=SEED)
    assert queued["answers"] == {}
    assert queued["graph"] == created["graph"] == {"nodes": [], "edges": []}
    await expect(book.at("#graph svg [data-node-id]")).to_have_count(0)
    head = await accept(book, queued, "domain")
    head = await accept(book, head, "stage2_notes")
    await expand(book.at("#working-atlas"))
    for title, hint in ((ACTIVITY, "temporal"), (UNKNOWN, "ambiguous")):
        item = node(head, title)
        assert item["kind"] == "entity-hint"
        group = graph_item(book, item)
        await expect(group).to_have_attribute("data-type-hint", hint)
        await group.press("Enter")
        await text(book.at("#provenance"), title, hint, CITE["locator"], CITE["excerpt"])
    await text(book.at("#graph-help"), re.compile("not proof.*ran|not.*execution", re.I))
    await expect(book.app.ui.get_by_role("button", name=re.compile(re.escape(PENDING)))).to_have_count(0)
    assert head["question"]["key"] == "intent"
    await book.at("#answer-value").fill("")
    head = await book.save("#save-answer", "save_answer", head, key="intent", value="")
    assert head["answers"] == EARLY_ANSWERS
    await book.at("#sample-format").select_option("csv")
    await book.at("#sample-text").fill(smoke.SAMPLE)
    head = await book.save("#save-sample", "save_sample", head, text=smoke.SAMPLE, format="csv")
    assert not head["graph"]["edges"]
    await book.at("#mapping-source").select_option("crate")
    await book.at("#mapping-target").select_option("aisle")
    await book.at("#mapping-label").fill("shelved at")
    head = await book.save("#save-mapping", "save_mapping", head, source="crate", target="aisle", label="shelved at")
    edge = next(e for e in head["graph"]["edges"] if e["from"] == node(head, "Citrine-01")["id"])
    link = graph_item(book, edge)
    await expect(link.locator(".edge-line")).to_have_attribute("marker-end", re.compile(r"url\("))
    await link.press("Enter")
    await text(book.at("#provenance"), "Citrine-01", "crate", "aisle", "East", re.compile(r"row\s*1", re.I))
    return head


async def preview(book: Book, edition: int) -> dict:
    await book.at("#view-ontology").click()
    await expand(book.at("#ontology-import"))
    source = artifact(edition)
    await book.at("#ontology-text").fill(source)
    # Editing invalidates the old preview. Unsubmitted text is never eligible for a pin.
    await expect(book.at("#checkpoint-model")).to_be_disabled()
    out = await book.click("#preview-ontology", "preview_ontology", {"text": source})
    assert out["example"] is False
    await book.at("#ontology-output").get_by_role("combobox", name="Inspect a graph element").select_option("tin")
    await text(book.at("#ontology-output [data-ontology-inspector]"), "Seed tin")
    await expect(book.at("#checkpoint-model")).to_be_enabled()
    await book.at("#view-sketch").click()
    return out


async def pin(book: Book, head: dict, name: str, edition: int | None) -> tuple[dict, dict]:
    await book.at("#checkpoint-name").fill(name)
    await expect(book.at("#checkpoint-save")).to_be_disabled()
    await book.at("#checkpoint-model").select_option("include" if edition else "exclude")
    model = {"model": {"text": artifact(edition)}} if edition else {}
    out = await book.save("#checkpoint-save", "save_checkpoint", head, name=name, **model)
    saved = out["checkpoints"][-1]
    assert (saved["name"], saved["revision"], saved["has_model"]) == (name, head["revision"], bool(edition))
    assert datetime.fromisoformat(saved["captured_at"]).utcoffset() == timedelta(0)
    assert all(out[k] == head[k] for k in DOC)
    await text(book.at("#checkpoint-status"), name)
    return out, saved


async def review(book: Book, head: dict, pin: dict, past: dict, model: dict | None) -> dict:
    out = await book.click(
        f'[data-checkpoint-id="{pin["id"]}"]',
        "read_checkpoint",
        {"domain_id": head["domain_id"], "checkpoint_id": pin["id"]},
    )
    assert out["checkpoint"] == pin
    assert out["snapshot"] == {k: past[k] for k in (*DOC, "diff", "revision")}
    assert out["model"] == model
    instant = re.sub(r"(Z|\+00:00)$", " UTC", pin["captured_at"].replace("T", " "))
    await text(
        book.at("#checkpoint-review"),
        re.compile("read-only", re.I),
        re.compile(rf"\brevision {pin['revision']}\b", re.I),
        instant,
    )
    await expect(book.at("#checkpoint-review-heading")).to_have_text(pin["name"])
    for selector in (
        "#save-answer",
        "#save-sample",
        "#save-mapping",
        "#save-seed",
        "#export-handoff",
        "#checkpoint-save",
    ):
        await expect(book.at(selector)).to_be_hidden()
    return out


async def remap(book: Book, head: dict) -> dict:
    await expand(book.at("#working-atlas"))
    selected = graph_item(book, node(head, "East"))
    await selected.press("Enter")
    await expect(selected).to_have_attribute("aria-pressed", "true")
    graph = book.at("#graph")
    view = graph.locator("[data-graph-viewport]")
    await graph.locator('[data-graph-action="zoom-in"]').click()
    assert float(await view.get_attribute("data-zoom")) > 1
    await view.evaluate("v => v.scrollTo(16, 16)")
    camera = "v => [v.dataset.zoom, v.scrollLeft, v.scrollTop]"
    before = await view.evaluate(camera)
    # Measure actual rendered shape centers in SVG user space, independent of CSS zoom/scroll.
    geometry = """els => Object.fromEntries(els.map(el => {
      const shape=el.querySelector('.node-box'), b=shape.getBBox();
      const p=new DOMPoint(b.x+b.width/2,b.y+b.height/2).matrixTransform(shape.getScreenCTM())
        .matrixTransform(el.ownerSVGElement.getScreenCTM().inverse());
      return [el.dataset.nodeId,[Math.round(p.x*10),Math.round(p.y*10)]];
    }))"""
    nodes = graph.locator("svg [data-node-id]")
    old = await nodes.evaluate_all(geometry)
    await book.at("#mapping-target").select_option("bin")
    out = await book.save("#save-mapping", "save_mapping", head, source="crate", target="bin", label="shelved at")
    await text(book.at("#provenance"), "East", "bin", re.compile(r"row\s*1", re.I))
    await expect(selected).to_have_attribute("aria-pressed", "true")
    assert await view.evaluate(camera) == before, "Remap reset the graph viewport"
    new = await nodes.evaluate_all(geometry)
    assert set(new) == {n["id"] for n in out["graph"]["nodes"]}
    assert all(old[k] == new[k] for k in old.keys() & new.keys()), "Surviving nodes moved after remapping"
    for group, label in (("added", "Blue"), ("removed", "West"), ("changed", "East")):
        record = next(i for i in out["diff"][group] if i["label"] == label)
        control = graph_item(book, record)
        if group == "removed":
            await expect(control).to_have_count(0)
        else:
            await expect(control).to_have_attribute("data-change", group)
        await text(book.at("#diff"), group.capitalize(), label)
    return out


async def inspect_pin(book: Book, head: dict, read: dict) -> None:
    snapshot = read["snapshot"]
    args = {"domain_id": head["domain_id"], "checkpoint_id": read["checkpoint"]["id"]}
    material = book.at("#checkpoint-material")
    for panel in await material.locator("details").all():
        await expand(panel)
    await text(
        material, DOMAIN, ACTIVITY, UNKNOWN, GAP, PENDING, "pending", "accepted", CITE["excerpt"], "aisle", smoke.SAMPLE
    )
    await expect(material).not_to_contain_text(LATER, use_inner_text=True)
    await expect(material).not_to_contain_text(DRAFT, use_inner_text=True)
    counts = await book.click("#checkpoint-reflect", "reflect_checkpoint", args)
    reflection = counts["reflection"]
    assert reflection == read["reflection"]
    assert reflection["counts"]["pending"] == 1
    assert reflection["counts"]["accepted"] == 2
    assert "scope_in" in reflection["unanswered"]
    assert "intent" in reflection["explicit_gaps"]
    await text(book.at("#checkpoint-reflection"), "1 pending", "2 accepted", "Unanswered", "Explicit gaps", "Limits")
    domain = node(snapshot, DOMAIN)
    await graph_item(book, domain, "#checkpoint-graph").click()
    await text(book.at("#checkpoint-evidence"), DOMAIN, CITE["locator"], CITE["excerpt"])
    east = node(snapshot, "East")
    edge = next(e for e in snapshot["graph"]["edges"] if e["to"] == east["id"])
    await graph_item(book, edge, "#checkpoint-graph").press("Enter")
    await text(book.at("#checkpoint-evidence"), "aisle", "crate", "Citrine-01", "East", re.compile(r"row\s*1", re.I))
    item = await book.click("#checkpoint-reflect", "reflect_checkpoint", {**args, "item_id": edge["id"]})
    assert item["reflection"]["items"] == [{"layer": "working", "kind": "edge", "item": edge}]
    assert LATER not in json.dumps(item)
    await text(book.at("#checkpoint-reflection"), "Citrine-01", "aisle")
    await book.at("#checkpoint-show-model").click()
    model = book.at("#checkpoint-model-output")
    await expand(model.locator(".whole-model"))
    await model.locator('[data-node-id="smudge"]').click()
    await text(model.locator("[data-ontology-inspector]"), "Unknown", "not supplied")
    await model.locator('[data-node-id="tin"]').click()
    quote = next(n for n in read["model"]["nodes"] if n["id"] == "tin")["grounding"]["sources"][0]["quote"]
    await text(model.locator("[data-ontology-inspector]"), quote)
    detail = await book.click("#checkpoint-reflect", "reflect_checkpoint", {**args, "item_id": "tin"})
    assert detail["reflection"]["items"][0]["item"]["id"] == "tin"
    await text(book.at("#checkpoint-reflection"), quote)


async def compare(book: Book, head: dict, pin: dict, target: dict | None, edition: int | None) -> dict:
    await book.at("#checkpoint-target").select_option(target["id"] if target else "live")
    choice = book.at("#checkpoint-compare-model")
    fields = {}
    if target:
        fields["other_checkpoint_id"] = target["id"]
        await expect(choice).to_be_hidden()
    elif edition:
        await choice.check()
        fields["model"] = {"text": artifact(edition)}
    else:
        await expect(choice).not_to_be_checked()
    result = await book.save("#checkpoint-compare", "compare_checkpoint", head, checkpoint_id=pin["id"], **fields)
    assert result["checkpoint"] == pin
    assert result["target_checkpoint"] == target
    assert result["current_revision"] == head["revision"]
    diff = book.at("#checkpoint-diff")
    await text(
        diff, target["name"] if target else f"live revision {head['revision']}", "Working graph", "SST model changes"
    )
    for group, label in (("added", "Blue"), ("removed", "West"), ("changed", "East")):
        assert label in {i["label"] for i in result["diff"][group]}
        await text(diff, label)
    return result


async def sst_changes(book: Book, result: dict, before: dict, after: dict) -> None:
    model = result["model_comparison"]
    assert model["status"] == "compared"
    diff = book.at("#checkpoint-diff")
    for kind, added, removed, changed in (
        ("nodes", "rack", "reserve", {"tin": ["grounding"]}),
        ("edges", "rack-link", "marked", {"packing": ["grounding"], "sequence": ["direction"]}),
    ):
        rows = model[kind]
        assert [r["id"] for r in rows["added"]] == [added]
        assert [r["id"] for r in rows["removed"]] == [removed]
        assert {r["id"]: r["fields"] for r in rows["changed"]} == changed
        for row in rows["changed"]:
            for source, version in ((before, "before"), (after, "after")):
                assert row[version] == next(i for i in source[kind] if i["id"] == row["id"])
            await text(diff, f"({row['id']})")
    row = diff.get_by_role("listitem").filter(has_text="Seed tin (tin)")
    await row.get_by_text("Before and after", exact=True).click()
    for model in (before, after):
        tin = next(n for n in model["nodes"] if n["id"] == "tin")
        await text(row, tin["grounding"]["sources"][0]["quote"])


async def run(binary: Path, chromium: Path | None, screenshots: Path | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="knowledge-checkpoint-smoke-") as folder:
        home = Path(folder)
        async with smoke.pw.async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=chromium)
            try:
                async with opened(browser, binary, home, SEED) as first:
                    early = await setup_graph(first)
                    original_export = await first.export(early, EARLY_ANSWERS)
                    a = await preview(first, 1)
                    await first.at("#answer-value").fill(DRAFT)
                    after_a, pin_a = await pin(first, early, "First mapping", 1)
                    plain_head, plain = await pin(first, after_a, "Working graph only", None)
                    await review(first, plain_head, plain, after_a, None)
                    await expect(first.at("#checkpoint-show-model")).to_be_hidden()
                    await text(first.at("#checkpoint-review"), "No SST model was included")
                    await first.at("#checkpoint-back").click()
                    await expect(first.at("#answer-value")).to_have_value(DRAFT)
                    remapped = await remap(first, plain_head)
                    b = await preview(first, 2)
                    after_b, pin_b = await pin(first, remapped, "Second mapping", 2)
                    assert await first.export(after_b, EARLY_ANSWERS) == original_export
                    await first.at("#answer-value").fill(LATER)
                    live = await first.save("#save-answer", "save_answer", after_b, key="scope_in", value=[LATER])
                    live = await accept(first, live, "principles")
                    live_answers = {**EARLY_ANSWERS, "scope_in": [LATER], "principles": [PENDING]}
                    live_export = await first.export(live, live_answers)
                async with opened(browser, binary, home) as second:
                    await second.resume(live)
                    c = await preview(second, 3)
                    await second.at("#answer-value").fill(DRAFT)
                    old = await review(second, live, pin_a, early, a)
                    await inspect_pin(second, live, old)
                    await second.app.screenshot(screenshots, "checkpoint-pinned-evidence")
                    bare = await compare(second, live, pin_a, None, None)
                    assert bare["model_comparison"]["status"] == "not_comparable"
                    await text(second.at("#checkpoint-diff"), "not comparable")
                    pair = await compare(second, live, pin_a, pin_b, None)
                    assert pair["changed_fields"] == ["mapping"]
                    assert pair["diff"] == remapped["diff"]
                    change = next(row for row in pair["working_changes"] if row["after"]["label"] == "East")
                    assert [change[v]["sources"][0]["column"] for v in ("before", "after")] == ["aisle", "bin"]
                    await sst_changes(second, pair, a, b)
                    current = await compare(second, live, pin_a, None, 3)
                    assert {"mapping", "answers.scope_in", "answers.principles", "proposals"} == set(
                        current["changed_fields"]
                    )
                    assert LATER in {i["label"] for i in current["diff"]["added"]}
                    await sst_changes(second, current, a, c)
                    await second.app.screenshot(screenshots, "checkpoint-live-comparison")
                    await second.at("#checkpoint-back").click()
                    await expect(second.at("#answer-value")).to_have_value(DRAFT)
                    await review(second, live, pin_a, early, a)
                    await second.at("#checkpoint-fork").click()
                    await text(
                        second.at("#checkpoint-fork-confirmation"), pin_a["name"], re.compile("independent", re.I)
                    )
                    await second.at("#checkpoint-cancel-fork").click()
                    await expect(second.at("#checkpoint-fork-confirmation")).to_be_hidden()
                    await second.at("#checkpoint-fork").click()
                    fork = await second.save(
                        "#checkpoint-confirm-fork", "fork_checkpoint", live, checkpoint_id=pin_a["id"]
                    )
                    assert fork["domain_id"] != live["domain_id"]
                    assert fork["revision"] == 0
                    assert fork["checkpoints"] == []
                    assert fork["carried_model"] == a
                    assert all(fork[k] == early[k] for k in DOC)
                    assert await second.export(fork, EARLY_ANSWERS) == original_export
                    await second.at("#answer-value").fill(FORK_ONLY)
                    fork = await second.save("#save-answer", "save_answer", fork, key="scope_in", value=[FORK_ONLY])
                async with opened(browser, binary, home) as third:
                    await third.resume(live)
                    assert await third.export(live, live_answers) == live_export
                    await review(third, live, pin_a, early, a)
                async with opened(browser, binary, home) as fourth:
                    await fourth.resume(fork)
                    await fourth.export(fork, {**EARLY_ANSWERS, "scope_in": [FORK_ONLY]})
                    pending = fourth.at('[data-proposal-key="principles"]')
                    await expect(pending).to_have_attribute("data-status", "pending")
                    await text(pending, re.compile("pending", re.I), PENDING)
                books = (first, second, third, fourth)
                assert len({book.app.resource_sha256 for book in books}) == 1
                return {
                    "host": "Offline Chromium MCP Apps test host (not Unified)",
                    "chromium": browser.version,
                    "resource": smoke.URI,
                    "resource_sha256": first.app.resource_sha256,
                    "app_initiated_calls": dict(sum((book.app.counts for book in books), Counter())),
                    "compared": ["pin to pin", "pin to live without SST", "pin to explicit live SST"],
                    "reopened_after_restart": ["original", "independent fork"],
                    "canonical_handoff_fields": list(original_export),
                }
            finally:
                await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", default="knowledge-creation-mcp", help="Installed MCP stdio executable")
    parser.add_argument("--chromium", type=Path, help="Use an existing Chromium executable")
    parser.add_argument("--screenshots", type=Path, metavar="DIR", help="Save the synthetic review and comparison")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary or not __debug__:
        parser.error("Run without -O and specify an installed --binary")
    try:
        result = asyncio.run(run(Path(binary).absolute(), args.chromium, args.screenshots))
    except Exception:
        # Playwright and the stdio shim may include DOM values or RPC arguments in a failure.
        raise SystemExit(re.sub(r"(?i)[0-9a-f]{32}", "[private id]", traceback.format_exc())) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
