# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.63.0"]
# ///
"""Exercise the installed MCP App with Chromium and real stdio tool calls.

With Playwright's Chromium installed, run:
    uv run --no-project scripts/browser_smoke.py --binary /path/to/knowledge-creation-mcp

Use --chromium /path/to/chrome for an existing Chromium installation and
--screenshots DIR to keep synthetic examples. This is a minimal test host,
not a Unified rendering test. No domain functions or repository HTML are imported.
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
from typing import Any

try:
    # Playwright lives in this script's environment, not the product environment.
    pw = import_module("playwright.async_api")
except ImportError as exc:
    raise SystemExit("Use the script's PEP 723 environment or an interpreter with Playwright installed.") from exc
expect = pw.expect

URI = "ui://knowledge-creation/interview.html"
MIME = "text/html;profile=mcp-app"
TOOLS = {
    "open_interview",
    "create_interview",
    "read_interview",
    "save_answer",
    "save_sample",
    "save_mapping",
    "export_handoff",
    "derive_interview",
    "save_evidence_note",
    "save_evidence_review",
    "export_evidence",
}
SOURCE_TOOLS = {"inspect_source", "save_seed", "save_decision", "reason_evidence"}
PIN_TOOLS = {"save_checkpoint", "read_checkpoint", "reflect_checkpoint", "compare_checkpoint", "fork_checkpoint"}
NOTEBOOK_TOOLS = {
    "save_notebook_model",
    "export_notebook_chunk",
    "open_notebook_begin",
    "open_notebook_chunk",
    "open_notebook_finish",
    "open_notebook_cancel",
}
HANDOFF: dict[str, Any] = {
    "domain": "Practice crate library",
    "intent": "Find a crate by its shelf mark",
    "scope_in": ["Crate", "Shelf"],
    "scope_out": ["Returns"],
    "focal_points": ["Crate", "Shelf"],
    "principles": ["Keep the printed shelf mark"],
    "stage2_notes": [{"entity": "Crate", "type_hint": "ambiguous", "evidence": "The label can also name a collection"}],
    "relationships": [{"from": "Shelf", "to": "Crate", "hint": "contains"}],
}
SAMPLE = "crate,aisle,bin\nCitrine-01,East,East\nCobalt-02,West,Blue"


class Stdio:
    def __init__(self, process: asyncio.subprocess.Process):
        assert process.stdin is not None
        assert process.stdout is not None
        self.stdin, self.stdout = process.stdin, process.stdout
        self.request_id = 0
        self.lock = asyncio.Lock()

    async def send(self, message: dict) -> None:
        self.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        await self.stdin.drain()

    async def request(self, method: str, params: dict, timeout: int = 10) -> dict:
        async with self.lock, asyncio.timeout(timeout):
            self.request_id += 1
            await self.send({"id": self.request_id, "method": method, "params": params})
            while line := await self.stdout.readline():
                reply = json.loads(line)
                if "id" not in reply and "method" in reply:
                    continue
                assert reply.get("id") == self.request_id, reply
                assert reply.get("jsonrpc") == "2.0", reply
                assert "error" not in reply, (method, reply)
                return reply["result"]
            raise RuntimeError(f"Server closed stdout during {method}")


@asynccontextmanager
async def server(binary: Path, home: Path) -> AsyncGenerator[Stdio]:
    proc = await asyncio.create_subprocess_exec(
        binary,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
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
    rpc = Stdio(proc)
    try:
        yield rpc
    finally:
        rpc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("MCP server did not exit on stdin EOF") from None
        if proc.returncode:
            raise RuntimeError(f"MCP server exited {proc.returncode}")


# The opaque iframe can only request operations by messaging its exact parent.
# The Playwright binding also checks its caller frame before crossing into stdio.
MOUNT = """({html, opening, launchArgs, hostMessage, allowDownloads = false}) => {
  const app = document.createElement("iframe");
  app.setAttribute("sandbox", "allow-scripts" + (allowDownloads ? " allow-downloads" : ""));
  app.title = "Knowledge Creation";
  app.style.cssText = "display:block; width:100vw; height:100vh; border:0";
  document.body.style.margin = "0";
  const post = msg => app.contentWindow.postMessage({jsonrpc:"2.0", ...msg}, "*");
  let initialized = false;
  window.bridgeErrors = [];
  window.hostMessages = [];
  addEventListener("message", async event => {
    if (event.source !== app.contentWindow || event.origin !== "null") return;
    const msg = event.data;
    if (!msg || msg.jsonrpc !== "2.0") return;
    try {
      if (msg.method === "ui/initialize" && msg.id != null && !initialized) {
        if (msg.params.protocolVersion !== "2026-01-26") throw new Error("Unsupported MCP Apps protocol");
        initialized = true;
        post({id: msg.id, result: {protocolVersion: "2026-01-26",
          hostInfo: {name:"knowledge-creation-smoke", version:"1"},
          hostCapabilities: {serverTools:{}, ...(hostMessage ? {message:{text:{}}} : {})},
          hostContext:{theme:"light", displayMode:"inline"}}});
      } else if (msg.method === "ui/notifications/initialized" && initialized && !window.appReady) {
        post({method:"ui/notifications/tool-input", params:{arguments:launchArgs}});
        post({method:"ui/notifications/tool-result", params:opening});
        window.appReady = true;
      } else if (msg.method === "tools/call" && window.appReady && msg.id != null) {
        post({id: msg.id, result: await window.callStdio(msg.params)});
      } else if (msg.method === "ui/message" && window.appReady && hostMessage && msg.id != null) {
        window.hostMessages.push(msg.params);
        post({id: msg.id, result:{}});
      } else if (msg.method !== "ui/notifications/size-changed") {
        throw new Error("Unexpected app method: " + msg.method);
      }
    } catch (err) {
      window.bridgeErrors.push(String(err));
      if (msg.id != null) post({id: msg.id, error:{code:-32603, message:String(err)}});
    }
  });
  app.srcdoc = html;
  document.body.append(app);
}"""


class App:
    def __init__(self, page: pw.Page, resource_sha256: str):
        self.page = page
        self.ui = page.frame_locator("iframe")
        self.at = self.ui.locator
        self.resource_sha256 = resource_sha256
        self.calls: asyncio.Queue[tuple[str, dict, dict]] = asyncio.Queue()
        self.counts: Counter[str] = Counter()
        self.last_args: dict = {}

    async def click(self, selector: str, tool: str) -> dict:
        """Wait for the call made by this action, not a similarly shaped old DOM."""
        await self.at(selector).click()
        return await self.receive(tool)

    async def receive(self, tool: str, timeout: int = 10) -> dict:
        name, args, result = await asyncio.wait_for(self.calls.get(), timeout)
        assert name == tool, (name, tool, args)
        assert not result.get("isError"), (name, result["content"])
        self.counts[name] += 1
        self.last_args = args
        view = result["structuredContent"]
        if "revision" in view and tool != "export_handoff":
            await expect(self.at("#revision")).to_contain_text(re.compile(rf"\b{view['revision']}\b"))
        return view

    async def screenshot(self, directory: Path | None, name: str) -> None:
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            await self.page.screenshot(path=directory / f"{name}.png", animations="disabled")


@asynccontextmanager
async def mount(
    browser: pw.Browser,
    rpc: Stdio,
    seed: dict | None = None,
    host_message: bool = False,
    public_repo: str | None = None,
    allow_downloads: bool = False,
) -> AsyncGenerator[App]:
    await rpc.request(
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "clientInfo": {"name": "knowledge-creation-smoke", "version": "1"},
            "capabilities": {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [MIME]}}},
        },
    )
    await rpc.send({"method": "notifications/initialized"})
    catalog = {t["name"]: t for t in (await rpc.request("tools/list", {}))["tools"]}
    assert set(catalog) == TOOLS | SOURCE_TOOLS | {"preview_ontology", "project_rule"} | PIN_TOOLS | NOTEBOOK_TOOLS, (
        list(catalog)
    )
    allowed = {name for name, tool in catalog.items() if tool["_meta"]["ui"]["visibility"] == ["app"]}
    assert allowed == catalog.keys() - {"open_interview"}
    uri = catalog["open_interview"]["_meta"]["ui"]["resourceUri"]
    assert uri == URI
    launch_args = {"seed": seed} if seed is not None else {}
    opening = await rpc.request("tools/call", {"name": "open_interview", "arguments": launch_args})
    assert not opening.get("isError"), opening
    (resource,) = (await rpc.request("resources/read", {"uri": uri}))["contents"]
    assert (resource["uri"], resource["mimeType"]) == (uri, MIME)
    html = resource["text"]

    context = await browser.new_context(offline=True, service_workers="block", viewport={"width": 1400, "height": 960})
    try:
        errors: list[str] = []

        async def block_network(route: pw.Route) -> None:
            errors.append(f"Unexpected network request: {route.request.url}")
            await route.abort()

        await context.route("**/*", block_network)
        page = await context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        app = App(page, sha256(html.encode()).hexdigest())

        async def call(source: dict, params: dict) -> dict:
            if source["frame"] != page.main_frame or params.get("name") not in allowed:
                raise ValueError("Only the test host can call declared interview tools")
            if params["name"] == "reason_evidence":
                raise ValueError("No provider calls permitted in this smoke")
            args = params["arguments"]
            is_repo = params["name"] == "inspect_source" and args.get("kind") == "repo"
            if is_repo and (not public_repo or args.get("locator") != public_repo):
                raise ValueError("Repository inspection requires the exact opt-in --public-repo URL")
            result = await rpc.request("tools/call", params, timeout=90 if is_repo else 10)
            app.calls.put_nowait((params["name"], args, result))
            return result

        await page.expose_binding("callStdio", call)
        await page.evaluate(
            MOUNT,
            {
                "html": html,
                "opening": opening,
                "launchArgs": launch_args,
                "hostMessage": host_message,
                "allowDownloads": allow_downloads,
            },
        )
        await page.wait_for_function("window.appReady === true")
        yield app
        assert app.calls.empty(), "Unexpected tool call(s) without a user action"
        assert not (issues := errors + await page.evaluate("window.bridgeErrors")), issues
    finally:
        await context.close()


async def start_and_map(app: App, screenshots: Path | None) -> tuple[str, int]:
    view = await app.click("#create-interview", "create_interview")
    domain_id = view["domain_id"]
    await expect(app.at("#domain-id")).to_have_value(domain_id)
    await expect(app.at("#question-prompt")).to_have_text(view["question"]["prompt"])
    await app.at("#answer-value").fill("Draft crate library")
    view = await app.click("#save-answer", "save_answer")
    assert view["answers"]["domain"] == "Draft crate library"
    await expect(app.at("#question-prompt")).to_contain_text("Draft crate library")
    review = app.at("#review-panel")
    if not await review.evaluate("(panel) => panel.open"):
        await app.at("#review-panel summary").click()
    await app.at('[data-edit-key="domain"]').click()
    await expect(app.at("#answer-value")).to_have_value("Draft crate library")
    await app.at("#answer-value").fill(HANDOFF["domain"])
    view = await app.click("#save-answer", "save_answer")
    assert view["answers"] == {"domain": HANDOFF["domain"]}
    await expect(app.at("#question-prompt")).to_contain_text(HANDOFF["domain"])

    await app.at("#sample-format").select_option("csv")
    await app.at("#sample-text").fill(SAMPLE)
    await app.click("#save-sample", "save_sample")
    await expect(app.at("#sample-preview")).to_contain_text("Citrine-01")
    await app.at("#mapping-source").select_option("crate")
    await app.at("#mapping-target").select_option("aisle")
    await app.at("#mapping-label").fill("shelved at")
    mapped = await app.click("#save-mapping", "save_mapping")
    node = next(n for n in mapped["graph"]["nodes"] if n["label"] == "Citrine-01")
    edge = next(e for e in mapped["graph"]["edges"] if e["from"] == node["id"])
    picker = app.at("#graph-picker")
    await picker.select_option("node:" + node["id"])
    provenance = app.at("#provenance")
    for text in ("crate", "Citrine-01"):
        await expect(provenance).to_contain_text(text)
    await expect(provenance).to_contain_text(re.compile(r"row\s*1", re.I))
    await picker.select_option("edge:" + edge["id"])
    for text in ("crate", "aisle", "Citrine-01", "East"):
        await expect(provenance).to_contain_text(text, use_inner_text=True)
    await expect(provenance).to_contain_text(re.compile(r"row\s*1", re.I), use_inner_text=True)
    await app.at("#graph-title").evaluate("el => el.scrollIntoView({block:'start'})")
    local = app.at("#working-local")
    await expect(local.get_by_role("button", name=re.compile("shelved at"))).to_be_in_viewport(ratio=0.95)
    await expect(local.locator("[data-witness]")).to_be_in_viewport(ratio=0.95)
    await app.screenshot(screenshots, "01-edge-provenance")

    await app.at("#mapping-target").select_option("bin")
    remapped = await app.click("#save-mapping", "save_mapping")
    diff = remapped["diff"]
    for group in ("added", "removed", "changed"):
        assert diff[group], (group, diff)
    details = app.at("#diff details")
    if not await details.evaluate("el => el.open"):
        await details.locator("summary").click()
    await details.evaluate("el => el.scrollIntoView({block:'center'})")
    for group, label in (("Added", "Blue"), ("Removed", "West"), ("Changed", "East")):
        await expect(details.get_by_text(group, exact=True)).to_be_visible()
        item = details.get_by_role("listitem").filter(has_text=label)
        await expect(item).to_be_visible()
        await expect(item).to_be_in_viewport(ratio=0.9)
    await app.screenshot(screenshots, "02-remap-diff")
    return domain_id, remapped["revision"]


async def resume_and_export(app: App, domain_id: str, revision: int, screenshots: Path | None) -> None:
    await app.at("#resume-id").fill(domain_id)
    view = await app.click("#resume-interview", "read_interview")
    assert (view["domain_id"], view["revision"], view["answers"]["domain"]) == (domain_id, revision, HANDOFF["domain"])
    await expect(app.at("#domain-id")).to_have_value(domain_id)
    await expect(app.at("#sample-preview")).to_contain_text("Cobalt-02")
    await expect(app.at("#mapping-target")).to_have_value("bin")

    for key, value in list(HANDOFF.items())[1:]:
        assert view["question"]["key"] == key
        await expect(app.at("#question-prompt")).to_have_text(view["question"]["prompt"])
        if key in {"stage2_notes", "relationships"}:
            assert view["question"]["stage"] == 2
            fields = app.at("#hint-rows [data-field]")
            if not await fields.count():
                await app.at("#add-row").click()
            for field, entry in value[0].items():
                control = app.at(f'#hint-rows [data-field="{field}"]').first
                if await control.evaluate("(el) => el.tagName") == "SELECT":
                    await control.select_option(entry)
                else:
                    await control.fill(entry)
        else:
            await app.at("#answer-value").fill(value if isinstance(value, str) else "\n".join(value))
        view = await app.click("#save-answer", "save_answer")
        assert view["answers"][key] == value

    assert view["question"] is None
    exported = await app.click("#export-handoff", "export_handoff")
    assert exported["handoff_note"] == HANDOFF
    rendered = app.at("#handoff-json")
    await expect(rendered).not_to_have_value("")
    assert json.loads(await rendered.input_value()) == HANDOFF
    await rendered.scroll_into_view_if_needed()
    await app.screenshot(screenshots, "03-handoff")


async def run(binary: Path, chromium: Path | None, screenshots: Path | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="knowledge-creation-smoke-") as directory:
        async with pw.async_playwright() as playwright:
            browser = await playwright.chromium.launch(executable_path=chromium)
            try:
                home = Path(directory)
                async with server(binary, home) as rpc, mount(browser, rpc) as first:
                    domain_id, revision = await start_and_map(first, screenshots)
                async with server(binary, home) as rpc, mount(browser, rpc) as second:
                    assert second.resource_sha256 == first.resource_sha256
                    await resume_and_export(second, domain_id, revision, screenshots)
                return {
                    "host": "isolated Chromium test shim (not Unified)",
                    "chromium": browser.version,
                    "server_binary": str(binary),
                    "resource": URI,
                    "resource_sha256": first.resource_sha256,
                    "app_initiated_calls": dict(first.counts + second.counts),
                    "reopened_after_server_restart": True,
                    "handoff_fields_verified": list(HANDOFF),
                    "screenshots": str(screenshots) if screenshots else None,
                }
            finally:
                await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", default="knowledge-creation-mcp", help="Installed MCP stdio executable")
    parser.add_argument("--chromium", type=Path, help="Use this Chromium executable instead of Playwright's default")
    parser.add_argument("--screenshots", type=Path, metavar="DIR", help="Save three screenshots of synthetic data")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary:
        parser.error(f"Missing executable {args.binary!r}; use --binary with an installed knowledge-creation-mcp")
    if not __debug__:
        parser.error("Assertions must be enabled; run without python -O or PYTHONOPTIMIZE")
    result = asyncio.run(run(Path(binary).absolute(), args.chromium, args.screenshots))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
