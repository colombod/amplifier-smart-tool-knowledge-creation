# Knowledge Creation Smart Tool

Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph.

This is a [Smart Tool](https://github.com/microsoft/amplifier-smart-tools) which is a library with a thin CLI over it.

## Installation

Prerequisites:
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- (Optional) Install the Smart Tools skill so your agent knows about Smart Tools: `npx skills add microsoft/amplifier-smart-tools`

To get started:

```bash
# Install the tool
uv tool install git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation
# Check the install; needs no credentials
knowledge-creation manifest
```

To use it as a library:

```bash
uv add "knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation"
```

To update:

```bash
uv tool upgrade knowledge-creation
```

To uninstall:

```bash
uv tool uninstall knowledge-creation
```

## Run the visual interview

Configure a trusted local MCP Apps host with the installed `knowledge-creation-mcp` executable, no arguments, and stdio transport. For isolated registrations set `KNOWLEDGE_CREATION_HOME` to a dedicated, absolute, owner-only directory in the **server environment**. The host must be able to execute the binary and display MCP Apps.

```json
{"command":"knowledge-creation-mcp","args":[]}
```

Open `open_interview` with `{}`. **Start an interview** in the app, or resume with a private key. Save each answer and inspect the working graph alongside it. Review any saved answer to edit it. In the sample panel, paste records like the synthetic table below, save, then select `packet` as source, `shelf` as target and `stored on` as the label. Click a value or connection to see its source. Change the target to `tray` and inspect what changed.

```csv
packet,shelf,tray
Pea,A,Blue
Bean,A,Green
```

After review, explicitly export the eight-field note. In the Knowledge Designer starter ask to run `@knowledge-designer:recipes/domain-discovery.yaml` with the JSON object as `handoff_note` and `output_dir` set to `discovery`. This is the bundle's agent-backed step, not an action performed by the app. The app neither classifies nor publishes models.

**Storage:** The 32-character resume key grants access to that interview on the same server. Keep it private. On Unix the default store is `$XDG_DATA_HOME/knowledge-creation` or `~/.local/share/knowledge-creation`; on Windows it is under `%LOCALAPPDATA%`. One SQLite file per domain, no searchable domain list. Use a separate private directory per trusted user or workspace. Server data is local, not encrypted. **Use a trusted personal MCP host.** The host sees the resume key and submitted data; Unified can retain app-call arguments and results in shared Smart Tools operation history. App visibility is not an access-control boundary against another user of that host. Do not enter sensitive material on a shared installation. To retire an interview, its owner can remove its corresponding database while the server is stopped. Browser and MCP arguments never select a path.

## Interface

```bash
# Print the tool's manifest as JSON
knowledge-creation manifest
```

See the [CLI reference](docs/02-cli.md) for every flag and the [library reference](docs/01-library.md) for the Python surface.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for details on how to set up your development environment.
