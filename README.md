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

## Interface

```bash
# Print the tool's manifest as JSON
knowledge-creation manifest
```

See the [CLI reference](docs/02-cli.md) for every flag and the [library reference](docs/01-library.md) for the Python surface.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for details on how to set up your development environment.
