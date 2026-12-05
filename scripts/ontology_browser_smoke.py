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
import json
from pathlib import Path
import re
import shutil
import tempfile

smoke = import_module(".browser_smoke", __package__) if __package__ else import_module("browser_smoke")
expect = smoke.expect
TOOL = "preview_ontology"
SIZES = {"desktop": (1400, 960), "narrow": (390, 844)}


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


async def landing(app: smoke.App, home: Path) -> None:
    launch = app.at("#landing-ontology")
    await expect(launch).to_be_enabled()
    await expect(launch).to_contain_text(re.compile("synthetic", re.I))
    view = await app.click("#landing-ontology", TOOL)
    assert app.last_args == {"example": True}
    assert "domain_id" not in view
    assert view["example"] is True
    output = app.at("#ontology-output")
    await expect(output.get_by_text("Synthetic example", exact=True)).to_be_visible()
    sample = next(n for n in view["nodes"] if n["grounding"].get("sources"))
    # The example must be explorable without creating or resuming a notebook.
    group = output.get_by_role("button", name=re.compile(re.escape(sample["name"])))
    await group.click()
    await expect(output.locator("[data-ontology-inspector]")).to_contain_text(
        sample["grounding"]["sources"][0]["quote"], use_inner_text=True
    )
    await expect(app.at("#notebook")).to_be_hidden()
    await expect(app.at("#domain-id")).to_have_value("")
    assert app.counts == {TOOL: 1}
    assert app.calls.empty(), "Landing example made another app call"
    assert not (home / "interviews").exists(), "A read-only preview created notebook storage"


async def graph_first(app: smoke.App, size: str) -> dict:
    await expect(app.at("#view-sketch")).to_have_attribute("aria-pressed", "true")
    await expect(app.at("#ontology-panel")).to_be_hidden()
    graph = app.at("#graph")
    await expect(graph).to_be_visible()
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
    model = field_notes()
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
    await leads.evaluate("el => el.scrollIntoView({block:'center'})")
    await expect(leads).to_be_in_viewport(ratio=0.9)
    await app.screenshot(screenshots, f"ontology-{size}-graph")
    inspector = output.locator("[data-ontology-inspector]")
    for item, control in (
        (model["unified_model"]["nodes"][2], nodes["tin"]),
        (model["unified_model"]["edges"][0], leads),
    ):
        await control.click()
        grounding = item["grounding"]
        source = grounding["sources"][0]
        for expected in (item["id"], grounding["tier"], grounding["rationale"], source["ref"], source["quote"]):
            await expect(inspector).to_contain_text(expected, use_inner_text=True)
    await inspector.evaluate("el => el.scrollIntoView({block:'center'})")
    await expect(inspector).to_be_in_viewport()
    await app.screenshot(screenshots, f"ontology-{size}-trace")


async def viewport(app: smoke.App, rpc: smoke.Stdio, home: Path, size: str, screenshots: Path | None) -> dict:
    width, height = SIZES[size]
    await app.page.set_viewport_size({"width": width, "height": height})
    assert await app.at("body").evaluate("el => el.ownerDocument.defaultView.innerWidth") == width
    await verify_catalog(rpc)
    await landing(app, home)
    original = await app.click("#create-interview", "create_interview")
    layout = await graph_first(app, size)
    await app.at("#view-ontology").click()
    await expect(app.at("#view-ontology")).to_have_attribute("aria-pressed", "true")
    await expect(app.at("#sketch-view")).to_be_hidden()
    assert app.calls.empty(), "Switching graph views should not call any tool"
    await pasted_model(app, size, screenshots)
    await app.at("#view-sketch").click()
    await expect(app.at("#sketch-view")).to_be_visible()
    result = await rpc.request(
        "tools/call", {"name": "read_interview", "arguments": {"domain_id": original["domain_id"]}}
    )
    assert not result.get("isError")
    assert result["structuredContent"] == original, "Preview changed the notebook"
    assert app.counts == {TOOL: 2, "create_interview": 1}, app.counts
    return {"viewport": [width, height], **layout, "app_initiated_calls": dict(app.counts)}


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
