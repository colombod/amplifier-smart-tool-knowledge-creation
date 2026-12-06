---
smart_tool_format: 1
name: knowledge-creation
version: 0.6.0
description: >-
  Curate evidence before Semantic Spacetime (SST) design. Use this for domain interviews, not final ontology generation, document publishing or general graph storage.
use_cases:
  - >-
    Start a domain interview from scratch and trace proposed relationships back to sample records
  - >-
    Inspect public GitHub documentation or selected text, review cited proposals, and ask for a focused follow-up
  - >-
    Pin the interview and its graph, compare the evidence across revisions, or continue separately from a checkpoint
  - >-
    Download a complete private notebook file and open an independent copy, preserving its pins and decisions
  - >-
    Test a relationship rule against saved evidence and see which witnesses support a hypothetical link
  - >-
    Derive a new target from a named source pin and review written answers, comments or questions alongside raw witnesses, nodes and directed edges
platforms:
  - linux
  - macos
  - windows
requires:
  - name: MCP Apps host
    purpose: Display and interact with the visual interview (not needed for CLI or library use)
    install: https://modelcontextprotocol.io/extensions/apps/overview
    optional: true
  - name: Knowledge Designer starter
    purpose: Run the agent-backed domain-discovery recipe after explicitly exporting a handoff
    install: https://github.com/colombod/amplifier-bundle-knowledge-designer
    optional: true
  - name: Dedicated OpenAI provider configuration
    purpose: Enable optional model reasoning over explicitly selected excerpts
    install: https://platform.openai.com/docs/api-reference/chat/create
    optional: true
---

Use this tool to curate evidence before Semantic Spacetime (SST) design. Its working graph shows what the evidence supports; it is not an approved ontology.

**The library is the tool.** `knowledge_creation.lib` holds every capability. The CLI is a thin
wrapper over it, so anything you can do from the shell you can also do from Python.

## When to reach for it

- Start an interview from scratch when the domain, vocabulary or relationships are still open. To investigate a different target domain, derive a notebook from a named source pin and test the proposed relationship against its witnesses.
- For final ontology design, export the discovery handoff to [Knowledge Designer](https://github.com/colombod/amplifier-bundle-knowledge-designer). For document publishing or general graph storage and queries, use a publishing tool or graph database instead.

For people, call `open_interview` on the `knowledge-creation-mcp` stdio server. Use `{}` to start without evidence, or pass a `seed` with proposals backed by **verbatim source passages** and specific locators. A URL or research report summary alone is not a passage. Never request a private resume key in chat. The app can retrieve scoped public documentation, inspect a selected text file, and review imported evidence in the same notebook. Only this launcher is model-visible. The library and CLI expose the same operations for automation.

## Before writing code

Every capability has its own skill. Read `knowledge-creation <command> --help` before calling it: it
carries the arguments, a worked invocation, the result, and the failures. Do not fill gaps
from memory. The library source beside this file, `lib.py`, carries the signatures. The
repository's `docs/01-library.md` and `docs/02-cli.md` carry the rest.

## Install

Requires Python 3.13 or later. In Unified's **Smart Tools**, search the catalog for `knowledge-creation`, inspect the source and revision if listed, install and connect the local stdio server, then open `open_interview` with `{}`. If unlisted, use the reviewed Git source below and register `knowledge-creation-mcp` (no arguments) in a trusted MCP Apps host.

`npx skills add microsoft/amplifier-smart-tools` installs the optional shared discovery skill. `npx skills add colombod/amplifier-smart-tool-knowledge-creation --skill knowledge-creation` installs [this tool's workflow guide](https://github.com/colombod/amplifier-smart-tool-knowledge-creation/blob/main/skills/knowledge-creation/SKILL.md). Neither installs the executable.

```bash
# Replace REVIEWED_REF with the inspected tag or full commit.
uv tool install --python 3.13 'knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@REVIEWED_REF'

# as a library, from another project
uv add "knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@REVIEWED_REF"

# once, without installing
uvx --from 'git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@REVIEWED_REF' knowledge-creation --help
```

Verify `knowledge-creation --version`, `knowledge-creation manifest` and `knowledge-creation interview --schemas` without credentials. To change a pin, repeat the install with `--reinstall` and the new reviewed ref.

## Prerequisites

No provider credentials are required for the interview or native source inspection. Public GitHub inspection requires HTTPS access. Optional model analysis requires a server operator to configure `KNOWLEDGE_CREATION_OPENAI_MODEL` and `KNOWLEDGE_CREATION_OPENAI_KEY`. Do not pass API keys in tool arguments.

Runs on Linux, macOS, and Windows.

## Straight and smart paths

Use native inspection to select passages and suggest answers without a model. For model-backed interpretation, the expert must separately select saved proposals, review the outgoing excerpts, and consent to one call. No full notebook or resume key is sent. Output is still a suggestion, not a verified conclusion.

## Output and failure contract

Results go to stdout, diagnostics to stderr. A failure prints a message naming what went
wrong and how to fix it, and exits non-zero: 1 for a failure the tool can name, 2 for a
bad invocation. Never treat an empty result as success.

## Choosing a surface

Import the library from Python. Shell out to the CLI from anything that cannot import
Python in-process: a shell script, a CI job, or an agent that can run commands but not
load a Python object. Both reach the same capabilities.
