# Contributing to Knowledge Creation

## Development Setup

### Prerequisites

Install:

- [Git](https://git-scm.com/)
- [uv](https://docs.astral.sh/uv/getting-started/installation/): Manages Python environments
- [prek](https://github.com/j178/prek): Used for precommit hooks. Recommended to install through PyPI/uv with `uv tool install prek`. Use `uv tool upgrade prek` to update it.

### Initial Setup

1. Clone this repository and change into it.

1. Run the development installation script (sets up the uv env, precommit hooks, and the `reference/` clones):

   ```bash
   uv run setup-for-dev.py
   ```

### Essential Development Commands

*Commands should be run from the repository root, unless otherwise specified.*

#### Precommit hooks

Setup precommit hooks:

```bash
prek install
```

Run precommit hooks manually:

```bash
prek run --all-files
```

#### Python Library Development

Create uv virtual environment and install dependencies:

```bash
uv sync --frozen --all-extras --all-groups
```

To update dependencies and the lock file:

```bash
uv sync -U --all-extras --all-groups
```

Lint code:

```bash
uv run ruff check --fix --config pyproject.toml
```

Format code (also formats code blocks in .md files):

```bash
uv run ruff format --config pyproject.toml
```

Type check:

```bash
uv run ty check .
```

Run tests:

```bash
uv run pytest
```

#### Installed app verification

Build with `uv build --wheel` and install that wheel into an empty environment. Verify the resource and interaction loop against its installed server, not the source checkout:

```bash
uv run --no-project scripts/browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp --chromium /absolute/path/to/chrome
uv run --no-project scripts/source_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp --chromium /absolute/path/to/chrome
uv run --no-project scripts/ontology_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp --chromium /absolute/path/to/chrome
uv run --no-project scripts/checkpoint_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp --chromium /absolute/path/to/chrome
uv run --no-project scripts/network_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp --screenshots DIR
uv run --no-project scripts/playground_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp --screenshots DIR
uv run --no-project scripts/evidence_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp
uv run --no-project scripts/notebook_browser_smoke.py --binary /absolute/path/to/knowledge-creation-mcp
```

The browser harness is development-only. It runs Chromium with an isolated MCP Apps host and real stdio calls. It does not register a server in Unified. To exercise the optional official SDK regression without changing the runtime dependencies, run `uv run --with mcp==2.3.0 pytest`.

The source and ontology checks use synthetic fixtures. To exercise retrieval over live HTTPS, explicitly pass `--public-repo https://github.com/microsoft/amplifier-smart-tools` to the source check. No browser test contacts a model. Use `--screenshots DIR` for local visual evidence.

#### References

`reference/` holds gitignored clones of the repositories worth reading while developing this tool. `uv run setup-for-dev.py` clones any that are missing.

#### Conformance

Run the spec's [conformance kit](https://github.com/microsoft/amplifier-smart-tools/tree/main/conformance) against this repository.
The outer `uv run` puts this project's `knowledge-creation` on `PATH` for the kit to invoke; the inner one runs the kit with its own inline dependencies:

```bash
uv run -- uv run --no-project https://raw.githubusercontent.com/microsoft/amplifier-smart-tools/main/conformance/run.py .
```
