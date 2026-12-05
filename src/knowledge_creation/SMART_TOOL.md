---
smart_tool_format: 1
name: knowledge-creation
version: 0.1.0
description: >-
  Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph
use_cases:
  - >-
    Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph
platforms:
  - linux
  - macos
  - windows
---

Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph.

**The library is the tool.** `knowledge_creation.lib` holds every capability. The CLI is a thin
wrapper over it, so anything you can do from the shell you can also do from Python.

## When to reach for it

- Interview a domain expert, revise the evidence, and explore how sample records become a proposed Semantic Spacetime graph.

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

Every capability is deterministic and needs only `uv`.

Runs on Linux, macOS, and Windows.

## Straight and smart paths

Every capability is deterministic and runs with no model provider configured.

## Output and failure contract

Results go to stdout, diagnostics to stderr. A failure prints a message naming what went
wrong and how to fix it, and exits non-zero: 1 for a failure the tool can name, 2 for a
bad invocation. Never treat an empty result as success.

## Choosing a surface

Import the library from Python. Shell out to the CLI from anything that cannot import
Python in-process: a shell script, a CI job, or an agent that can run commands but not
load a Python object. Both reach the same capabilities.
