# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Qualify the installed SST graph with an offline Chromium MCP Apps host (not Unified).

    uv run --no-project scripts/network_browser_smoke.py --binary /path/to/knowledge-creation-mcp --screenshots DIR

Only synthetic read-only previews enter the sandbox. --baseline records the same
initial geometry on an older wheel, without requiring the new camera controls.
It does not qualify the build. Omit it for the enforcing regression.
"""

from __future__ import annotations

import argparse
import asyncio
from base64 import b64encode
from hashlib import sha256
from importlib import import_module
from itertools import combinations, pairwise
import json
import math
from pathlib import Path
import shutil
from statistics import median
import tempfile

checkpoint = (
    import_module(".checkpoint_browser_smoke", __package__)
    if __package__
    else import_module("checkpoint_browser_smoke")
)
smoke = checkpoint.smoke
expect = smoke.expect
ROOT = "#ontology-output .ontology-viz"
SIZES = {"desktop": (972, 737), "narrow": (390, 844)}


def dock_model() -> dict:
    """A loading sheet with a split, a merge, two parallel edges, and an inverse edge."""
    nodes = [
        ("arrival", "Open dock", "e"),
        ("weigh", "Weigh crate", "e"),
        ("crate", "Crate", "t"),
        ("ticket", "Weight ticket", "t"),
        ("clear", "Clear load", "e"),
        ("sent", "Ready to ship", "c"),
    ]
    edges = [
        ("opens", "arrival", "weigh", "ST1", "forward", "precedes"),
        ("allows", "arrival", "weigh", "ST1", "forward", "enables"),
        ("waits", "weigh", "arrival", "ST1", "reverse", "depends on"),
        ("weighed", "weigh", "crate", "ST2", "forward", "uses"),
        ("records", "weigh", "ticket", "ST3", "forward", "records"),
        ("ready", "crate", "clear", "ST0", "symmetric", "beside"),
        ("permit", "ticket", "clear", "ST1", "forward", "permits"),
        ("status", "clear", "sent", "ST3", "forward", "denotes"),
    ]

    def evidence(line: int, name: str) -> dict:
        return {
            "tier": "direct_evidence",
            "rationale": f"The drill records {name}.",
            "sources": [{"ref": f"loading-drill.txt:L{line}", "quote": f"Exercise entry {line}: {name}."}],
        }

    return {
        "unified_model": {
            "nodes": [
                {"id": i, "name": name, "sst_type": t, "grounding": evidence(n, name)}
                for n, (i, name, t) in enumerate(nodes, 1)
            ],
            "edges": [
                {
                    "id": i,
                    "from": a,
                    "to": b,
                    "edge_type": t,
                    "direction": d,
                    "semantic_label": label,
                    "grounding": evidence(n, label),
                }
                for n, (i, a, b, t, d, label) in enumerate(edges, 1 + len(nodes))
            ],
        }
    }


# All geometry below is browser-transformed CSS pixels, not layout engine coordinates.
MEASURE = """atlas => {
  const box = el => {const r=el.getBoundingClientRect(); return [r.left,r.top,r.right,r.bottom]};
  const inner = box(atlas); inner[0]+=atlas.clientLeft; inner[1]+=atlas.clientTop;
  inner[2]=inner[0]+atlas.clientWidth; inner[3]=inner[1]+atlas.clientHeight;
  const transparent = color => color==='none'||color==='transparent'||/^rgba\\(.*?, 0\\)$/.test(color);
  const visible = el => el.checkVisibility({opacityProperty:true,visibilityProperty:true});
  return {viewport:inner,page:[0,0,innerWidth,innerHeight],pageWidth:document.documentElement.scrollWidth,
    horizontalOverflow:atlas.scrollWidth-atlas.clientWidth,
    items:[...atlas.querySelectorAll('g[data-node-id],g[data-edge-id]')].map(g=>{
      const node = g.hasAttribute('data-node-id');
      const shape = node && g.querySelector('ellipse,rect,polygon,path');
      const labels = [...g.querySelectorAll('text')].flatMap(t=>{
        const spans=t.querySelectorAll('tspan'); return [...(spans.length?spans:[t])].map(l=>{
          const m=l.getScreenCTM(), s=getComputedStyle(l);
          return {text:l.textContent,box:box(l),font:parseFloat(s.fontSize)*Math.hypot(m.c,m.d),
            painted:visible(l)&&!transparent(s.fill)&&+s.fillOpacity>0};
        });
      });
      const path = !node && [...g.querySelectorAll('path,line,polyline')].find(p=>{
        const s=getComputedStyle(p);return !transparent(s.stroke)&&+s.strokeOpacity>0&&parseFloat(s.strokeWidth)>0&&visible(p);
      });
      const points = path && Array.from({length:33},(_,i)=>{
        const p=path.getPointAtLength(path.getTotalLength()*i/32).matrixTransform(path.getScreenCTM());return [p.x,p.y];
      });
      const style = path && getComputedStyle(path);
      const marker = value => value!=='none' && !!document.getElementById(value.match(/#([^"')]+)/)?.[1])?.querySelector('path,polygon');
      return {id:node?g.dataset.nodeId:g.dataset.edgeId,node,shape:shape?box(shape):null,labels,
        points:points || [],markers:path?[marker(style.markerStart),marker(style.markerEnd)]:[]};
    })};
}"""


def contains(a: list, b: list, tolerance: float = 1.0) -> bool:
    return all(a[i] <= b[i] + tolerance and a[i + 2] + tolerance >= b[i + 2] for i in (0, 1))


def envelope(boxes: list) -> list:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def center(box: list) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def route_gap(points: list, other: list) -> float:
    """Median nearest-segment distance along the middle half, independent of path ordering."""

    def distance(p, a, b) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
        return math.dist(p, (a[0] + t * dx, a[1] + t * dy))

    return median(min(distance(p, a, b) for a, b in pairwise(other)) for p in points[8:25])


def geometry(data: dict, model: dict, whole: bool, readable: bool) -> dict:
    vp = data["viewport"]
    expected = {item["id"]: item for item in model["nodes"] + model["edges"]}
    groups = {g["id"]: g for g in data["items"]}
    assert len(groups) == len(data["items"]), "Duplicate graph item"
    assert groups.keys() == expected.keys(), "Missing/unexpected graph item"
    errors, clipped, boxes, fonts = [], [], {}, []
    if data["pageWidth"] > data["page"][2] + 1 or not contains(data["page"], vp):
        errors.append("graph pane does not fit the iframe")
    for ident, g in groups.items():
        labels, shape = g["labels"], g["shape"]
        assert labels, ("missing label", ident)
        assert all(label["painted"] and label["box"][2] > label["box"][0] for label in labels), (
            "unpainted label",
            ident,
        )
        text = " ".join(label["text"] for label in labels).replace("_", " ").lower()
        item = expected[ident]
        name = item["name" if g["node"] else "semantic_label"].replace("_", " ").lower()
        if name not in text:
            errors.append(f"missing visible label: {ident} / {name!r} in {text!r}")
        fonts.extend(label["font"] for label in labels)
        text_box = envelope([label["box"] for label in labels])
        if g["node"]:
            assert shape, ("missing node shape", ident)
            assert contains(shape, text_box, 1.5), ("node caption outside shape", ident, shape, text_box)
        else:
            p = g["points"]
            assert p, ("no painted connector", ident)
            assert math.dist(p[0], p[-1]) > 1, ("collapsed connector", ident)
            # Check markers at the actual screen endpoints, independent of SVG path ordering.
            a, b = (center(groups[item[k]]["shape"]) for k in ("from", "to"))
            assert math.dist(a, b) > 1
            m = g["markers"]
            if math.dist(p[0], a) + math.dist(p[-1], b) > math.dist(p[0], b) + math.dist(p[-1], a):
                m = list(reversed(m))
            if m != [item["direction"] == "reverse", item["direction"] == "forward"]:
                errors.append(f"wrong arrow endpoint: {ident} {m} / {item['direction']}")
        boxes[ident] = shape or text_box
        if not contains(vp, boxes[ident]) or any(not contains(vp, [x, y, x, y]) for x, y in g["points"]):
            clipped.append(ident)
    for a, b in combinations(boxes, 2):
        x, y = boxes[a], boxes[b]
        if all(min(x[i + 2], y[i + 2]) - max(x[i], y[i]) > 1 for i in (0, 1)):
            errors.append(f"overlap: {a} / {b}")
    if whole and clipped:
        errors.append(f"clipped in overview: {clipped}")
    if readable and (min(fonts) < 11 or len(clipped) == len(expected)):
        errors.append(f"no readable entry view: minimum {min(fonts):.2f}px; {len(clipped)} clipped")
    gaps = {}
    for a, b in combinations(model["edges"], 2):
        if {a["from"], a["to"]} == {b["from"], b["to"]}:
            p, q = groups[a["id"]]["points"], groups[b["id"]]["points"]
            gap = min(route_gap(p, q), route_gap(q, p))
            gaps[f"{a['id']} / {b['id']}"] = round(gap, 1)
            if readable and gap < 5:
                errors.append(f"parallel/inverse paths not distinct: {a['id']} / {b['id']}")
    if not model["example"]:
        # Follow the fixture's split and join in either orientation, without trusting a rank or direction attribute.
        centers = {n["id"]: center(boxes[n["id"]]) for n in model["nodes"]}
        axis = max((0, 1), key=lambda i: abs(centers["sent"][i] - centers["arrival"][i]))
        for branch in ("crate", "ticket"):
            layers = [centers[id_][axis] for id_ in ("arrival", "weigh", branch, "clear", "sent")]
            steps = [b - a for a, b in pairwise(layers)]
            if not (min(steps) > 1 or max(steps) < -1):
                errors.append(f"split and merge do not form readable layers: {branch}")
    return {
        "atlas_px": [round(vp[2] - vp[0]), round(vp[3] - vp[1])],
        "nodes": len(model["nodes"]),
        "edges": len(model["edges"]),
        "min_text_px": round(min(fonts), 2),
        "clipped_items": clipped,
        "paired_route_separation_px": gaps,
        "horizontal_overflow_px": data["horizontalOverflow"],
        "issues": errors,
    }


async def measure(book: checkpoint.Book, model: dict, whole: bool, readable: bool) -> dict:
    atlas = book.at(ROOT + " .atlas")
    await expect(atlas.locator("[data-edge-id]")).to_have_count(len(model["edges"]))
    await atlas.evaluate("el=>el.scrollIntoView({block:'center'})")
    await atlas.evaluate(
        "() => document.fonts.ready.then(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))))"
    )
    return geometry(await atlas.evaluate(MEASURE), model, whole, readable)


async def capture(book: checkpoint.Book, directory: Path | None, name: str, captions: bool = False) -> dict:
    page = book.app.page
    path = None
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{name}.png"
    blob = await page.screenshot(path=path, animations="disabled")
    report = {"file": str(path) if path else None, "sha256": sha256(blob).hexdigest()}
    if captions:
        # A nonempty SVG bbox is not painted ink: compare each visible label against the
        # same frame with only its SVG text hidden. Only the unmodified PNG is evidence.
        actual = await book.at(ROOT + " .atlas").evaluate(MEASURE)
        boxes = [
            label["box"]
            for g in actual["items"]
            for label in g["labels"]
            if contains(actual["viewport"], label["box"], 0) and contains(actual["page"], label["box"], 0)
        ]
        hidden = await page.screenshot(animations="disabled", style=ROOT + " .atlas text {visibility:hidden!important}")
        # The shim's iframe fills the screenshot at (0,0) with device scale 1. Decode locally, without a network request.
        assert await page.evaluate(
            "()=>[devicePixelRatio,...['left','top'].map(k=>document.querySelector('iframe').getBoundingClientRect()[k])]"
        ) == [1, 0, 0]
        counts = await page.evaluate(
            """async ([images, boxes])=>{
          const [a,b]=await Promise.all(images.map(async encoded=>{
            const img=await createImageBitmap(new Blob([Uint8Array.from(atob(encoded), c=>c.charCodeAt(0))],{type:'image/png'}));
            const ctx=new OffscreenCanvas(img.width,img.height).getContext('2d');ctx.drawImage(img,0,0);
            return ctx.getImageData(0,0,img.width,img.height);
          }));
          return boxes.map(([x,y,r,d])=>{let changed=0;
            for(let j=Math.floor(y);j<d;j++)for(let i=Math.floor(x);i<r;i++){
              const k=4*(j*a.width+i);
              if(Math.max(...[0,1,2].map(c=>Math.abs(a.data[k+c]-b.data[k+c])))>=64)changed++;
            }
            return changed;
          });
        }""",
            [[b64encode(img).decode("ascii") for img in (blob, hidden)], boxes],
        )
        assert counts, "No fully visible labels to examine"
        report.update(visible_caption_boxes=len(counts), minimum_changed_pixels=min(counts))
    return report


async def set_theme(book: checkpoint.Book, theme: str) -> str:
    await book.app.page.evaluate(
        "theme=>document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:{theme}},'*')",
        theme,
    )
    await expect(book.at("html")).to_have_attribute("data-theme", theme)
    return await book.at("body").evaluate("e=>getComputedStyle(e).backgroundColor")


async def inspect(book: checkpoint.Book, item: dict, pointer: bool) -> None:
    kind = "edge" if "from" in item else "node"
    g = book.at(f'{ROOT} [data-{kind}-id="{item["id"]}"]')
    await expect(g).to_have_attribute("role", "button")
    await expect(g).to_have_attribute("tabindex", "0")
    if pointer:
        # Click the label, not the center of the combined path/label bounding box.
        caption = g.locator("text").last
        await caption.scroll_into_view_if_needed()
        rect = await caption.bounding_box()
        assert rect
        await book.app.page.mouse.click(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
    else:
        await expect(g).to_be_focused()
        await book.app.page.keyboard.press("Enter")
    await expect(g).to_have_attribute("aria-pressed", "true")
    trace = book.at(ROOT + " [data-ontology-inspector]")
    source = item["grounding"]["sources"][0]
    for text in [
        f"Artifact ID: {item['id']}",
        item.get("name") or item["semantic_label"],
        source["quote"],
        source["ref"],
        item["grounding"]["tier"],
        item["grounding"]["rationale"],
    ]:
        await expect(trace).to_contain_text(text, use_inner_text=True)
    if kind == "edge":
        for field in ("from", "to", "direction", "edge_type"):
            await expect(trace).to_contain_text(item[field], use_inner_text=True)
        if item["edge_type"] == "ST1":
            await expect(trace).to_contain_text("LEADS_TO-" if item["direction"] == "reverse" else "LEADS_TO+")


async def camera(book: checkpoint.Book, model: dict) -> dict:
    root, atlas = book.at(ROOT), book.at(ROOT + " .atlas")
    fit = root.get_by_role("button", name="Fit graph", exact=True)
    zoom = root.get_by_role("button", name="Zoom in", exact=True)
    await fit.click()
    overview = await measure(book, model, whole=True, readable=False)
    assert not overview["issues"], overview
    state = """el=>{const s=el.querySelector('svg').getBoundingClientRect();return {
      w:s.width,h:s.height,x:el.scrollLeft,y:el.scrollTop,dx:el.scrollWidth-el.clientWidth,dy:el.scrollHeight-el.clientHeight}}"""
    fit_state = await atlas.evaluate(state)
    for _ in range(8):
        await zoom.click()
        z = await atlas.evaluate(state)
        if max(z["dx"], z["dy"]) > 140:
            break
    assert z["w"] > fit_state["w"] * 1.15, ("did not zoom in", fit_state, z)
    assert max(z["dx"], z["dy"]) > 140, ("no room to pan", z)
    enlarged = await measure(book, model, whole=False, readable=True)
    # At high zoom only a fragment may fit, so use the font measurement rather than an overview requirement.
    assert enlarged["min_text_px"] >= 11, enlarged
    axis = "x" if z["dx"] > z["dy"] else "y"
    direction = -1 if z[axis] > z["d" + axis] / 2 else 1
    key = {("x", 1): "ArrowRight", ("x", -1): "ArrowLeft", ("y", 1): "ArrowDown", ("y", -1): "ArrowUp"}[axis, direction]
    await atlas.press(key)
    key_state = await atlas.evaluate(state)
    key_delta = (key_state[axis] - z[axis]) * direction
    assert key_delta >= 10, ("keyboard did not pan", z, key_state)
    # Real pointer drag on unobstructed background, not a synthetic scrollTo or a 'pan' flag.
    start = await atlas.evaluate("""a=>{const r=a.getBoundingClientRect();for(const j of [.5,.3,.7])for(const i of [.5,.3,.7,.2,.8]){
        const x=r.left+i*r.width,y=r.top+j*r.height,t=document.elementFromPoint(x,y);if(t&&a.contains(t)&&!t.closest('[role=button]'))return [x,y]}}""")
    assert start, "no background for pointer pan"
    mouse = book.app.page.mouse
    await mouse.move(*start)
    await mouse.down()
    await mouse.move(
        start[0] + (direction * 40 if axis == "x" else 0), start[1] + (direction * 40 if axis == "y" else 0), steps=5
    )
    await mouse.up()
    dragged = await atlas.evaluate(state)
    drag_delta = (key_state[axis] - dragged[axis]) * direction
    assert drag_delta >= 10, ("pointer did not pan", key_state, dragged)
    await fit.click()
    final = await measure(book, model, whole=True, readable=False)
    assert not final["issues"], final
    assert abs((await atlas.evaluate(state))["w"] - fit_state["w"]) < 1, final
    return {
        "fit": final,
        "zoom_ratio": round(z["w"] / fit_state["w"], 2),
        "keyboard_pan_px": key_delta,
        "drag_pan_px": drag_delta,
        "axis": axis,
    }


async def exercise(book: checkpoint.Book, size: str, shots: Path | None, baseline: bool) -> dict:
    width, height = SIZES[size]
    await book.app.page.set_viewport_size({"width": width, "height": height})
    assert await book.at("html").evaluate("()=>[innerWidth,innerHeight]") == [width, height]
    seed = await book.click("#landing-ontology", "preview_ontology", {"example": True})
    assert seed["example"]
    assert len(seed["nodes"]) >= 3
    assert len(seed["edges"]) >= 3
    results, backgrounds = {}, set()
    for case in ("seed", "layered"):
        if case == "seed":
            model = seed
        else:
            source = dock_model()
            raw = json.dumps(source)
            await checkpoint.expand(book.at("#ontology-import"))
            await book.at("#ontology-text").fill(raw)
            model = await book.click("#preview-ontology", "preview_ontology", {"text": raw})
            assert model["example"] is False
            assert all(model[k] == v for k, v in source["unified_model"].items())
            await book.at("#ontology-import summary").click()
        for theme in ("light", "dark"):
            backgrounds.add(await set_theme(book, theme))
            result = await measure(book, model, whole=(size == "desktop" and case == "seed"), readable=True)
            w = result["atlas_px"][0]
            assert (850 <= w <= 910) if size == "desktop" else (285 <= w <= 390), (size, w)
            if size == "narrow" and result["horizontal_overflow_px"] > 1:
                result["issues"].append("horizontal scrollbar in initial narrow graph pane")
            result["screenshot"] = await capture(book, shots, f"{case}-{size}-{theme}", captions=True)
            if result["screenshot"]["minimum_changed_pixels"] < 5:
                result["issues"].append("caption has fewer than five distinguishable ink pixels")
            results[f"{case}-{theme}"] = result
            if not baseline:
                assert not result["issues"], (size, case, theme, result)
        if not baseline:
            results[f"{case}-camera"] = await camera(book, model)
            # Walk the real tab order, not programmatic focus() on the item under test.
            unseen = {i["id"]: i for i in model["nodes"] + model["edges"]}
            await book.at(ROOT + " .atlas").focus()
            for _ in range(len(unseen)):
                await book.app.page.keyboard.press("Tab")
                ident = await book.at("body").evaluate(
                    "()=>document.activeElement.dataset.edgeId??document.activeElement.dataset.nodeId"
                )
                assert ident in unseen, ("unexpected or missing tab stop", ident, list(unseen))
                await inspect(book, unseen.pop(ident), pointer=False)
            assert not unseen
            current = await book.at(ROOT + " [aria-pressed=true]").get_attribute("data-node-id")
            node = next(n for n in model["nodes"] if n["id"] != current)
            await inspect(book, node, pointer=True)
            reverse = next(e for e in model["edges"] if e["direction"] == "reverse")
            await inspect(book, reverse, pointer=True)
            await book.at(ROOT + " [data-ontology-inspector]").scroll_into_view_if_needed()
            results[f"{case}-inspection"] = {
                "keyboard_items": len(model["nodes"]) + len(model["edges"]),
                "pointer_items": [node["id"], reverse["id"]],
                "screenshot": await capture(book, shots, f"{case}-{size}-evidence"),
            }
    assert len(backgrounds) == 2
    assert book.app.counts == {"preview_ontology": 2}
    return results


async def run(binary: Path, chromium: Path | None, shots: Path | None, baseline: bool) -> dict:
    checks, resources = {}, set()
    async with smoke.pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=chromium)
        try:
            for size in SIZES:
                with tempfile.TemporaryDirectory(prefix="sst-network-") as storage:
                    home = Path(storage)
                    async with checkpoint.opened(browser, binary, home) as book:
                        checks[size] = await exercise(book, size, shots, baseline)
                        assert not (home / "interviews").exists(), "Preview wrote private notebook storage"
                        resources.add(book.app.resource_sha256)
            assert len(resources) == 1
            return {
                "mode": "historical baseline only" if baseline else "release checks",
                "host": "offline Chromium stdio MCP App test host (not Unified)",
                "chromium": browser.version,
                "resource": smoke.URI,
                "resource_sha256": resources.pop(),
                "server_binary": str(binary),
                "checks": checks,
            }
        finally:
            await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", default="knowledge-creation-mcp")
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--screenshots", type=Path, metavar="DIR")
    parser.add_argument("--baseline", action="store_true", help="Historical geometry capture, not a passing smoke")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary or not __debug__:
        parser.error("Run without -O and specify an installed --binary")
    print(
        json.dumps(asyncio.run(run(Path(binary).absolute(), args.chromium, args.screenshots, args.baseline)), indent=2)
    )


if __name__ == "__main__":
    main()
