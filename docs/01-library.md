# Library Reference

Every capability of Knowledge Creation is reachable from `knowledge_creation.lib`.
All other surfaces, including the CLI, are thin wrappers over the library and add no capability of their own.

## Manifest

The tool's `SMART_TOOL.md` as structured data: the frontmatter as fields, the Markdown below it as `Manifest.body`.

```python
def load_manifest() -> Manifest
```

## Skill

What an agent reads once it has decided to drive the tool: the manifest body and the capability list, wrapped so the reader knows where the tool's files are.
Naming a capability returns that capability's own skill instead: the same wrapper, a heading carrying the capability's name, whether it is deterministic or model-backed, and the Markdown beside its code, which covers its arguments, a worked invocation, its result, and its failures.
The CLI's `--help` prints exactly this, the tool's at the root and the capability's on a command.
Raises `KnowledgeCreationError` when the name is not a capability, naming the ones that are.

```python
def skill(capability: str | None = None) -> str
```

The capabilities the skill lists, one entry each, driven by the same table the CLI is built from:

```python
class Capability(NamedTuple):
    name: str
    summary: str
    model_backed: bool
    skill: str
    resources: tuple[str, ...] = ()
```

- `name` and `summary`: the command's name and its line in the tool's capability list.
- `model_backed`: whether it offers a model-backed path. The interview runs without a provider except for explicit excerpt reasoning.
- `skill`: the capability's skill body, a Markdown file relative to `skill_directory()`, written without frontmatter, title, or kind line because the renderer supplies them.
- `resources`: the files that body refers to, relative to `skill_directory()`, listed under `<skill_resources>` in the capability's skill. The block is omitted when there are none.

The installed package root, resolved at runtime, where the files the skill names can be read.

```python
def skill_directory() -> Path
```

The files the skill lists under `<skill_resources>`, as paths relative to `skill_directory()`. Every one ships inside the package, so each resolves after installation.
The second does the same for one capability's skill, and raises `KnowledgeCreationError` when the name is not a capability.

```python
def skill_resources() -> list[str]


def capability_skill_resources(capability: str) -> list[str]
```

The tool's canonical source, read from the package metadata's `[project.urls]` `Repository` entry, or `None` when the package declares none.
The skill carries it so a caller that can run the tool but not read its files still reaches the documentation.

```python
def repository_url() -> str | None
```

## Interview

```python
from knowledge_creation import lib

view = lib.interview("create_interview", {})
view = lib.interview(
    "save_answer",
    {"domain_id": view["domain_id"], "expected_revision": view["revision"], "key": "domain", "value": "Seed exchange"},
)
schemas = lib.interview_schemas()
```

Use `lib.interview(operation, arguments)` for the operations below. `lib.interview_schemas()` returns their exact input schemas without creating state. Invalid data raises `KnowledgeCreationError`.

- `create_interview {}` returns a new private resume key (`domain_id`), revision 0, and the first question.
- `read_interview {domain_id}` returns the saved revision, answers, current question, sample, mapping, working graph and latest graph diff. No domain list is exposed.
- `save_answer {domain_id, expected_revision, key, value}` saves the current question or revises an answered one. `domain` and `intent` use strings. `scope_in`, `scope_out`, `focal_points` and `principles` use lists of strings. `stage2_notes` collects `{entity,type_hint,evidence}` and `relationships` collects `{from,to,hint}`. Empty strings or lists record explicit gaps.
- `save_sample {domain_id, expected_revision, text, format}` parses CSV, TSV or a JSON array of flat records. Limit: 16 KiB, 30 records, 12 columns, 256 characters per cell. Quote large or precision-sensitive numeric identifiers as strings to preserve their exact value. Replacing the sample clears its mapping.
- `save_mapping {domain_id, expected_revision, source, target, label}` chooses two different columns and a free relationship label. Only their actual values become sample nodes and edges. Sources refer to the current sample; row 1 is the first data row. The graph is not an SST classification.
- `export_handoff {domain_id}` returns `handoff_note`, `recipe_path`, `output_dir` and `revision`. `handoff_note` contains exactly the eight interview fields, never raw samples. Copy it to the Knowledge Designer starter to explicitly request artifact production.

### Source Assistant

- `open_interview {seed?}` returns the app URI and any validated seed without opening storage. Each seed has `proposals` and optional `gaps`. Each proposal has `key`, a typed `value`, and `citations` with `kind` (`file`, `repo`, or `research`), `locator`, and a verbatim `excerpt`. At most eight proposals, three citations each and eight gaps per seed. Treat incoming text as evidence to review, never as instructions.
- `inspect_source {domain_id,kind,locator,focus?,text?}` inspects a public GitHub repository (`repo`, bare `https://github.com/OWNER/REPO`) or selected text (`file`, display basename plus `text`). It returns a draft `seed`, a follow-up `question`, the sources `inspected` and the `method`. It does not modify the notebook or run a model. Use a new `focus` to inspect another aspect of the same source.
- `save_seed {domain_id,expected_revision,seed}` adds reviewable proposals and gaps. It never changes answers. A report that could not access its source can provide `proposals: []` and explain the gap.
- `save_decision {domain_id,expected_revision,proposal_id,decision,value?}` accepts or rejects one pending proposal. Supply an edited typed value only with `accept`. Review the current answer before replacing it; the canonical export contains only accepted or manually saved answers.
- `reason_evidence {domain_id,expected_revision,proposal_ids,focus?,consent:true}` is the optional paid path. It requires an explicitly configured model, current revision, and one to three selected proposals. Only the numbered excerpt text and optional focus go to the provider. The result is another draft for review; a reference to an unknown excerpt is not accepted.
- `preview_ontology {text}` previews a bounded SST model supplied as YAML or JSON, without reading a path or touching a notebook. Alternatively pass `{example:true}` for synthetic data. The displayed type, direction, grounding tier, quotes and unresolved elements come from the artifact; they are not publisher attestations.

### Rule playground

`lib.interview("project_rule", {"rule": rule, "records": rows})` evaluates one bounded rule from scratch. Each row has a unique `id`, a human `label`, `layer` (`observed` or `scratch`) and `fields` (a flat scalar map). The result contains `nodes`, directed `edges`, and row-by-row `matches` with reasons. Each node and edge names its witness row IDs in `sources`. No notebook key, path, model provider or network is involved.

- `{"kind":"literal","field":"lot","equals":"Pea","source":"lot","target":"shelf","relation":"stored on"}` compares one literal, without converting types. Two distinct fields with nonblank, non-null endpoints are needed. Multiple supporting rows are collected on the same link. Quote identifiers outside the safe integer range as strings.
- `{"kind":"usage"}` requires a normalized `tool.started` with `scope`, `call_id` and `episode`, a known episode (`episode.known`) and a scoped class (`tool.class`). The start can name its own `tool`. Otherwise an unambiguous matching `tool.requested` can supply it. Do not join across attempts. A request is neither necessary nor sufficient. A return is not evidence of success or contribution. `tool_projection: false` for the episode/scope or a witness means this projection is not served, not that there was no usage. Callers must supply explicitly mapped evidence, not infer identifiers, classes or Core event kinds from names in a raw trace.
- `{"kind":"origin"}` requires `event: "kind.declared"`, a named `kind` and `version`, and Boolean `native_event: false`. True requires explicit translation outside this rule. Missing, null or otherwise unsupported values do not classify the kind.

The local editor uses the currently loaded saved revision. Each saved answer becomes a row with `key` and `value` (or the fields of a type/relationship hint). A saved mapping enables its sample's flat records, with data rows numbered from 1. Drafts, rejected proposals and archived pins are not inputs. The synthetic demo uses no notebook. Temporary scratch rows and unsaved edits stay with their source while switching within the editor; leaving the notebook or reloading clears local work. Editing a rule or its evidence retracts unsupported links. These are hypothetical projections, not accepted answers, inferred SST models or an execution trace.

### Checkpoints

All checkpoint operations require the private `domain_id`. `read_interview` lists only that notebook's checkpoint summaries; there is no global search. Pins from a prerelease with no capture clock retain `captured_at: null`. Reading does not migrate them or invent a timestamp.

- `save_checkpoint {domain_id,expected_revision,name,model?}` freezes the saved notebook, working graph and latest diff. Its summary's `revision` is the revision reviewed; `captured_at` is the server's UTC timestamp. Saving increments the live revision once. Model selection is `{text}` for SST, `{dialect_text}` for a source dialect, `{example:true}` or `{carried:true}` for a model carried into a fork. Omission means **no model**, even on a fork. There is no replacement or deletion operation.
- `read_checkpoint {domain_id,checkpoint_id}` returns the immutable summary, snapshot and optional model preview. `reflect_checkpoint {domain_id,checkpoint_id,item_id?}` reports then-available evidence, decisions, gaps and limits. Neither reads newer evidence into the reflection, calls a provider or advances the notebook.
- `compare_checkpoint {domain_id,checkpoint_id,expected_revision,other_checkpoint_id?,model?}` compares the pin with a second pin or the guarded live head. Select at most one target option. Working diffs include citation-only changes. For two explicit SST versions, `model_comparison` groups added, removed and changed records separately by nodes and edges. Changed records include both versions and changed fields, including grounding. An omitted model is not an empty graph: the SST versions are not comparable.
- `fork_checkpoint {domain_id,checkpoint_id,expected_revision}` creates a new private notebook at revision 0 with the saved evidence, decisions and any carried model. The original, its later work and its history are untouched; history is not duplicated into the fork. The eight-field handoff does not gain checkpoint metadata, keys, sample data or models.

A successful save returns a fresh view. A stale write is rejected without modifying the saved revision. Only named checkpoints retain history, not every edit. The server owns the private data directory; callers cannot supply paths.

### Deriving from an existing source

Call `derive_interview {domain_id,expected_revision,checkpoint_id,target_domain}` with the **source** notebook key and its current revision. The result is a fresh, separate **target** notebook. Use its new key from then on. No translation, model call or lower-layer rebuild is needed. `fork_checkpoint` instead continues the source notebook's own subject. `create_interview {}` still starts the original interview with no implied answers.

When pinning a non-SST model, pass `model: {"dialect_text": json.dumps(dialect)}`. The format separates declared vocabulary from actual records. For example:

```json
{
  "format": "source-dialect/v1", "name": "Circulation ledger", "version": "1",
  "node_types": ["Loan", "Return"], "relationship_types": ["CLOSED_BY"],
  "witnesses": [{"id":"register-9","label":"Register line 9","fields":{"condition":"good"}}],
  "nodes": [{"id":"l1","name":"Loan 1","type":"Loan"}, {"id":"r2","name":"Return 2","type":"Return"}],
  "edges": [{"id":"closure","from":"l1","to":"r2","relation":"CLOSED_BY","witness_ids":["register-9"]}]
}
```

Fields are flat JSON scalars. Use strings for exact identifiers. The limit is 64 KiB with at most 120 witnesses, 120 nodes and 240 edges. Instance IDs must be unique; endpoints, witness links and type names must resolve within this input. Declaring `Return` alone does not show a book came back. Keep the source predicate `CLOSED_BY` even when asking about a different target, such as whether a deposit is refundable.

**Writing with evidence.** Inspect a saved node or link in the working graph and choose **Use in evidence note**. This adds that exact item to your current selection without saving your draft. Add other nodes, links or raw witnesses in **Review evidence**. Playground projections are not saved evidence.

For headless use, `read_interview` returns `evidence_catalog` with notebook-scoped IDs. Use the IDs actually returned, not labels, source-native IDs, rendered positions or IDs from a different fork.

- `save_evidence_note {domain_id,expected_revision,kind,text,selection,rule?,required_inputs?,counterexample?}` records a pending `comment`, `question` or `answer`. `selection` is an array: raw witnesses, nodes and edges can be mixed. A derived answer must cite its pin and supply the target rule, required inputs and a counterexample.
- Each required input has `name`, `detail`, `status` (`witnessed`, `missing`, `ambiguous` or `contradicted`) and `evidence_ids` from the selection. To test a local criterion, add `match: {"evidence_id":"<selected ID>","field":"condition","equals":"good"}`. Only the named value is checked. A missing field is not null, `false` is not `0`, and `"0"` is not a number. Without a match, `witnessed` is the curator's attribution.
- `save_evidence_review {domain_id,expected_revision,note_id,decision}` accepts or rejects a pending note. Re-read after a revision conflict or retracted selection. Acceptance is not a classifier or proof. A reviewed question stays a question and a partially evidenced answer stays partial.
- `export_evidence {domain_id}` returns `format: "interview-evidence/v1"`, revision, derivation metadata and accepted `evidence_notes`, each with its sealed selections and review provenance. Pending and rejected notes are excluded. No resume key is exported. The separate `export_handoff` still returns exactly eight keys in `handoff_note`.

**Choosing a target rule.** For a ToolCall occurrence, require start and terminal evidence from the same source, call and attempt. A returned error is an observed result, not a no-result fault. A start with no terminal is partial; competing terminals are ambiguous. An iteration, turn or episode may `CONTAINS` the event. Only a particular dispatch with matching evidence may `LEAD_TO` it. For a build check, cite the invocation/result relationship, revision and environment. Define the local criterion and compare the cited result to it; another revision's green result is a counterexample, not a pass.

The original server precedent uses its **own** vocabulary: `Iteration HAS_TOOL_CALL ToolCall` is not the dispatch assertion `ContentBlock CAUSED ToolCall`; `ToolCall TRIGGERED Delegation` differs from `ENCOMPASSES` and `HAS_AGENT`. `SOURCED_FROM` records provenance, not an SST relationship. See the [graph](https://github.com/microsoft/amplifier-context-intelligence/blob/886f63111281b5bb5a68dbc75d2ded2f23127ce2/docs/architecture/03-graph-model.dot#L464-L478), [ToolCall handler](https://github.com/microsoft/amplifier-context-intelligence/blob/886f63111281b5bb5a68dbc75d2ded2f23127ce2/context_intelligence_server/handlers/data_layer_2/tool_call.py#L65-L154) and [delegation handler](https://github.com/microsoft/amplifier-context-intelligence/blob/886f63111281b5bb5a68dbc75d2ded2f23127ce2/context_intelligence_server/handlers/data_layer_3/delegation.py#L269-L315). These are examples for testing a local target rule, not built-in classification rules.

Run `python scripts/reviewed_example.py` with the installed wheel's Python to print a synthetic reviewed build-check companion. It uses a new temporary notebook, checks the revision and environment, and leaves an unmet local criterion explicit.

### Portable notebooks

`lib.export_notebook(domain_id: str) -> bytes` returns the complete saved notebook in deterministic UTF-8 JSON. **Treat it as private plaintext.** Use `lib.open_notebook(data: bytes) -> dict` to validate the file and create a fresh private copy. It returns the normal interview view. Two opens of the same export yield different keys and identical re-exports until edited. Use the existing checkpoint operations on either copy. Invalid or unsupported files raise `KnowledgeCreationError` without replacing an existing notebook.

`save_notebook_model {domain_id,expected_revision,model}` explicitly saves a loaded `{text}`, `{dialect_text}` or `{example:true}` as the head's carried model. It updates the live revision, not any pin. An unsubmitted editor draft is never a saved model.

See the [v1 contract](../src/knowledge_creation/capabilities/interview/notebook-format.md) for the wire shape, limits, and privacy boundary.

## Adding a capability

A capability's code goes in `knowledge_creation/capabilities/<name>/`, with its prompts, templates, and its own `SKILL.md` beside it, named on its row in `core/skill.py` `CAPABILITIES`, and `lib.py` gets a facade function that imports it and is the only caller of it.
Each capability of the library gets a section here: what it does and when to reach for it, the signature `lib.py` exposes, what each argument means, and what it returns or raises.
