"""Read selected text documents from one public GitHub repository, pinned before reading."""

from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import PurePosixPath
import re
from time import monotonic

from knowledge_creation.schemas import KnowledgeCreationError

_REPO = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})")
_DOC = re.compile(r"(?:[\w.-]+/)*[\w.-]+\.(?:md|rst|txt|markdown)", re.ASCII | re.I)
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "this",
        "to",
        "what",
        "when",
        "which",
        "with",
    ]
)
_TREE_LIMIT = 768 * 1024
_DOC_LIMIT = 64 * 1024


@dataclass(frozen=True)
class Document:
    kind: str
    name: str
    locator: str
    text: str


def terms(text: str) -> set[str]:
    """Small lexical index shared by document selection and passage ranking."""
    return {w.removesuffix("s") if len(w) > 4 else w for w in re.findall(r"[^\W_]+", text.lower()) if w not in _STOP}


def _document_path(path: str) -> bool:
    return bool(len(path) <= 220 and _DOC.fullmatch(path) and not any(p.startswith(".") for p in path.split("/")))


def _get(host: str, path: str, accept: str, limit: int, deadline: float) -> str:
    """One direct TLS request, no redirects, cookies, netrc, environment proxy, or retries."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise KnowledgeCreationError("GitHub inspection timed out. Paste a small document instead.")
    conn = HTTPSConnection(host, timeout=min(4.0, remaining))
    try:
        conn.request(
            "GET", path, headers={"User-Agent": "knowledge-creation", "Accept": accept, "Accept-Encoding": "identity"}
        )
        with conn.getresponse() as response:
            if response.status != 200:
                raise KnowledgeCreationError(
                    f"GitHub returned HTTP {response.status}. Use a current public repository URL or paste the document."
                )
            length = response.getheader("Content-Length")
            if response.getheader("Content-Encoding", "identity") != "identity" or (
                length is not None and int(length) > limit
            ):
                raise KnowledgeCreationError("GitHub returned compressed or oversized data. Paste a smaller excerpt.")
            body = bytearray()
            while len(body) <= limit:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                if conn.sock is not None:
                    conn.sock.settimeout(min(4.0, remaining))
                chunk = response.read1(min(8192, limit + 1 - len(body)))
                if not chunk:
                    if length is not None and len(body) != int(length):
                        raise KnowledgeCreationError(
                            "GitHub returned incomplete data. Paste the document or try later."
                        )
                    return body.decode("utf-8-sig")
                body.extend(chunk)
            raise KnowledgeCreationError("GitHub document exceeds the read limit. Paste a smaller excerpt.")
    except (OSError, HTTPException, ValueError) as exc:
        raise KnowledgeCreationError(
            "Could not read bounded UTF-8 text from GitHub. Paste a small document or try later."
        ) from exc
    finally:
        conn.close()


def _tree(path: str, nested: bool, deadline: float) -> tuple[str, dict[str, str]]:
    raw = _get("github.com", path, "application/json", _TREE_LIMIT, deadline)
    try:
        route = json.loads(raw)["payload"]["codeViewTreeRoute" if nested else "codeViewRepoRoute"]
        sha = route["refInfo"]["currentOid"]
        if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError
        items = {item["path"]: item["contentType"] for item in route["tree"]["items"]}
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in items.items()):
            raise ValueError
        return sha, items
    except (KeyError, ValueError, TypeError, RecursionError) as exc:
        raise KnowledgeCreationError(
            "GitHub did not return a usable pinned directory listing. Paste a document instead."
        ) from exc


def repository(locator: str, focus: str) -> list[Document]:
    """Read a README and up to two ranked companion docs; at most five requests, no recursive crawl."""
    match = _REPO.fullmatch(locator)
    if not match or match[2] in {".", ".."} or match[2].lower().endswith(".git"):
        raise KnowledgeCreationError(
            "Use a bare public https://github.com/OWNER/REPO URL without credentials or a path."
        )
    root = f"/{match[1]}/{match[2]}"
    deadline = monotonic() + 14
    sha, items = _tree(root, False, deadline)

    def read(name: str) -> Document:
        text = _get("raw.githubusercontent.com", f"{root}/{sha}/{name}", "text/plain", _DOC_LIMIT, deadline)
        if "\x00" in text or not text.strip():
            raise KnowledgeCreationError("The selected GitHub document is empty or binary. Paste a small text source.")
        return Document("repo", name, f"{locator}/blob/{sha}/{name}", text)

    candidates = {p: "" for p, k in items.items() if k == "file" and _document_path(p)}
    readme = next((p for p in sorted(candidates) if PurePosixPath(p).stem.lower() == "readme"), None)
    docs = []
    if readme:
        del candidates[readme]
        front = read(readme)
        docs.append(front)
        for label, href in re.findall(r"\[([^\]\n]{1,150})\]\(([^)\s]{1,240})\)", front.text):
            path = href.split("#", 1)[0].removeprefix("./")
            if _document_path(path) and path != readme:
                candidates[path] = label
    wanted = terms(focus)

    def rank(path: str) -> tuple[int, int, str]:
        words = terms(path + " " + candidates[path])
        score = 12 * len(wanted & words) + (4 if candidates[path] else 0)
        score += 2 if path.lower().startswith(("doc", "spec", "guide")) else 0
        score -= (
            8 if not wanted & words and words & {"security", "contributing", "conduct", "support", "changelog"} else 0
        )
        return -score, len(path), path

    if not candidates or (wanted and not any(wanted & terms(p + " " + label) for p, label in candidates.items())):
        folders = [
            p
            for p, k in items.items()
            if k == "directory"
            and len(p) <= 180
            and re.fullmatch(r"[\w-]+(?:/[\w-]+)*", p, re.ASCII)
            and terms(p) & (wanted | {"doc", "docs", "documentation", "spec", "guide"})
        ]
        if folders:
            folder = min(folders, key=lambda p: (-len(wanted & terms(p)), len(p), p))
            pinned, children = _tree(f"{root}/tree/{sha}/{folder}", True, deadline)
            if pinned != sha:
                raise KnowledgeCreationError("GitHub's document listing changed revision. Inspect the source again.")
            for p, k in children.items():
                if k == "file" and p.startswith(folder + "/") and _document_path(p):
                    candidates.setdefault(p, "")
    docs.extend(read(p) for p in sorted(candidates, key=rank)[:2])
    if not docs:
        raise KnowledgeCreationError(
            "No readable Markdown, reStructuredText or text docs in the selection. Paste a document."
        )
    return docs
