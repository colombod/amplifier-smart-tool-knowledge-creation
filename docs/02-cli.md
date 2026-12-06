# CLI Reference

The CLI is a thin wrapper over the [library](01-library.md): one command per capability, taking the same arguments under the same names, and doing nothing the library does not. 
What each argument means and what a capability returns or raises is documented there. This page covers only what the CLI adds: the invocation shape, and what reaches stdout, stderr, and the exit code.

Results go to stdout and diagnostics to stderr. A failure the library can name prints its message to stderr and exits 1; a bad invocation exits 2.

`knowledge-creation --version` (or `-V`) prints the distribution name and its installed version.

## Help

```
knowledge-creation -h                 terse summary for a person: the commands, a line each
knowledge-creation --help             the tool's skill, written for an agent driving it
knowledge-creation <command> -h       terse summary of one command: its arguments and defaults
knowledge-creation <command> --help   that command's skill, written for an agent about to call it
```

`--help` on the tool prints what `lib.skill()` returns and on a command what `lib.skill("<command>")` returns; the CLI adds nothing of its own.

## knowledge-creation manifest

```bash
knowledge-creation manifest
```

`lib.load_manifest()`, printed as JSON.

## knowledge-creation interview

`knowledge-creation interview --schemas` prints all input schemas. `knowledge-creation interview OPERATION` reads one argument object on stdin (empty input means `{}`) and prints the returned JSON. Source inspection and review operations are described in the [library reference](01-library.md#source-assistant). Do not put private keys or answers in command arguments.

For a headless rule preview, pipe the [rule and records](01-library.md#rule-playground) into `knowledge-creation interview project_rule`. Its output is JSON and it does not open an interview.

For a target-first interview, pipe the source key, revision, pin ID and target name to `knowledge-creation interview derive_interview`. Read [Deriving from an existing source](01-library.md#deriving-from-an-existing-source) for the dialect format, mixed evidence selection, review and separate export.

### Portable notebook files

```bash
# private-key.json contains {"domain_id":"..."} locally. Do not put the key on the command line.
knowledge-creation interview export_notebook --file study.sst-notebook.json <private-key.json
knowledge-creation interview open_notebook --file study.sst-notebook.json
```

The first command creates a **new** plaintext file, warns on stderr, and reports the byte count on stdout. The second reads the local file and prints a fresh view including its **new private resume key**. Both support full multi-pin notebooks without passing a large JSON argument through stdin. Paths are used by the local CLI only, never by the MCP server.

## MCP stdio

`knowledge-creation-mcp` takes no arguments and serves the same operations. Only `open_interview` is model-visible. It reads and writes newline-delimited MCP JSON-RPC on stdio; it does not listen on a network port. Use the interactive App in a compatible MCP host, not the CLI terminal, for the visual interview.

## Adding a command

Each command gets a section here: the invocation shape with its options and defaults, which library function it calls, and what it prints and exits with. Argument meanings belong in the library reference, not here.
