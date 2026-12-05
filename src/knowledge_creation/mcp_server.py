"""Serve the private interview as an MCP App over newline-delimited JSON-RPC stdio."""

from importlib.resources import files
import json
import sys
from typing import Any, BinaryIO, Never

from knowledge_creation import lib
from knowledge_creation.schemas import KnowledgeCreationError

APP_URI = "ui://knowledge-creation/interview.html"
APP_MIME = "text/html;profile=mcp-app"
VERSIONS = ("2025-11-25", "2025-06-18")
MAX_REQUEST_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 2_000_000

_LAUNCH = "open_interview"
_DESCRIPTIONS = {
    _LAUNCH: "Open the interview app. Does not create or read an interview.",
    "create_interview": "Start a new private interview and return its resume key.",
    "read_interview": "Read the current interview for a private resume key.",
    "save_answer": "Save or revise an interview answer at the specified revision.",
    "save_sample": "Replace the small sample and reset its mapping at the specified revision.",
    "save_mapping": "Set the mapping between two sample fields at the specified revision.",
    "export_handoff": "Return the discovery handoff without running a recipe or writing an export file.",
}
_READ_ONLY = {_LAUNCH, "read_interview", "export_handoff"}
_RESOURCE = {"uri": APP_URI, "name": "Knowledge Creation interview", "mimeType": APP_MIME}

type Object = dict[str, Any]
type RequestId = str | int | None


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _error(ident: RequestId, code: int, message: str) -> Object:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def _tools() -> list[Object]:
    schemas = {_LAUNCH: {"type": "object", "properties": {}, "additionalProperties": False}, **lib.interview_schemas()}
    # Only the launcher has an app resource. The host must not offer private calls to the model.
    return [
        {
            "name": name,
            "description": description,
            "inputSchema": schemas[name],
            "annotations": {
                "readOnlyHint": name in _READ_ONLY,
                "destructiveHint": name.startswith("save_"),
                "idempotentHint": name in _READ_ONLY,
                "openWorldHint": False,
            },
            "_meta": {
                "ui": {"visibility": ["app", "model"], "resourceUri": APP_URI}
                if name == _LAUNCH
                else {"visibility": ["app"]}
            },
        }
        for name, description in _DESCRIPTIONS.items()
    ]


def _call(params: Object) -> Object:
    name = params.get("name")
    if not isinstance(name, str) or name not in _DESCRIPTIONS:
        raise RpcError(-32602, "Unknown tool. Consult tools/list.")
    args = params.get("arguments", {})
    if not isinstance(args, dict):
        raise RpcError(-32602, "Tool arguments must be an object.")
    try:
        if name == _LAUNCH:
            if args:
                raise KnowledgeCreationError("open_interview takes no arguments. Open the app to enter private data.")
            result = {"resourceUri": APP_URI}
            message = "Open the Knowledge Creation interview app."
        else:
            result = lib.interview(name, args)
            message = "Interview result is available in the app."
    except KnowledgeCreationError as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    return {"structuredContent": result, "content": [{"type": "text", "text": message}]}


def _read_resource(params: Object) -> Object:
    if not isinstance(params.get("uri"), str):
        raise RpcError(-32602, "Supply the URI advertised by resources/list.")
    if params["uri"] != APP_URI:
        raise RpcError(-32002, "Resource not found. Only the packaged interview app is available.")
    # Never convert the request URI to a path, even for a ui:// resource.
    with files("knowledge_creation").joinpath("ui", "interview.html").open("rb") as stream:
        html = stream.read(MAX_RESPONSE_BYTES + 1)
    if len(html) > MAX_RESPONSE_BYTES:
        raise RpcError(-32603, "The packaged interview app is too large.")
    return {"contents": [{"uri": APP_URI, "mimeType": APP_MIME, "text": html.decode("utf-8")}]}


class _Session:
    def __init__(self) -> None:
        self.negotiated = False
        self.ready = False

    def dispatch(self, method: str, params: Object) -> Object:
        if method == "ping":
            return {}
        if method == "initialize":
            version = params.get("protocolVersion")
            client = params.get("clientInfo")
            if (
                not isinstance(version, str)
                or not isinstance(params.get("capabilities"), dict)
                or not isinstance(client, dict)
                or not all(isinstance(client.get(k), str) for k in ("name", "version"))
            ):
                raise RpcError(-32602, "initialize requires protocolVersion, capabilities and clientInfo.")
            if self.negotiated:
                raise RpcError(-32600, "This connection is already initialized.")
            self.negotiated = True
            return {
                "protocolVersion": version if version in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "knowledge-creation", "version": lib.version()},
            }
        if method not in ("tools/list", "tools/call", "resources/list", "resources/templates/list", "resources/read"):
            # In automatic mode newer SDKs probe server/discover before falling back to initialize.
            raise RpcError(-32601, "Method not found.")
        if not self.ready:
            raise RpcError(-32600, "Initialize the connection and send notifications/initialized first.")
        if method.endswith("/list") and "cursor" in params:
            raise RpcError(-32602, "There are no further pages. Omit cursor.")
        match method:
            case "tools/list":
                return {"tools": _tools()}
            case "tools/call":
                return _call(params)
            case "resources/list":
                return {"resources": [_RESOURCE]}
            case "resources/templates/list":
                return {"resourceTemplates": []}
            case _:
                return _read_resource(params)

    def receive(self, request: Any) -> Object | None:
        if (
            not isinstance(request, dict)
            or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
        ):
            return _error(None, -32600, "Expected a JSON-RPC 2.0 request.")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            # Notifications never call tools, return data, or acknowledge private writes.
            if method == "notifications/initialized" and self.negotiated and isinstance(params, dict):
                self.ready = True
            return None
        ident = request["id"]
        if type(ident) not in (str, int):
            return _error(None, -32600, "Request id must be a string or integer.")
        if not isinstance(params, dict):
            return _error(ident, -32602, "MCP request parameters must be an object.")
        try:
            return {"jsonrpc": "2.0", "id": ident, "result": self.dispatch(method, params)}
        except RpcError as exc:
            return _error(ident, exc.code, str(exc))
        except Exception:
            # Storage or parser exceptions can include private paths or samples. Never log or echo them.
            return _error(
                ident, -32603, "Internal server error. Check the installation and read state before retrying."
            )


def _invalid_constant(value: str) -> Never:
    raise ValueError("Non-finite numbers are not JSON.")


def _serve(reader: BinaryIO, writer: BinaryIO) -> None:
    session = _Session()
    while line := reader.readline(MAX_REQUEST_BYTES + 1):
        if len(line) > MAX_REQUEST_BYTES:
            # Drain the rest of *this* frame in bounded chunks, without dropping the following request.
            while line and not line.endswith(b"\n"):
                line = reader.readline(MAX_REQUEST_BYTES + 1)
            response = _error(None, -32700, "Message exceeds the stdio request limit.")
        else:
            try:
                request = json.loads(line.decode("utf-8"), parse_constant=_invalid_constant)
            except (ValueError, RecursionError):
                response = _error(None, -32700, "Invalid UTF-8 JSON message.")
            else:
                response = session.receive(request)
        if response is not None:
            data = json.dumps(response, separators=(",", ":"), allow_nan=False).encode("ascii")
            if len(data) > MAX_RESPONSE_BYTES:
                data = json.dumps(
                    _error(response["id"], -32603, "Result too large. Read state before resubmitting a change.")
                ).encode("ascii")
            writer.write(data + b"\n")
            writer.flush()


def main() -> None:
    """Start one private stdio session; EOF is the normal shutdown signal."""
    _serve(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
