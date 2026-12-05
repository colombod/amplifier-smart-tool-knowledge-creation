"""On-demand, extractive discovery: read a source, propose evidence, and ask one question."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import re
from typing import Any

from knowledge_creation.capabilities.interview.inputs import links_only
from knowledge_creation.capabilities.interview.source_repository import Document, repository, terms
from knowledge_creation.schemas import KnowledgeCreationError

_LABELS = {
    "domain": ("domain", "project"),
    "intent": ("purpose", "goal", "mission", "objective", "intent", "why"),
    "scope_out": ("out of scope", "scope out", "outside scope", "non-goal", "non goal", "exclusion"),
    "scope_in": ("in scope", "scope", "feature", "capabilit", "workflow", "responsibilit"),
    "principles": ("principle", "requirement", "constraint", "policy", "invariant", "rule"),
    "focal_points": ("concept", "participant", "entity", "entities", "component", "focal point"),
}
_RELATION = re.compile(
    r"([A-Za-z][\w -]{0,55}?) (contains|includes|triggers|causes|describes) ([\w][\w -]{0,70})[.!]?$"
)
_REL_HINTS = {
    "contains": "contains",
    "includes": "contains",
    "triggers": "causes",
    "causes": "causes",
    "describes": "describes",
}


def _label(text: str) -> str:
    normalized = text.lower().replace("_", " ").strip()
    return next((k for k, labels in _LABELS.items() if normalized.startswith(labels)), "")


@dataclass(frozen=True)
class Passage:
    doc: Document
    start: int
    end: int
    quote: str
    section: str
    title: bool

    def citation(self) -> dict[str, str]:
        lines = f"L{self.start}" + (f"-L{self.end}" if self.end != self.start else "")
        return {"kind": self.doc.kind, "locator": f"{self.doc.locator}#{lines}", "excerpt": self.quote}

    @property
    def prose(self) -> str:
        text = re.sub(r"^(?:#{1,6}|[*+-])\s+", "", self.quote)
        return " ".join(text.replace("**", "").replace("`", "").split())


def _passages(doc: Document) -> list[Passage]:
    lines = doc.text.split("\n")
    found: list[Passage] = []
    section = fence = ""
    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        i += 1
        if s.startswith(("```", "~~~")):
            if not fence:
                fence = s[:3]
            elif s.startswith(fence):
                fence = ""
            continue
        if fence or not s or raw.startswith(("    ", "\t")) or s.startswith(("<", "!", "|", ">")):
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)", s)
        underline = i < len(lines) and re.fullmatch(r"(?:={3,}|-{3,})", lines[i].strip())
        if heading or underline:
            section = (heading[2] if heading else s).strip()
            title = (len(heading[1]) == 1 if heading else lines[i].startswith("=")) and not found
            found.append(Passage(doc, i, i, s[:480], section, title))
            if underline:
                i += 1
            continue
        if not any(c.isalpha() for c in s) or ("http" in s and "](" in s):
            continue
        # Preserve the actual contiguous substring (including line wraps), rather than invent a quote by joining claims.
        start = i
        if len(s) > 480:
            # A prefix might omit a qualifier: take only a complete sentence, otherwise leave a gap.
            complete = re.match(r".{1,477}?[.!?](?:\s|$)", s)
            if not complete:
                continue
            s = complete[0].strip()
        quote = s
        while i < len(lines) and not quote.rstrip().endswith((".", "?", "!", ":", ";")):
            nxt = lines[i]
            if (
                not nxt.strip()
                or nxt.startswith(("#", "    ", "\t", "- ", "* ", "<", "|", ">", "```", "~~~", "!"))
                or re.match(r"^[\w -]{1,24}:", nxt)
                or len(quote) + len(nxt) + 1 > 480
            ):
                break
            quote = "\n".join(lines[start - 1 : i + 1]).strip()
            i += 1
        found.append(Passage(doc, start, i, quote, section, False))
    return [p for p in found if 0 < len(p.quote) <= 480]


def _field(p: Passage) -> tuple[str, str]:
    prose = p.prose
    prefix, sep, body = prose.partition(":")
    if sep and len(prefix) <= 28 and (key := _label(prefix)) and body.strip():
        return key, body.strip()
    if p.title:
        return "domain", prose
    if prose == p.section:
        return "", ""
    if re.search(
        r"\b(out of scope|outside (?:the )?scope|non-goal|does not (?:cover|handle|support|include))\b", prose, re.I
    ):
        return "scope_out", prose
    if (key := _label(p.section)) and key != "domain":
        return key, prose
    if re.search(r"\b(must|shall|should|required to|never|only if|always)\b", prose, re.I):
        return "principles", prose
    if re.search(
        r"\b(aims? to|helps?|enables?|designed to|purpose is|goal is|exists to|used to|for (?:managing|packaging|building))\b",
        prose,
        re.I,
    ):
        return "intent", prose
    if re.search(r"\b(in scope|supports?|includes?|handles?|manages?|tracks?|records?|responsible for)\b", prose, re.I):
        return "scope_in", prose
    return "focal_points", prose


def _best_claim(p: Passage, weights: dict[str, float]) -> tuple[str, str]:
    # Classify the very sentence we propose; a mention elsewhere in a paragraph is not supporting evidence.
    key, text = _field(p)
    if not key or key == "domain" or len(text) <= 160:
        return key, text
    choices = [s for s in re.split(r"(?<=[.!?])\s+", text) if len(s) <= 256 and s.endswith((".", "!", "?"))]
    if not choices:
        return (key, text) if len(text) <= 256 else ("", "")
    sentence = max(choices, key=lambda s: sum(weights.get(t, 0.0) for t in sorted(terms(s))))
    piece = Passage(p.doc, p.start, p.end, sentence, p.section, False)
    return _field(piece)


def _evidence(docs: list[Document], focus: str, answers: dict) -> tuple[dict, str]:
    passages = [p for doc in docs for p in _passages(doc) if p.prose]
    wanted = terms(focus)
    relevant = terms(" ".join(s for s in (answers.get("domain"), answers.get("intent")) if isinstance(s, str)))

    mentions = Counter(term for p in passages for term in wanted & terms(p.prose))
    weights = {term: 1.0 / (1 + mentions[term]) for term in wanted}

    def score(candidate: tuple[Passage, str, str]) -> tuple:
        p, key, text = candidate
        words = terms(text)
        return (
            sum(weights[t] for t in sorted(wanted & words))
            + 0.7 * sum(weights[t] for t in sorted((wanted - words) & terms(p.doc.name))),
            len(wanted & terms(p.section)),
            len(relevant & words),
            key in {"scope_in", "scope_out", "principles", "intent"},
            p.doc == docs[0] if not wanted else p.doc != docs[0],
            text.endswith("."),
        )

    ranked = sorted(((p, *_best_claim(p, weights)) for p in passages), key=score, reverse=True)
    proposals: dict[str, dict] = {}
    claims: list[tuple[Passage, str, str]] = []
    # A second document's H1 names a topic, not the domain of the entire source.
    for p, key, text in ranked:
        if not key or (key == "domain" and (p.doc != docs[0] or len(text) > 128)):
            continue
        if links_only(text) or (key != "domain" and len(terms(text)) < 2):
            continue
        claims.append((p, key, text))
        citation = p.citation()
        if key not in proposals:
            proposals[key] = {
                "key": key,
                "value": text if key in ("domain", "intent") else [text],
                "citations": [citation],
            }
        elif isinstance(v := proposals[key]["value"], list) and text not in v and len(v) < 3:
            v.append(text)
            proposals[key]["citations"].append(citation)
        if (
            key != "scope_out"
            and "relationships" not in proposals
            and not terms(text) & {"never", "not", "no", "if", "unless", "must", "should"}
            and (relation := _RELATION.fullmatch(text))
        ):
            proposals["relationships"] = {
                "key": "relationships",
                "value": [{"from": relation[1], "to": relation[3], "hint": _REL_HINTS[relation[2]]}],
                "citations": [citation],
            }
    gaps = []
    for key, label in (("intent", "intended outcome"), ("scope_out", "exclusions"), ("principles", "governing rules")):
        if key not in proposals and not answers.get(key):
            gaps.append(f"No explicit {label} identified in the inspected passages.")
    if len(docs) == 1 and docs[0].kind == "repo":
        gaps.append("No secondary text document was selected from the available listing and README links.")
    question = _question(claims, answers, focus, wanted, docs[0], gaps)
    return {"proposals": list(proposals.values()), "gaps": gaps}, question


def _question(
    claims: list[tuple[Passage, str, str]],
    answers: dict,
    focus: str,
    wanted: set[str],
    first: Document,
    gaps: list[str],
) -> str:
    for p, key, text in claims:
        opposite = {"scope_in": "scope_out", "scope_out": "scope_in"}.get(key, "")
        for saved in answers.get(opposite, []) if opposite else []:
            if isinstance(saved, str) and terms(saved) and len(terms(saved) & terms(text)) * 2 >= len(terms(saved)):
                direction = "outside" if opposite == "scope_out" else "inside"
                return f'Your interview puts "{saved}" {direction} scope. {p.doc.name} says "{text}". Which boundary applies here?'
    substantive = [(p, k, t) for p, k, t in claims if k != "domain"]
    matched = [(p, k, t) for p, k, t in substantive if wanted & terms(t + " " + p.section)]
    if wanted and not matched:
        gaps.append(f'No passage explicitly addressed the requested focus: "{focus[:140]}".')
        nearest = substantive[0][2] if substantive else first.name
        return f'I did not find "{focus[:140]}" in the selected passages. Does "{nearest[:200]}" relate, or which document should describe it?'
    if not substantive:
        gaps.append("No substantive text beyond the title was identified.")
        return f'What example of the work described by "{claims[0][2] if claims else first.name}" could establish its scope?'
    p, key, text = (matched or substantive)[0]
    ask = {
        "intent": "What observable result would tell you that this purpose was met?",
        "principles": "When would this rule apply, and is there an exception the graph should represent?",
        "scope_in": "Which part of that responsibility should the graph represent first?",
        "scope_out": "Where does the in-scope work hand off to this excluded work?",
        "focal_points": "Which participant or event in that description should the graph track?",
    }[key]
    if r := _RELATION.fullmatch(text):
        ask = f'Which example would show how "{r[1]}" {r[2]} "{r[3]}" in your domain?'
    elif wanted and "optional" in terms(text):
        ask = f'For "{focus[:120]}", what changes in practice when that optional part is absent?'
    elif wanted:
        ask = f'For "{focus[:120]}", {ask[0].lower()}{ask[1:]}'
    return f'{p.doc.name} says "{text}" {ask}'


def inspect_source(args: dict, answers: dict) -> dict[str, Any]:
    """Inspect supplied text or pinned public docs; never call a model, execute the source or change answers."""
    if not isinstance(args, dict) or set(args) - {"kind", "locator", "text", "focus"}:
        raise KnowledgeCreationError("Supply a source kind, locator and optional focus; files require text.")
    locator, kind, focus = args.get("locator"), args.get("kind"), args.get("focus", "")
    if not isinstance(locator, str) or not isinstance(focus, str) or len(focus) > 480:
        raise KnowledgeCreationError("Supply a source locator and a focus of at most 480 characters.")
    if kind == "repo":
        if "text" in args:
            raise KnowledgeCreationError("A repository source must be read from GitHub. Use file for pasted text.")
        docs = repository(locator, focus)
    elif kind == "file":
        if (
            not locator.strip()
            or not locator.isprintable()
            or len(locator) > 200
            or re.search(r"[/\\:#]", locator)
            or locator in {".", ".."}
        ):
            raise KnowledgeCreationError("Supply only the selected file's display basename, never a path or URL.")
        text = args.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 16384 or "\x00" in text:
            raise KnowledgeCreationError("Supply non-empty file text up to 16 KiB, not a path or binary data.")
        try:
            body = text.encode("utf-8")
        except UnicodeError:
            raise KnowledgeCreationError("Supply valid UTF-8 file text.") from None
        if len(body) > 16384:
            raise KnowledgeCreationError("Supply at most 16 KiB of UTF-8 file text.")
        docs = [Document("file", locator, f"{locator}@sha256:{hashlib.sha256(body).hexdigest()}", text)]
    else:
        raise KnowledgeCreationError("Choose a public repo or a file supplied as text.")
    seed, question = _evidence(docs, focus.strip(), answers)
    return {
        "seed": seed,
        "question": question,
        "inspected": [d.locator for d in docs],
        "method": "Deterministic extraction from selected text; ranked by focus, section and existing answers. No model or code execution.",
    }
