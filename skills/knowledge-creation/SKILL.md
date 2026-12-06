---
name: knowledge-creation
description: >-
  Find, install and use the Knowledge Creation Smart Tool to interview a domain expert
  from scratch or derive a new domain from a checkpoint. Use it to curate Semantic
  Spacetime (SST) evidence, compare notebook versions or resume an interview. It does
  not classify an ontology or publish a model.
metadata:
  repository: https://github.com/colombod/amplifier-smart-tool-knowledge-creation
---

# Knowledge Creation

## Find and install

1. Search the [Smart Tools catalog](https://github.com/microsoft/amplifier-smart-tools-catalog/tree/main/tools) for `knowledge-creation`. Check its source pointer and the upstream `smart-tool.json` and `SMART_TOOL.md` at the same revision. If no listing is visible, say so; the [upstream repository](https://github.com/colombod/amplifier-smart-tool-knowledge-creation) is a separate install path. Catalog presence and installing this skill do **not** install the executable.
2. In Amplifier Unified, use **Smart Tools** to inspect and install the reviewed Git source, connect the local stdio server, and search its tools for `open_interview`. For another MCP Apps host, register `knowledge-creation-mcp` with no arguments, using its absolute path if needed. Use a trusted personal host. Only `open_interview` is exposed to the chat agent.
3. For CLI use, install with `uv` and Python 3.13 or later. Replace `REVIEWED_REF` below with the tag or full commit you inspected. Then run the checks; none requires credentials or creates a notebook.

```sh
uv tool install --python 3.13 'knowledge-creation @ git+https://github.com/colombod/amplifier-smart-tool-knowledge-creation.git@REVIEWED_REF'
knowledge-creation --version
knowledge-creation manifest
knowledge-creation interview --help
knowledge-creation interview --schemas
```

## Choose the right workflow

- **Start from scratch:** call `open_interview` with `{}`. Ask what decision the model should help the user make. Start with the user's answers, selected text, a small table or a focused public repository. If a Research Smart Tool is available, bring verbatim passages and locators as proposed evidence, not accepted answers. Research and model credentials are optional.
- **Derive a different domain:** name the target and choose a named pin in the source notebook. A derivation treats source records, nodes and directed edges as witnesses; it does not turn source vocabulary into target facts. Record the proposed target rule, required inputs, missing witnesses and a counterexample. Ask the curator to accept or reject the note. For the **same** domain on a different path, fork the pin instead.
- **Compare or resume:** pin the saved revision before changing a mapping or decision. Compare two pins, or a pin against current work. In 0.6.0 and later, **Download notebook** saves the current state and its pins in a `.sst-notebook.json` file; **Open notebook** makes an independent copy without changing the original. A local resume key instead opens the same live notebook on the same server. Keep that key out of chat, examples and Git.
- **Hand off:** export the eight-field discovery handoff for the Knowledge Designer bundle. Export accepted evidence separately when needed. Do not substitute a whole notebook for either export: notebooks are plaintext and include pending and rejected notes as well as source excerpts.

Read `knowledge-creation interview --help` for the installed version's operations, inputs and failure remedies. If a notebook operation is absent, check `--version` rather than modifying the JSON or overwriting an existing notebook. Native inspection needs no provider. Model reasoning is optional; show the selected excerpts and get consent before a potentially billable call.
