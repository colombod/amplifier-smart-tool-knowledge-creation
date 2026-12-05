# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Qualify the installed SST graph with an offline Chromium MCP Apps host (not Unified).

    uv run --no-project scripts/network_browser_smoke.py --binary /path/to/knowledge-creation-mcp --screenshots DIR

Only synthetic read-only previews enter the sandbox. --baseline records legacy
initial geometry on an older wheel, without requiring the neighborhood or atlas.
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
import re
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
SIZES = {"desktop": (972, 737), "narrow": (390, 844), "compact": (320, 737)}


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


def freight_model() -> dict:
    """A fictional depot's cited workflow, not a production dataset."""
    nodes = [
        ("booking", "Consignment booking", "t", "The booking lists the consignor, destination and declared cargo."),
        ("register", "Register consignment", "e", "The clerk registers the consignment before the truck arrives."),
        ("manifest", "Cargo manifest", "t", "The cargo manifest lists the pallets declared in the booking."),
        ("truck-arrival", "Record truck arrival", "e", "The gate clerk records the truck's arrival time."),
        ("truck-weigh", "Weigh loaded truck", "e", "The loaded truck is weighed at the depot weighbridge."),
        ("weight-ticket", "Weighbridge ticket", "t", "The weighbridge ticket records gross and tare weights."),
        ("seal-inspection", "Inspect cargo seals", "e", "The inspector checks each cargo seal against the manifest."),
        ("certificate", "Seal certificate", "t", "The seal certificate records the inspector's seal numbers."),
        ("hold", "Quarantine hold", "c", "A failed seal inspection denotes a quarantine hold pending review."),
        ("inspection-bay", "Inspection bay", "t", "Trucks wait in the inspection bay during seal checks."),
        (
            "customs-release",
            "Release consignment",
            "e",
            "Customs releases the consignment after reviewing both certificates.",
        ),
        ("permit", "Customs release", "t", "The signed customs release authorizes loading of the declared cargo."),
        ("allocation", "Allocate loading bay", "e", "The dispatcher allocates a loading bay after customs release."),
        ("loading-bay", "Loading bay 4", "t", "Loading bay 4 is reserved for the outbound depot trailer."),
        ("staging", "Stage sealed pallets", "e", "The loader stages the sealed pallets at the assigned bay."),
        ("pallet", "Sealed pallet", "t", "Each sealed pallet carries the manifest's consignment number."),
        ("loading", "Load outbound trailer", "e", "The loader transfers staged pallets onto the outbound trailer."),
        ("trailer", "Outbound trailer", "t", "The outbound trailer carries the sealed pallets to the receiving depot."),
        ("dispatch", "Dispatch trailer", "e", "The dispatcher records the loaded trailer's dispatch."),
        ("dispatch-note", "Dispatch note", "t", "The dispatch note accompanies the trailer and is signed on receipt."),
        ("departure", "Record gate departure", "e", "The gate clerk records departure after dispatch authorization."),
        ("transit", "In transit", "c", "A recorded gate departure denotes that the consignment is in transit."),
        ("receipt", "Confirm depot receipt", "e", "The receiving clerk confirms receipt by signing the dispatch note."),
    ]
    edges = [
        ("booking-use", "register", "booking", "ST2", "forward", "uses", "Registration uses the consignment booking."),
        (
            "manifest-write",
            "register",
            "manifest",
            "ST3",
            "forward",
            "records",
            "Registration records the cargo manifest.",
        ),
        (
            "gate-sequence",
            "register",
            "truck-arrival",
            "ST1",
            "forward",
            "precedes",
            "Registration precedes gate arrival.",
        ),
        (
            "weigh-sequence",
            "truck-arrival",
            "truck-weigh",
            "ST1",
            "forward",
            "precedes",
            "Gate arrival precedes weighing.",
        ),
        (
            "weigh-enable",
            "truck-arrival",
            "truck-weigh",
            "ST1",
            "forward",
            "enables",
            "Recorded arrival enables weighing.",
        ),
        (
            "arrival-required",
            "truck-weigh",
            "truck-arrival",
            "ST1",
            "reverse",
            "depends on",
            "Weighing depends on gate arrival.",
        ),
        (
            "ticket-write",
            "truck-weigh",
            "weight-ticket",
            "ST3",
            "forward",
            "records",
            "Weighing records a weighbridge ticket.",
        ),
        (
            "inspect-sequence",
            "truck-arrival",
            "seal-inspection",
            "ST1",
            "forward",
            "precedes",
            "Arrival precedes seal inspection.",
        ),
        (
            "seal-write",
            "seal-inspection",
            "certificate",
            "ST3",
            "forward",
            "records",
            "Seal inspection records a seal certificate.",
        ),
        (
            "inspection-place",
            "seal-inspection",
            "inspection-bay",
            "ST2",
            "forward",
            "uses",
            "Seal inspection uses the inspection bay.",
        ),
        (
            "hold-report",
            "seal-inspection",
            "hold",
            "ST3",
            "forward",
            "may denote",
            "A failed seal inspection may denote a quarantine hold.",
        ),
        (
            "file-pair",
            "certificate",
            "weight-ticket",
            "ST0",
            "symmetric",
            "filed with",
            "The seal certificate is filed with the weighbridge ticket.",
        ),
        (
            "weight-permission",
            "weight-ticket",
            "customs-release",
            "ST1",
            "forward",
            "permits",
            "The verified weight ticket permits customs release.",
        ),
        (
            "seal-permission",
            "certificate",
            "customs-release",
            "ST1",
            "forward",
            "permits",
            "The verified seal certificate permits customs release.",
        ),
        (
            "release-write",
            "customs-release",
            "permit",
            "ST3",
            "forward",
            "records",
            "Releasing the consignment records a signed customs release.",
        ),
        (
            "bay-enable",
            "customs-release",
            "allocation",
            "ST1",
            "forward",
            "enables",
            "Consignment release enables loading bay allocation.",
        ),
        (
            "bay-use",
            "allocation",
            "loading-bay",
            "ST2",
            "forward",
            "reserves",
            "Bay allocation reserves loading bay 4.",
        ),
        (
            "staging-place",
            "staging",
            "loading-bay",
            "ST2",
            "forward",
            "uses",
            "Pallet staging uses the assigned loading bay.",
        ),
        (
            "staging-sequence",
            "allocation",
            "staging",
            "ST1",
            "forward",
            "precedes",
            "Bay allocation precedes pallet staging.",
        ),
        ("staging-use", "staging", "pallet", "ST2", "forward", "uses", "Staging uses the sealed pallet."),
        (
            "loading-enable",
            "staging",
            "loading",
            "ST1",
            "forward",
            "enables",
            "Completed pallet staging enables trailer loading.",
        ),
        (
            "loading-pallet",
            "loading",
            "pallet",
            "ST2",
            "forward",
            "uses",
            "Trailer loading uses the staged sealed pallet.",
        ),
        ("loading-trailer", "loading", "trailer", "ST2", "forward", "uses", "Loading uses the outbound trailer."),
        (
            "loading-permission",
            "permit",
            "loading",
            "ST1",
            "forward",
            "authorizes",
            "The customs release authorizes trailer loading.",
        ),
        (
            "dispatch-sequence",
            "loading",
            "dispatch",
            "ST1",
            "forward",
            "precedes",
            "Trailer loading precedes dispatch.",
        ),
        (
            "dispatch-write",
            "dispatch",
            "dispatch-note",
            "ST3",
            "forward",
            "records",
            "Dispatch records a dispatch note.",
        ),
        (
            "departure-enable",
            "dispatch",
            "departure",
            "ST1",
            "forward",
            "enables",
            "Dispatch authorization enables gate departure.",
        ),
        (
            "departure-trailer",
            "departure",
            "trailer",
            "ST2",
            "forward",
            "uses",
            "Gate departure uses the outbound trailer.",
        ),
        (
            "transit-report",
            "departure",
            "transit",
            "ST3",
            "forward",
            "denotes",
            "Recorded gate departure denotes the in-transit state.",
        ),
        (
            "note-trailer",
            "trailer",
            "dispatch-note",
            "ST0",
            "symmetric",
            "travels with",
            "The outbound trailer travels with its dispatch note.",
        ),
        (
            "receipt-sequence",
            "departure",
            "receipt",
            "ST1",
            "forward",
            "precedes",
            "Gate departure precedes receipt at the receiving depot.",
        ),
        (
            "receipt-note",
            "receipt",
            "dispatch-note",
            "ST2",
            "forward",
            "signs",
            "Receipt confirmation signs the accompanying dispatch note.",
        ),
    ]

    def grounding(line: int, quote: str) -> dict:
        return {
            "tier": "direct_evidence",
            "rationale": "Reported classification from the fictional depot's operating notes.",
            "sources": [{"ref": f"depot-operations.md:L{line}", "quote": quote}],
        }

    model = {
        "nodes": [
            {"id": i, "name": name, "sst_type": kind, "grounding": grounding(line, quote)}
            for line, (i, name, kind, quote) in enumerate(nodes, 1)
        ],
        "edges": [
            {
                "id": i,
                "from": a,
                "to": b,
                "edge_type": kind,
                "direction": direction,
                "semantic_label": label,
                "grounding": grounding(line, quote),
            }
            for line, (i, a, b, kind, direction, label, quote) in enumerate(edges, len(nodes) + 1)
        ],
    }
    assert len(model["nodes"]) >= 23
    assert len(model["edges"]) == 32
    return {"unified_model": model}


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

LOCAL_MEASURE = """(root, source) => {
  const box = el => {const r=el.getBoundingClientRect(); return [r.left,r.top,r.right,r.bottom]};
  const lines = (el, text) => {
    const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT), result=[];
    while(walker.nextNode()) {
      const node=walker.currentNode, start=node.textContent.indexOf(text);
      if(start<0) continue;
      // Hanging wrap whitespace has a Range box but paints no text outside the card.
      for(const word of text.matchAll(/\\S+/gu)) {
        const range=document.createRange();range.setStart(node,start+word.index);range.setEnd(node,start+word.index+word[0].length);
        for(const r of range.getClientRects()) result.push([r.left,r.top,r.right,r.bottom]);
      }
    }
    return result;
  };
  const text = el => ({font:parseFloat(getComputedStyle(el).fontSize),
    painted:el.checkVisibility({opacityProperty:true,visibilityProperty:true})&&getComputedStyle(el).color!=='transparent',
    lines:lines(el,el.textContent)});
  const local=root.querySelector('[data-neighborhood]'), witness=local.querySelector('[data-witness]');
  return {page:[0,0,innerWidth,innerHeight], pageWidth:document.documentElement.scrollWidth,
    neighborhood:box(local), terms:[...local.querySelectorAll('.local-relation .local-term')].map(el=>({
      box:box(el),name:el.querySelector('strong').textContent,...text(el.querySelector('strong'))})),
    witness:{box:box(witness),quote:lines(witness,source.quote),ref:lines(witness,source.ref),
      ...text(witness.querySelector('p')||witness)}};
}"""

CONTRAST = """root => {
  const ctx=new OffscreenCanvas(1,1).getContext('2d',{willReadFrequently:true});
  const color=value=>{
    if(!CSS.supports('color',value)) throw new Error('Missing or unsupported computed color: '+value);
    ctx.clearRect(0,0,1,1);ctx.fillStyle=value;ctx.fillRect(0,0,1,1);
    return [...ctx.getImageData(0,0,1,1).data].map((v,i)=>v/(i===3?255:1));
  };
  const over=(fg,bg)=>[...fg.slice(0,3).map((v,i)=>v*fg[3]+bg[i]*(1-fg[3])),1];
  const background=el=>el?over(color(getComputedStyle(el).backgroundColor),background(el.parentElement)):[255,255,255,1];
  const luminance=rgb=>rgb.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
    .reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
  const ratio=(a,b)=>(Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
  const style=getComputedStyle(root), base=background(root);
  const surfaces=Object.fromEntries(['card','paper'].map(k=>[k,over(color(style.getPropertyValue('--'+k).trim()),base)]));
  const checks=[], missing=[];
  const check=(item,paint,fill)=>{
    const ink=over(color(paint),fill);
    checks.push({item,paint,ratios:Object.fromEntries(Object.entries({fill,...surfaces}).map(([k,v])=>[k,ratio(ink,v)]))});
  };
  for(const el of root.querySelectorAll('button,input,select,.atlas')) {
    if(!el.checkVisibility({opacityProperty:true,visibilityProperty:true})) continue;
    const s=getComputedStyle(el), name=el.getAttribute('aria-label')||el.textContent.trim().slice(0,70)||el.className;
    const borders=['Top','Right','Bottom','Left'].filter(side=>parseFloat(s['border'+side+'Width'])>0&&
      !['none','hidden'].includes(s['border'+side+'Style']));
    if(!borders.length) missing.push(name);
    for(const side of borders) check(name+' border '+side,s['border'+side+'Color'],background(el));
    if(parseFloat(s.outlineWidth)>0&&!['none','hidden'].includes(s.outlineStyle)) check(name+' focus',s.outlineColor,background(el));
  }
  for(const el of root.querySelectorAll('.shape,.connector')) {
    if(!el.checkVisibility({opacityProperty:true,visibilityProperty:true})) continue;
    const s=getComputedStyle(el), parent=el.closest('[data-node-id],[data-edge-id]');
    check((parent?.dataset.nodeId??parent?.dataset.edgeId??'legend')+' stroke',s.stroke,
      s.fill==='none'?base:over(color(s.fill),base));
  }
  return {checks,missing};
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
    if {"arrival", "weigh", "crate", "ticket", "clear", "sent"} <= groups.keys():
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
        captions_in_view = [
            {"id": g["id"], **label}
            for g in actual["items"]
            for label in g["labels"]
            if contains(actual["viewport"], label["box"], 0) and contains(actual["page"], label["box"], 0)
        ]
        boxes = [label["box"] for label in captions_in_view]
        mask = await book.at(ROOT).evaluate_handle("""root=>{
          const style=document.createElement('style');style.textContent='.ontology-viz .atlas text {visibility:hidden!important}';
          root.append(style);return style;
        }""")
        try:
            # Apply inside the app iframe; screenshot(style=...) did not mask its SVG ink in Chromium.
            await expect(book.at(ROOT + " .atlas text").first).to_have_css("visibility", "hidden")
            await book.at(ROOT).evaluate(
                "()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))"
            )
            hidden = await page.screenshot(animations="disabled")
        finally:
            await mask.evaluate("el=>el.remove()")
            await mask.dispose()
            await book.at(ROOT).evaluate(
                "()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))"
            )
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
        report.update(
            visible_caption_boxes=len(counts),
            minimum_changed_pixels=min(counts),
            low_ink_captions=[label for label, count in zip(captions_in_view, counts, strict=True) if count < 5],
        )
    return report


async def set_theme(book: checkpoint.Book, theme: str) -> str:
    await book.app.page.evaluate(
        "theme=>document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:{theme}},'*')",
        theme,
    )
    await expect(book.at("html")).to_have_attribute("data-theme", theme)
    return await book.at("body").evaluate("e=>getComputedStyle(e).backgroundColor")


async def inspect(book: checkpoint.Book, item: dict) -> None:
    kind = "edge" if "from" in item else "node"
    trace = book.at(ROOT + " [data-ontology-inspector]")
    await expect(trace).to_be_visible()
    await expect(book.at(ROOT).get_by_role("combobox", name="Inspect a graph element", exact=True)).to_have_value(
        item["id"]
    )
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


async def no_overflow(book: checkpoint.Book) -> dict:
    data = await book.at(ROOT).evaluate("""root=>{
      const r=root.getBoundingClientRect();return {width:innerWidth,page:document.documentElement.scrollWidth,
        body:document.body.scrollWidth,left:r.left,right:r.right};
    }""")
    assert max(data["page"], data["body"], data["right"]) <= data["width"] + 1, (
        "Document overflow",
        data,
    )
    assert data["left"] >= -1, ("Document overflow", data)
    return data


async def lazy_atlas(book: checkpoint.Book) -> None:
    whole = book.at(ROOT + " details.whole-model")
    await expect(whole.locator(":scope > summary")).to_have_text("Whole model atlas")
    assert not await whole.evaluate("el=>el.open"), "Whole model opened without consent"
    await expect(whole.locator(".atlas [data-node-id],.atlas [data-edge-id]")).to_have_count(0)
    assert not await whole.locator(".atlas svg").evaluate_all(
        "els=>els.some(el=>{const r=el.getBoundingClientRect();return r.width>0&&r.height>0})"
    ), "Whole SVG laid out before the atlas was opened"


async def local_view(book: checkpoint.Book, model: dict, item: dict) -> dict:
    root = book.at(ROOT)
    local = root.locator("[data-neighborhood]")
    witness = local.locator("[data-witness]")
    source = item["grounding"]["sources"][0]
    await expect(local).to_be_visible()
    await expect(witness).to_contain_text(source["ref"])
    await expect(witness).to_contain_text(source["quote"])
    if "from" in item:
        nodes = {n["id"]: n["name"] for n in model["nodes"]}
        endpoints = [item["from"], item["to"]]
        if item["direction"] == "reverse":
            endpoints.reverse()
        await expect(local.locator(".local-relation .local-term strong")).to_have_text(
            [nodes[endpoints[0]], item["semantic_label"], nodes[endpoints[1]]]
        )
    else:
        await expect(local).to_contain_text(item["name"])
    await local.evaluate("el=>el.scrollIntoView({block:'center'})")
    data = await root.evaluate(LOCAL_MEASURE, source)
    assert len(data["terms"]) == 3, ("Missing source/relation/target neighborhood", data)
    boxes = [t["box"] for t in data["terms"]]
    for term in data["terms"]:
        assert term["painted"], ("Unpainted local label", term)
        assert term["font"] >= 14, ("Unreadable local label", term)
        assert term["lines"], ("Missing local label", term)
        assert all(contains(term["box"], line) for line in term["lines"]), ("Clipped local label", term)
    for a, b in combinations(boxes, 2):
        assert not all(min(a[i + 2], b[i + 2]) - max(a[i], b[i]) > 1 for i in (0, 1)), (
            "Overlapping local terms",
            boxes,
        )
    w = data["witness"]
    assert w["painted"], ("Unpainted real witness", w)
    assert w["font"] >= 14, ("Unreadable real witness", w)
    assert w["quote"], ("Missing real witness quote", w)
    assert w["ref"], ("Missing real witness citation", w)
    for rect in [*boxes, *w["quote"], *w["ref"]]:
        assert all(rect[i + 2] > rect[i] for i in (0, 1)), ("Empty local geometry", rect)
        assert contains(data["page"], rect), (
            "Endpoints, label and source witness must be visible together",
            data,
        )
        assert contains(data["neighborhood"], rect), ("Local content escaped its neighborhood", data)
    assert all(contains(w["box"], rect) for rect in w["quote"] + w["ref"]), ("Source clipped by witness card", w)
    for term_box in boxes:
        assert not all(min(term_box[i + 2], w["box"][i + 2]) - max(term_box[i], w["box"][i]) > 1 for i in (0, 1)), (
            "Source witness overlaps a local term",
            data,
        )
    await no_overflow(book)
    return data


async def contrast(book: checkpoint.Book) -> dict:
    data = await book.at(ROOT).evaluate(CONTRAST)
    assert not data["missing"], ("Control has no visible border", data["missing"])
    assert data["checks"], "No nontext contrast checks"
    failures = [check for check in data["checks"] if min(check["ratios"].values()) < 3]
    assert not failures, ("Nontext contrast below 3:1", failures)
    return {
        "checked_boundaries": len(data["checks"]),
        "minimum_ratio": min(min(c["ratios"].values()) for c in data["checks"]),
    }


async def background_click(book: checkpoint.Book, selector: str) -> None:
    area = book.at(ROOT + " " + selector)
    await area.evaluate("el=>el.scrollIntoView({block:'center'})")
    point = await area.evaluate("""a=>{
      const r=a.getBoundingClientRect();
      for(const j of [.02,.5,.98,.25,.75])for(const i of [.02,.5,.98,.25,.75]){
        const x=r.left+i*r.width,y=r.top+j*r.height,t=document.elementFromPoint(x,y);
        if(t&&(t===a||t.matches('.local-relation,svg'))&&a.contains(t))return [x,y];
      }
    }""")
    assert point, ("No actual whitespace to click", selector)
    await book.app.page.mouse.click(*point)


async def keyboard_inspection(book: checkpoint.Book, model: dict) -> dict:
    root = book.at(ROOT)
    heading = root.locator("[data-graph-heading]")
    search = root.get_by_role("searchbox", name="Search graph", exact=True)
    picker = root.get_by_role("combobox", name="Inspect a graph element", exact=True)
    assert not await root.locator("details.whole-model").evaluate("el=>el.open"), (
        "Keyboard inspection requires opening the atlas"
    )
    await expect(heading).to_have_attribute("tabindex", "-1")
    paths = []
    for item in (model["nodes"][0], model["edges"][0]):
        await heading.focus()
        await book.app.page.keyboard.press("Tab")
        await expect(search).to_be_focused()
        await search.fill("")
        await search.press_sequentially(item["id"])
        values = await picker.locator("option").evaluate_all("els=>els.map(e=>e.value).filter(Boolean)")
        assert values, ("Search offers no matching item", item["id"])
        assert values[0] == item["id"], ("Search does not offer first matching item", item["id"], values)
        await search.press("Enter")
        await inspect(book, item)
        await local_view(book, model, item)
        paths.append(
            {
                "kind": "edge" if "from" in item else "node",
                "id": item["id"],
                "tabs_from_heading": 1,
                "focus_contrast": await contrast(book),
            }
        )
    edge = model["edges"][0]
    await search.fill("   ")
    await inspect(book, edge)
    await background_click(book, "[data-neighborhood]")
    await inspect(book, edge)
    await search.fill("")
    await heading.focus()
    await book.app.page.keyboard.press("Tab")
    await expect(search).to_be_focused()
    await book.app.page.keyboard.press("Tab")
    await expect(picker).to_be_focused()
    picker_contrast = await contrast(book)
    expected = {i["id"]: i for i in model["nodes"] + model["edges"]}
    values = await picker.locator("option").evaluate_all("els=>els.map(e=>e.value).filter(Boolean)")
    assert len(values) == len(expected), ("Incomplete native picker", values, list(expected))
    assert set(values) == expected.keys(), ("Unexpected picker items", values, list(expected))
    # Native select arrow keys inspect every item without putting SVG groups in the tab order.
    await picker.press("Home")
    options = await picker.locator("option").evaluate_all("els=>els.map(e=>e.value)")
    for index, ident in enumerate(options):
        if index:
            await picker.press("ArrowDown")
        await expect(picker).to_have_value(ident)
        if ident:
            await inspect(book, expected[ident])
            if "from" in expected[ident]:
                await local_view(book, model, expected[ident])
    await picker.select_option(edge["id"])
    await inspect(book, edge)
    assert not await root.locator("details.whole-model").evaluate("el=>el.open"), "Keyboard inspection opened the atlas"
    return {
        "search_paths": paths,
        "picker_nodes": len(model["nodes"]),
        "picker_edges": len(model["edges"]),
        "readable_edge_neighborhoods": len(model["edges"]),
        "picker_tabs_from_heading": 2,
        "picker_focus_contrast": picker_contrast,
        "selection_survives_search_whitespace_and_background": True,
    }


async def dot_export(book: checkpoint.Book, model: dict) -> dict:
    panel = book.at(ROOT + " details:has(pre[data-dot])")
    assert not await panel.evaluate("el=>!!el.closest('.whole-model')"), (
        "DOT must be available without opening the atlas"
    )
    await expect(panel.locator(":scope > summary")).to_contain_text("DOT")
    await checkpoint.expand(panel)
    text = await panel.locator("pre[data-dot]").inner_text()
    assert text.strip().startswith("digraph"), "Missing whole-model DOT"
    assert text.strip().endswith("}"), "Incomplete whole-model DOT"
    quoted = r'("(?:\\.|[^"\\])*")'
    nodes = re.findall(r"^\s*" + quoted + r"\s*\[\s*label\s*=\s*" + quoted, text, re.MULTILINE)
    edges = re.findall(r"^\s*" + quoted + r"\s*->\s*" + quoted + r"\s*\[\s*label\s*=\s*" + quoted, text, re.MULTILINE)
    assert sorted(tuple(json.loads(v) for v in n) for n in nodes) == sorted(
        (n["id"], n["name"]) for n in model["nodes"]
    )
    assert sorted(tuple(json.loads(v) for v in e) for e in edges) == sorted(
        (e["from"], e["to"], e["semantic_label"]) for e in model["edges"]
    ), "DOT omits or changes a whole-model relationship"
    await no_overflow(book)
    await panel.locator(":scope > summary").click()
    return {"nodes": len(nodes), "edges": len(edges), "sha256": sha256(text.encode()).hexdigest()}


async def pointer_inspection(book: checkpoint.Book, item: dict) -> None:
    kind = "edge" if "from" in item else "node"
    g = book.at(f'{ROOT} .atlas g[data-{kind}-id="{item["id"]}"]')
    await expect(g).to_have_attribute("role", "button")
    await expect(g).to_have_attribute("tabindex", "-1")
    # Click the label, not the center of the combined path/label bounding box.
    caption = g.locator("text").last
    await caption.scroll_into_view_if_needed()
    rect = await caption.bounding_box()
    assert rect
    await book.app.page.mouse.click(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
    await expect(g).to_have_attribute("aria-pressed", "true")
    await inspect(book, item)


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
    for _ in range(16):
        await zoom.click()
        z = await atlas.evaluate(state)
        min_font = await atlas.locator("text").evaluate_all(
            "els=>Math.min(...els.map(el=>{const m=el.getScreenCTM();return parseFloat(getComputedStyle(el).fontSize)*Math.hypot(m.c,m.d)}))"
        )
        if max(z["dx"], z["dy"]) > 140 and min_font >= 11:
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


async def baseline_exercise(book: checkpoint.Book, size: str, shots: Path | None) -> dict:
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
    assert len(backgrounds) == 2
    assert book.app.counts == {"preview_ontology": 2}
    return results


async def exercise(book: checkpoint.Book, size: str, shots: Path | None) -> dict:
    width, height = SIZES[size]
    await book.app.page.set_viewport_size({"width": width, "height": height})
    assert await book.at("html").evaluate("()=>[innerWidth,innerHeight]") == [width, height]
    seed = await book.click("#landing-ontology", "preview_ontology", {"example": True})
    assert seed["example"]
    assert len(seed["nodes"]) >= 3
    assert len(seed["edges"]) >= 3
    results, backgrounds = {}, set()
    for case, source in (("seed", None), ("layered", dock_model()), ("freight", freight_model())):
        model = seed
        if source is not None:
            raw = json.dumps(source)
            await checkpoint.expand(book.at("#ontology-import"))
            await book.at("#ontology-text").fill(raw)
            model = await book.click("#preview-ontology", "preview_ontology", {"text": raw})
            assert model["example"] is False
            assert all(model[k] == v for k, v in source["unified_model"].items())
            await book.at("#ontology-import summary").click()
        await lazy_atlas(book)
        await inspect(book, model["edges"][0])
        for theme in ("light", "dark"):
            root = book.at(ROOT)
            whole = root.locator("details.whole-model")
            if await whole.evaluate("el=>el.open"):
                await whole.locator(":scope > summary").click()
            backgrounds.add(await set_theme(book, theme))
            await root.get_by_role("combobox", name="Inspect a graph element", exact=True).select_option(
                model["edges"][0]["id"]
            )
            local = await local_view(book, model, model["edges"][0])
            local["contrast"] = await contrast(book)
            local["screenshot"] = await capture(book, shots, f"{case}-{size}-{theme}-neighborhood")
            local["keyboard"] = await keyboard_inspection(book, model)
            local["dot"] = await dot_export(book, model)
            if theme == "light":
                # This path must work before the first atlas initialization, not just while it is hidden.
                await lazy_atlas(book)
            await whole.locator(":scope > summary").click()
            await expect(whole.locator(".atlas svg")).to_be_visible()
            await expect(whole.locator(".atlas g[data-node-id]")).to_have_count(len(model["nodes"]))
            await expect(whole.locator(".atlas g[data-edge-id]")).to_have_count(len(model["edges"]))
            await expect(whole.locator(".atlas g[role=button][tabindex='-1']")).to_have_count(
                len(model["nodes"]) + len(model["edges"])
            )
            result = await measure(book, model, whole=(size == "desktop" and case == "seed"), readable=True)
            w = result["atlas_px"][0]
            low, high = {"desktop": (850, 910), "narrow": (285, 390), "compact": (215, 320)}[size]
            assert low <= w <= high, (size, w)
            # Preserve the legacy 390px small-fixture check; larger optional atlases may pan internally.
            if case != "freight" and size == "narrow" and result["horizontal_overflow_px"] > 1:
                result["issues"].append("horizontal scrollbar in initial narrow graph pane")
            result["screenshot"] = await capture(book, shots, f"{case}-{size}-{theme}-atlas", captions=True)
            assert result["screenshot"]["minimum_changed_pixels"] >= 5, ("Caption has no distinguishable ink", result)
            assert not result["issues"], (size, case, theme, result)
            result["contrast"] = await contrast(book)
            node = model["nodes"][0]
            reverse = next(e for e in model["edges"] if e["direction"] == "reverse")
            await pointer_inspection(book, node)
            await pointer_inspection(book, reverse)
            await background_click(book, ".atlas")
            await inspect(book, reverse)
            await expect(whole.locator(f'.atlas g[data-edge-id="{reverse["id"]}"]')).to_have_attribute(
                "aria-pressed", "true"
            )
            result["inspection"] = {
                "pointer_items": [node["id"], reverse["id"]],
                "selection_survives_atlas_background": True,
                "selected_edge_neighborhood": await local_view(book, model, reverse),
            }
            await book.at(ROOT + " [data-ontology-inspector]").scroll_into_view_if_needed()
            result["inspection"]["screenshot"] = await capture(book, shots, f"{case}-{size}-{theme}-evidence")
            result["document"] = await no_overflow(book)
            results[f"{case}-{theme}"] = {"local": local, "atlas": result}
        # Camera checks deliberately change the scale. Qualify both entry themes before doing so.
        for theme in ("light", "dark"):
            await set_theme(book, theme)
            results[f"{case}-{theme}"]["atlas"]["camera"] = await camera(book, model)
            await inspect(book, reverse)
            await no_overflow(book)
    assert len(backgrounds) == 2
    assert book.app.counts == {"preview_ontology": 3}
    return results


async def run(binary: Path, chromium: Path | None, shots: Path | None, baseline: bool) -> dict:
    checks, resources = {}, set()
    async with smoke.pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=chromium)
        try:
            for size in SIZES:
                if baseline and size == "compact":
                    continue
                with tempfile.TemporaryDirectory(prefix="sst-network-") as storage:
                    home = Path(storage)
                    async with checkpoint.opened(browser, binary, home) as book:
                        checks[size] = (
                            await baseline_exercise(book, size, shots)
                            if baseline
                            else await exercise(book, size, shots)
                        )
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
