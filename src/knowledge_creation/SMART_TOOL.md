---
smart_tool_format: 1
name: knowledge-creation
version: 0.5.0
description: >-
  Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph
use_cases:
  - >-
    Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph
  - >-
    Inspect public GitHub documentation or selected text, review cited proposals, and ask for a focused follow-up
  - >-
    Pin the interview and its graph, compare the evidence across revisions, or continue separately from a checkpoint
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

Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph.

**The library is the tool.** `knowledge_creation.lib` holds every capability. The CLI is a thin
wrapper over it, so anything you can do from the shell you can also do from Python.

## When to reach for it

- Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph.

For people, call `open_interview` on the `knowledge-creation-mcp` stdio server. Use `{}` to start without evidence, or pass a `seed` with proposals backed by **verbatim source passages** and specific locators. A URL or research report summary alone is not a passage. Never request a private resume key in chat. The app can retrieve scoped public documentation, inspect a selected text file, and review imported evidence in the same notebook. Only this launcher is model-visible. The library and CLI expose the same operations for automation.

## Before writing code

Every capability has its own skill. Read `knowledge-creation <command> --help` before calling it: it
carries the arguments, a worked invocation, the result, and the failures. Do not fill gaps
from memory. The library source beside this file, `lib.py`, carries the signatures. The
repository's `docs/01-library.md` and `docs/02-cli.md` carry the rest.

## Install

```bash
# as a CLI
uv tool install git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation

# as a library, from another project
uv add "knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation"

# once, without installing
uvx --from git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation knowledge-creation --help
```

Verify with `knowledge-creation manifest`, which needs no credentials. To upgrade, run
`uv tool upgrade knowledge-creation`.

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
