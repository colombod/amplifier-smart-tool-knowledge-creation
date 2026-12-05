#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Exercise the SST explorer in an offline Chromium host against an installed MCP server.

    uv run --no-project scripts/ontology_browser_smoke.py --binary /path/to/knowledge-creation-mcp

Optional: --chromium /path/to/chrome --screenshots DIR. All model data is synthetic.
This reads the server's MCP App resource, not a checkout's HTML. It does not run Unified.
"""

from __future__ import annotations

import argparse
import asyncio
from importlib import import_module
from itertools import pairwise
import json
from pathlib import Path
import re
import shutil
import tempfile

smoke = import_module(".browser_smoke", __package__) if __package__ else import_module("browser_smoke")
expect = smoke.expect
TOOL = "preview_ontology"
SIZES = {"desktop": (1004, 737), "narrow": (390, 844)}


def direct(line: int, quote: str, rationale: str) -> dict:
    return {
        "tier": "direct_evidence",
        "rationale": rationale,
        "sources": [{"ref": f"field-notes.txt:L{line}", "quote": quote}],
    }


def field_notes() -> dict:
    """A synthetic seed-store log in the shape written by Knowledge Designer, not the app's display schema."""
    nodes = [
        ("count", "Count seeds", "e", "Count the seeds at noon."),
        ("seal", "Seal packet", "e", "Seal the packet after the count."),
        ("tin", "Seed tin", "t", "Collect packets in the tin."),
        ("tray", "Sorting tray", "t", "Put the tray beside the tin."),
        ("reserve", "Reserve stock", "c", "A sealed packet is reserve stock."),
    ]
    edges = [
        ("sequence", "count", "seal", "ST1", "precedes", "Counting finishes before sealing starts."),
        ("packing", "seal", "tin", "ST2", "uses", "The tin is part of the packing setup."),
        ("adjacent", "tin", "tray", "ST0", "beside", "The tin and tray share the same shelf."),
        ("marked", "tin", "reserve", "ST3", "denotes", "The tin denotes reserve stock."),
    ]
    return {
        "unified_model": {
            "nodes": [
                {"id": ident, "name": name, "sst_type": kind, "grounding": direct(i, quote, f"The log names {name}.")}
                for i, (ident, name, kind, quote) in enumerate(nodes, 1)
            ],
            "edges": [
                {
                    "id": ident,
                    "from": a,
                    "to": b,
                    "edge_type": kind,
                    "semantic_label": label,
                    "grounding": direct(i, quote, f"The log describes {label}."),
                }
                for i, (ident, a, b, kind, label, quote) in enumerate(edges, len(nodes) + 1)
            ],
        },
        "divergence_register": [],
    }


async def verify_catalog(rpc: smoke.Stdio) -> None:
    catalog = {tool["name"]: tool for tool in (await rpc.request("tools/list", {}))["tools"]}
    preview = catalog[TOOL]
    assert preview["_meta"]["ui"]["visibility"] == ["app"]
    assert preview["annotations"]["readOnlyHint"] is True
    assert preview["annotations"]["openWorldHint"] is False


async def landing(app: smoke.App, home: Path) -> int:
    launch = app.at("#landing-ontology")
    await expect(launch).to_be_enabled()
    await expect(launch).to_contain_text(re.compile("synthetic", re.I))
    view = await app.click("#landing-ontology", TOOL)
    assert app.last_args == {"example": True}
    assert "domain_id" not in view
    assert view["example"] is True
    output = app.at("#ontology-output")
    await expect(output.get_by_text("Synthetic example", exact=True)).to_be_visible()
    await expect(output.locator("[data-graph-heading]")).to_be_focused()
    await output.locator(".whole-model > summary").click()
    atlas = output.get_by_role("region", name="Graph viewport")
    width = await atlas.evaluate("el => el.clientWidth")
    if await app.at("html").get_attribute("data-theme") == "dark":
        assert 270 <= width <= 390, width
    else:
        assert 840 <= width <= 945, width
    sample = next(n for n in view["nodes"] if n["grounding"].get("sources"))
    # The example must be explorable without creating or resuming a notebook.
    group = atlas.get_by_role("button", name=re.compile(re.escape(sample["name"])))
    await group.click()
    await expect(output.locator("[data-ontology-inspector]")).to_contain_text(
        sample["grounding"]["sources"][0]["quote"], use_inner_text=True
    )
    await expect(app.at("#notebook")).to_be_hidden()
    await expect(app.at("#domain-id")).to_have_value("")
    assert app.counts == {TOOL: 1}
    assert app.calls.empty(), "Landing example made another app call"
    assert not (home / "interviews").exists(), "A read-only preview created notebook storage"
    return width


def routed_notes() -> dict:
    # Separate from field_notes, which also seeds the immutable checkpoint regression.
    model = field_notes()
    grounding = {
        **direct(12, "Sealing depends on the count.", "Notices are filed after counting."),
        "derived_from": ["sequence"],
        "human_annotation": "Retain the reverse orientation.",
    }
    model["unified_model"]["edges"] += [
        {
            "id": "notice",
            "from": "seal",
            "to": "count",
            "edge_type": "ST1",
            "direction": "reverse",
            "semantic_label": "depends_on",
            "uncertain": True,
            "grounding": grounding,
        },
        *[
            {"id": ident, "from": "tin", "to": "tin", "edge_type": "ST3", "semantic_label": label}
            for ident, label in (("self-a", "references self"), ("self-b", "annotates self"))
        ],
    ]
    return model


async def camera(app: smoke.App, output: smoke.pw.Locator) -> None:
    atlas = output.get_by_role("region", name="Graph viewport")
    scale = output.locator("output")
    await output.get_by_role("button", name="Actual size", exact=True).click()
    await expect(scale).to_have_text("100%")
    await output.get_by_role("button", name="Zoom in", exact=True).click()
    await expect(scale).to_have_text("135%")
    await output.get_by_role("button", name="Zoom out", exact=True).click()
    await expect(scale).to_have_text("100%")
    for _ in range(5):
        await atlas.press("+")
    await expect(scale).to_have_text("400%")
    start = "el => {el.scrollTo(0,0);return el.scrollWidth-el.clientWidth}"
    assert await atlas.evaluate(start) > 75
    await atlas.press("ArrowRight")
    assert await atlas.evaluate("el => el.scrollLeft") >= 40
    # At a corner of the scaled artboard there is a margin, not a node or link.
    await atlas.evaluate(start)
    bounds = await atlas.bounding_box()
    assert bounds
    x, y = bounds["x"] + 65, bounds["y"] + 5
    await app.page.mouse.move(x, y)
    await app.page.mouse.down()
    await app.page.mouse.move(x - 45, y + 1, steps=4)
    await app.page.mouse.up()
    assert await atlas.evaluate("el => el.scrollLeft") >= 35
    await atlas.press("0")
    assert await atlas.evaluate("el => el.scrollWidth<=el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1")
    await output.get_by_role("button", name="Actual size", exact=True).click()
    await output.get_by_role("button", name="Fit graph", exact=True).click()
    assert await atlas.evaluate("el => el.scrollWidth<=el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1")


async def graph_first(app: smoke.App, size: str) -> dict:
    await expect(app.at("#view-sketch")).to_have_attribute("aria-pressed", "true")
    await expect(app.at("#ontology-panel")).to_be_hidden()
    await expect(app.at("#graph-help")).to_contain_text("begin the sketch")
    await expect(app.at("#working-atlas")).to_be_hidden()
    # Compare actual card geometry; DOM order alone does not exercise responsive CSS.
    plot = await app.at(".map-card").bounding_box()
    prompt = await app.at(".workspace-grid .question").bounding_box()
    assert plot
    assert prompt
    if size == "desktop":
        assert plot["x"] + plot["width"] <= prompt["x"] + 1, (plot, prompt)
        assert plot["width"] > prompt["width"], (plot, prompt)
    else:
        assert plot["y"] + plot["height"] <= prompt["y"] + 1, (plot, prompt)
    return {"graph_width": round(plot["width"]), "prompt_width": round(prompt["width"])}


async def pasted_model(app: smoke.App, size: str, screenshots: Path | None) -> None:
    model = routed_notes()
    text = json.dumps(model, indent=2)
    await app.at("#ontology-import summary").click()
    await expect(app.at("#ontology-file")).to_be_visible()
    await app.at("#ontology-text").fill(text)
    view = await app.click("#preview-ontology", TOOL)
    assert app.last_args == {"text": text}, "Submitting a preview should send only the reviewed text"
    assert view["example"] is False
    output = app.at("#ontology-output")
    # Wait for the pasted model rather than the previous synthetic example's SVG.
    await expect(output).to_contain_text("Count seeds", use_inner_text=True)
    await app.at("#ontology-import summary").click()
    await output.locator(".whole-model > summary").click()
    svg = output.get_by_role("group", name="SST ontology graph", exact=True)
    nodes = {n["id"]: svg.locator(f'[data-node-id="{n["id"]}"]') for n in model["unified_model"]["nodes"]}
    edges = {e["id"]: svg.locator(f'[data-edge-id="{e["id"]}"]') for e in model["unified_model"]["edges"]}
    for ident, shape in (("count", "ellipse"), ("tin", "rect"), ("reserve", "polygon")):
        await expect(nodes[ident].locator(shape)).to_be_visible()
    assert await nodes["reserve"].locator("polygon").evaluate("el => el.points.numberOfItems") == 6
    near, leads = edges["adjacent"], edges["sequence"]
    await expect(near).to_have_accessible_name('NEAR:"beside"')
    await expect(leads).to_have_accessible_name('LEADS_TO+:"precedes"')
    # Check the computed SVG markers on the real edge, not the legend or a label claiming direction.
    markers = """g => [...g.querySelectorAll('path,line,polyline')].flatMap(el => {
        const s = getComputedStyle(el); return [s.markerStart, s.markerEnd] })"""
    near_markers = await near.evaluate(markers)
    leads_markers = await leads.evaluate(markers)
    assert near_markers, "Missing NEAR connector"
    assert all(marker == "none" for marker in near_markers), near_markers
    assert any("url(" in marker for marker in leads_markers[1::2]), leads_markers
    paths = [
        await edges[i].locator(".connector").get_attribute("d") for i in ("sequence", "notice", "self-a", "self-b")
    ]
    assert all(paths)
    assert len(set(paths)) == 4
    await expect(edges["notice"].locator("text")).to_have_text("? depends on")
    await expect(edges["notice"]).to_have_accessible_name('LEADS_TO-[?]:"depends_on"')
    marker_start = await edges["notice"].locator(".connector").evaluate("el=>getComputedStyle(el).markerStart")
    assert "url(" in marker_start
    # Every rendered caption is clear of every shape and of other captions in this fixture.
    collision = await svg.evaluate("""svg => {
      const nodes=[...svg.querySelectorAll('[data-node-id]>.shape')], labels=[...svg.querySelectorAll('.edge-caption')];
      const hit=(a,b)=>a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top;
      for (const [i,el] of labels.entries())
        for (const other of nodes.concat(labels.slice(0,i)))
          if (hit(el.getBoundingClientRect(),other.getBoundingClientRect())) return el.textContent;
      return null;
    }""")
    assert collision is None, collision
    await camera(app, output)
    await svg.evaluate("el=>el.scrollIntoView({block:'center'})")
    await app.screenshot(screenshots, f"ontology-{size}-graph")
    inspector = output.locator("[data-ontology-inspector]")
    for item, control in (
        (model["unified_model"]["nodes"][2], nodes["tin"]),
        (model["unified_model"]["edges"][0], leads),
    ):
        await control.locator(".shape, rect").first.click()
        grounding = item["grounding"]
        source = grounding["sources"][0]
        for expected in (item["id"], grounding["tier"], grounding["rationale"], source["ref"], source["quote"]):
            await expect(inspector).to_contain_text(expected, use_inner_text=True)
    search = output.get_by_role("searchbox", name="Search graph")
    await search.fill("depends on")
    await search.press("Enter")
    for expected in (
        "LEADS_TO-[?]",
        "depends_on",
        "Polarity: -",
        "Direction: reverse",
        "From: Seal packet (seal)",
        "To: Count seeds (count)",
        "Causal arrow: Count seeds to Seal packet",
        "Derived from: sequence",
        "Reported annotation: Retain the reverse orientation.",
        "field-notes.txt:L12",
        "Sealing depends on the count.",
    ):
        await expect(inspector).to_contain_text(expected, use_inner_text=True)
    await search.fill("")
    for ident in ("self-a", "self-b"):
        await edges[ident].press("Space")
        await expect(inspector).to_contain_text(f"Artifact ID: {ident}", use_inner_text=True)
    await inspector.evaluate("el => el.scrollIntoView({block:'center'})")
    await expect(inspector).to_be_in_viewport()
    await app.screenshot(screenshots, f"ontology-{size}-trace")


async def model_boundary(app: smoke.App) -> None:
    ids = ["__proto__", "constructor", "quoted node"] + [f"n{i}" for i in range(3, 120)]
    nodes = [{"id": ident, "name": f"Lot {i}", "sst_type": "t"} for i, ident in enumerate(ids)]
    # Long chain, parallel and returning edges, repeated self-loops and one isolated node.
    pairs = [*pairwise(ids[:119]), *[(ids[1], ids[0])] * 80, *[(ids[1], ids[1])] * 42]
    edges = [
        {"id": f"e{i}", "from": a, "to": b, "edge_type": "ST1", "direction": "forward", "semantic_label": f"step {i}"}
        for i, (a, b) in enumerate(pairs)
    ]
    text = json.dumps({"nodes": nodes, "edges": edges}, separators=(",", ":"))
    await app.at("#ontology-import summary").click()
    await app.at("#ontology-text").fill(text)
    view = await app.click("#preview-ontology", TOOL)
    assert (len(view["nodes"]), len(view["edges"])) == (120, 240)
    output = app.at("#ontology-output")
    await output.locator(".whole-model > summary").click()
    await expect(output.locator("[data-node-id]")).to_have_count(120)
    await expect(output.locator("[data-edge-id]")).to_have_count(240)
    assert await output.locator(".connector").evaluate_all(
        "els=>els.every(p=>Number.isFinite(p.getTotalLength()) && p.getTotalLength()>3)"
    )
    picker = output.get_by_role("combobox", name="Inspect a graph element")
    for ident in ("__proto__", ids[-1], edges[-1]["id"]):
        await picker.select_option(ident)
        await expect(output.locator("[data-ontology-inspector]")).to_contain_text(f"Artifact ID: {ident}")
    await output.get_by_role("button", name="Fit graph", exact=True).click()
    assert await output.locator(".atlas").evaluate(
        "el => el.scrollWidth<=el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1"
    )


async def notebook_entry(app: smoke.App, screenshots: Path | None) -> list[dict]:
    """Measure the audit's narrower notebook column at actual entry, before scrolling or opening the atlas."""
    network = (
        import_module(".network_browser_smoke", __package__) if __package__ else import_module("network_browser_smoke")
    )
    raw = json.dumps(network.freight_model())
    await app.at("#ontology-import summary").click()
    await app.at("#ontology-text").fill(raw)
    model = await app.click("#preview-ontology", TOOL)
    assert (len(model["nodes"]), len(model["edges"])) == (23, 32)
    await app.at("#ontology-import summary").click()
    edge = model["edges"][0]
    source = edge["grounding"]["sources"][0]
    metrics = []
    for width, height in ((1200, 860), (390, 844), (320, 568)):
        await app.page.set_viewport_size({"width": width, "height": height})
        for theme in ("light", "dark"):
            await app.page.evaluate(
                """theme=>document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',
                method:'ui/notifications/host-context-changed',params:{theme}},'*')""",
                theme,
            )
            await expect(app.at("html")).to_have_attribute("data-theme", theme)
            await app.at("#view-sketch").click()
            await app.at("#view-ontology").click()
            root = app.at(network.ROOT)
            await expect(root.locator("[data-graph-heading]")).to_be_focused()
            await expect(root.locator(".atlas g[role=button]")).to_have_count(0)
            data = await root.evaluate(network.LOCAL_MEASURE, source)
            assert data["pageWidth"] == width, data
            assert data["page"][3] == height, data
            labels = data["terms"]
            witness = data["witness"]
            assert len(labels) == 3, data
            assert witness["quote"], data
            assert witness["ref"], data
            boxes = [t["box"] for t in labels] + witness["quote"] + witness["ref"]
            assert all(network.contains(data["page"], box) for box in boxes), ("Clipped before any scroll", data)
            min_px = min(t["font"] for t in [*labels, witness])
            assert min_px >= 14, data
            assert all(t["painted"] for t in [*labels, witness]), data
            await app.screenshot(screenshots, f"notebook-entry-{width}-{theme}")
            metrics.append({"width": width, "height": height, "theme": theme, "min_label_or_witness_px": min_px})
    return metrics


async def derived_contract(app: smoke.App) -> None:
    """Use the installed renderer API without inventing an artifact or calling the host."""
    output = app.at("#ontology-output")
    await output.evaluate("""el => window.knowledgeOntology.render(el,{
      title:'Rule preview',
      nodes:[{id:'a',name:'Register',sst_type:'?'},{id:'b',name:'Entry',sst_type:'?'}],
      edges:[{id:'ab',from:'a',to:'b',semantic_label:'listed_in',edge_type:'derived',direction:'forward',
        grounding:{tier:'Scratch hypothesis',rationale:'Matched rule: listing',sources:[{ref:'row 3',quote:'Entry B'}]}}]
    }, id=>el.dataset.selected=id)""")
    await expect(output.get_by_text("Rule preview", exact=True)).to_be_visible()
    await output.locator(".whole-model > summary").click()
    await expect(output.get_by_role("button", name="Node: Register")).to_be_visible()
    link = output.locator("[data-edge-id=ab]")
    await expect(link.locator("text")).to_have_text("listed in")
    assert "url(" in await link.locator(".connector").evaluate("el=>getComputedStyle(el).markerEnd")
    await link.press("Enter")
    await expect(output).to_have_attribute("data-selected", "ab")
    inspector = output.locator("[data-ontology-inspector]")
    for value in ("Item ID: ab", "listed_in", "Scratch hypothesis", "Matched rule: listing", "row 3", "Entry B"):
        await expect(inspector).to_contain_text(value)
    await expect(output).not_to_contain_text(re.compile("artifact|SST|unknown", re.I), use_inner_text=True)


async def viewport(app: smoke.App, rpc: smoke.Stdio, home: Path, size: str, screenshots: Path | None) -> dict:
    width, height = SIZES[size]
    await app.page.set_viewport_size({"width": width, "height": height})
    assert await app.at("body").evaluate("el => el.ownerDocument.defaultView.innerWidth") == width
    if size == "narrow":
        await app.page.evaluate("""document.querySelector("iframe").contentWindow.postMessage({
          jsonrpc:"2.0",method:"ui/notifications/host-context-changed",params:{theme:"dark"}},"*")""")
        await expect(app.at("html")).to_have_attribute("data-theme", "dark")
    await verify_catalog(rpc)
    landing_width = await landing(app, home)
    original = await app.click("#create-interview", "create_interview")
    layout = await graph_first(app, size)
    await app.at("#view-ontology").click()
    await expect(app.at("#view-ontology")).to_have_attribute("aria-pressed", "true")
    await expect(app.at("#sketch-view")).to_be_hidden()
    assert app.calls.empty(), "Switching graph views should not call any tool"
    await pasted_model(app, size, screenshots)
    # Trying the selected artifact label must not execute the artifact or reuse its grounding.
    label = await app.at("#ontology-output [data-ontology-inspector] strong").first.text_content()
    await app.at("#play-selected").click()
    await expect(app.at("#play-rule")).to_have_value("literal")
    await expect(app.at("#play-relation")).to_have_value(label)
    await expect(app.at("#play-field")).to_have_value("")
    await expect(app.at("#play-network [data-edge-id]")).to_have_count(0)
    await expect(app.at("#play-sentence")).to_contain_text("Only the relationship name was copied")
    await app.at("#view-ontology").click()
    audit = await notebook_entry(app, screenshots) if size == "desktop" else []
    if audit:
        await app.page.set_viewport_size({"width": width, "height": height})
    await model_boundary(app)
    await derived_contract(app)
    await app.at("#view-sketch").click()
    await expect(app.at("#sketch-view")).to_be_visible()
    result = await rpc.request(
        "tools/call", {"name": "read_interview", "arguments": {"domain_id": original["domain_id"]}}
    )
    assert not result.get("isError")
    assert result["structuredContent"] == original, "Preview changed the notebook"
    assert app.counts == {TOOL: 3 + bool(audit), "create_interview": 1}, app.counts
    return {
        "viewport": [width, height],
        "theme": await app.at("html").get_attribute("data-theme"),
        **layout,
        "landing_atlas_width": landing_width,
        "largest_model": [120, 240],
        "notebook_entry_23_nodes_32_links": audit,
        "app_initiated_calls": dict(app.counts),
    }


async def run(binary: Path, chromium: Path | None, screenshots: Path | None) -> dict:
    async with smoke.pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=chromium)
        try:
            checks = {}
            resources = set()
            for size in SIZES:
                with tempfile.TemporaryDirectory(prefix="knowledge-ontology-smoke-") as storage:
                    home = Path(storage)
                    async with smoke.server(binary, home) as rpc, smoke.mount(browser, rpc) as app:
                        checks[size] = await viewport(app, rpc, home, size, screenshots)
                        resources.add(app.resource_sha256)
            assert len(resources) == 1, "Different HTML resources served to the two viewports"
            return {
                "host": "offline Chromium MCP Apps test host (not Unified)",
                "chromium": browser.version,
                "server_binary": str(binary),
                "resource": smoke.URI,
                "resource_sha256": resources.pop(),
                "checks": checks,
                "screenshots": str(screenshots) if screenshots else None,
            }
        finally:
            await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", default="knowledge-creation-mcp", help="Installed MCP stdio executable")
    parser.add_argument("--chromium", type=Path, help="Use an existing Chromium executable")
    parser.add_argument("--screenshots", type=Path, metavar="DIR", help="Save synthetic graph and trace screenshots")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary or not __debug__:
        parser.error("Run without -O and specify an installed --binary")
    print(json.dumps(asyncio.run(run(Path(binary).absolute(), args.chromium, args.screenshots)), indent=2))


if __name__ == "__main__":
    main()
