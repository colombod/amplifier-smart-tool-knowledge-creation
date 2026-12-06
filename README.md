# Knowledge Creation Smart Tool

Curate evidence before Semantic Spacetime (SST) design. Start an interview from scratch or derive a new domain from a named checkpoint. For final ontology design, hand the evidence to [Knowledge Designer](https://github.com/colombod/amplifier-bundle-knowledge-designer); for document publishing or general graph storage, use a publishing tool or graph database instead.

This is a [Smart Tool](https://github.com/microsoft/amplifier-smart-tools) which is a library with a thin CLI over it.

## Installation

Prerequisites:
- [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.13 or later.
- Optional agent instructions: `npx skills add microsoft/amplifier-smart-tools` installs the **shared discovery skill**. `npx skills add colombod/amplifier-smart-tool-knowledge-creation --skill knowledge-creation` installs [this tool's interview, comparison and resume guide](skills/knowledge-creation/SKILL.md). Neither installs the executable.

To get started:

```bash
# Replace REVIEWED_REF with the release tag or full commit you inspected.
uv tool install --python 3.13 'knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@REVIEWED_REF'
# Provider-free checks; these do not create a notebook.
knowledge-creation --version
knowledge-creation manifest
knowledge-creation interview --schemas
```

To use it as a library:

```bash
uv add "knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@REVIEWED_REF"
```

To update a pinned installation, inspect the next release or full commit and run:

```bash
uv tool install --reinstall --python 3.13 'knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@NEW_REVIEWED_REF'
```

To uninstall:

```bash
uv tool uninstall knowledge-creation
```

## Run the visual interview

In Amplifier Unified, open **Smart Tools** and search the catalog for `knowledge-creation`. If listed, inspect its repository, revision, manifest and install instructions before installing; connect the installed local stdio server, then find and open `open_interview` with `{}`. A listing is not an installation. If the listing is absent, use the reviewed Git source above and connect the local executable as below. Private source requires repository access.

Configure a trusted local MCP Apps host with the installed `knowledge-creation-mcp` executable, no arguments, and stdio transport. For isolated registrations set `KNOWLEDGE_CREATION_HOME` to a dedicated, absolute, owner-only directory in the **server environment**. The host must be able to execute the binary and display MCP Apps.

```json
{"command":"knowledge-creation-mcp","args":[]}
```

Open `open_interview` with `{}`. Choose how to start:

- **From scratch:** Begin with your own domain and its questions. You can bring the sources below, paste a small sample, or start with no data.
- **From a pin:** Name the target domain first, then choose a named checkpoint using the source notebook's private key. This opens a separate target notebook. Its source vocabulary, example instances and relationships remain source evidence, not prefilled target answers. A fork, in contrast, continues the same work from a pin.

In either path, select raw inputs, nodes and edges together and attach a comment, clarification question or written answer. Submit the note for review, then accept or reject it. For a derived answer give the target rule, required inputs with witnesses or gaps, and a counterexample. Acceptance records what the curator decided; it does not change a partial answer into a proven conclusion. Export these notes with **reviewed evidence**, not by adding a ninth field to the recipe handoff.

For a from-scratch interview, optional sources include:

- **Public repository:** Enter `https://github.com/OWNER/REPO` and a focus. The assistant reads commit-pinned documents, ranks passages, and proposes answers with exact excerpts and a follow-up question. Change the focus to inspect again. It cannot read private repositories using your GitHub login.
- **Selected document:** Choose a small UTF-8 text file, or paste its text. Only the displayed name and text are submitted. The server does not read your filesystem.
- **Chat-first research:** In a trusted chat, ask the research tool to inspect primary sources. Have the host call `open_interview` with a cited `seed`, or paste the returned seed into the notebook's source assistant. A report summary is not source evidence. An unavailable source belongs in `gaps`. On a fresh seeded launch you can resume the original notebook before adding the proposals. Never send its private ID to chat.

Inspect each draft, queue it for review, then edit, accept or reject individual proposals. **Queuing does not change answers.** You can add more sources to the same notebook. Source inspection is extractive, not a hidden model call. Optional model reasoning requires a dedicated server-side `KNOWLEDGE_CREATION_OPENAI_MODEL` and `KNOWLEDGE_CREATION_OPENAI_KEY`. Select one to three proposals and review the exact outgoing excerpts and focus before consenting to one potentially billable call. No ambient host credentials are used.

The working graph shows saved answers and mapped samples. To try a mapping, paste these synthetic records, save, then select `packet` as source, `shelf` as target and `stored on` as label. Click a node or edge to see its source. Change the target to `tray` and inspect what changed.

```csv
packet,shelf,tray
Pea,A,Blue
Bean,A,Green
```

After review, explicitly export the eight-field note. In the Knowledge Designer starter ask to run `@knowledge-designer:recipes/domain-discovery.yaml` with the JSON object as `handoff_note` and `output_dir` set to `discovery`. This is the bundle's agent-backed step, not an action performed by the app. The app neither classifies nor publishes models.

**Already have an SST model?** Open the ontology preview and supply the bundle's `sst-model.yaml` content, or try the separately labeled synthetic example without a notebook. Inspect node types, relationship direction and reported grounding. This is a read-only view of supplied classifications, not validation, approval or an import into your answers.

**Want to test a rule?** Open **Rule playground** in the notebook, or **Try the synthetic rule playground** from the start screen. Choose **Build a relationship** to connect two fields when a third equals a value. The preview uses saved answers and the current mapped sample, not pending proposals. Inspect a link for its rule and witnesses, or open **Inspect evidence and nonmatches** to see what was missing.

You can also select a relationship in **SST ontology** and test a rule with that name. Only the name is copied. You supply the matching condition and fields; the artifact is not executed.

In the synthetic demo, the request and return do not prove the episode used the tool. Add the suggested `tool.started` scratch row, select the new link and inspect the four witnesses. Remove that row and the link disappears. This is a local experiment: it never edits the notebook, a pin or the export. It does not run arbitrary SST models.

**Pin a point in the interview.** Choose **Pin or review**, name the checkpoint and pin the saved revision. If a model is previewed, choose **Include** or **Exclude** before saving. The history shows the revision you reviewed, the server's UTC capture time and whether the model was included. Unsubmitted edits aren't pinned.

Open a checkpoint to inspect its answers, graph, sample rows and source decisions as they were then. **Reflect** reads only that evidence, without a provider. **Compare** shows what was added, removed or changed against another pin or the current notebook. SST comparisons require a model on both sides; check the box to compare against a current preview. A changed definition or mapped row does not establish that an activity ran.

**Return to current notebook** leaves the live work as it was. To try a different path, choose **Continue in a new notebook** and confirm. Keep both private IDs: the new notebook starts from the pin, and the old ID still opens the original at its latest revision.

**Take a notebook with you.** Choose **Download notebook** for a `.sst-notebook.json` file. It contains the saved head and all pins, not just the eight-field handoff. It is **local plaintext**, including pasted sources, model text, and pending and rejected material. Review it before putting it in version control. **Open notebook** reads a file into a new private notebook each time; the original stays untouched. If the host blocks file access, use the text fallback or the [local CLI](docs/02-cli.md#portable-notebook-files). Try the [synthetic library notebook](src/knowledge_creation/capabilities/interview/examples/library-returns.sst-notebook.json).

**Storage:** The 32-character resume key grants access to that interview on the same server. Keep it private. On Unix the default store is `$XDG_DATA_HOME/knowledge-creation` or `~/.local/share/knowledge-creation`; on Windows it is under `%LOCALAPPDATA%`. One SQLite file per domain, no searchable domain list. Use a separate private directory per trusted user or workspace. Server data is local, not encrypted. **Use a trusted personal MCP host.** The host sees the resume key and submitted data; Unified can retain app-call arguments and results in shared Smart Tools operation history. App visibility is not an access-control boundary against another user of that host. Do not enter sensitive material on a shared installation. To retire an interview, its owner can remove its corresponding database while the server is stopped. Browser and MCP arguments never select a path.

## Interface

```bash
# Print the tool's manifest as JSON
knowledge-creation manifest
```

See the [CLI reference](docs/02-cli.md) for every flag and the [library reference](docs/01-library.md) for the Python surface.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for details on how to set up your development environment.
