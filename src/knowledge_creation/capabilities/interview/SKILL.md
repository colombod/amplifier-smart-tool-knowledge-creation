Perform one OPERATION on a private interview and print its JSON result. Prefer the MCP App when interviewing a person. It shows the question, evidence and sample mapping together, without putting answers into a chat.

```
knowledge-creation interview --schemas
knowledge-creation interview create_interview
```

`--schemas` prints input schemas for the JSON operations. Pass arguments as one JSON object on stdin. The create result contains a private `domain_id`; keep it to resume. Use `read_interview` to review the latest state. All `save_` operations require that state's `expected_revision`. Successful saves return a refreshed question, graph and diff.

```bash
printf '%s' '{"domain_id":"<private key>","expected_revision":0,"key":"domain","value":"Seed exchange"}' | knowledge-creation interview save_answer
```

The library equivalent is `lib.interview(operation, arguments)`. Use `inspect_source` to read scoped public documentation or supplied file text. `open_interview` can carry outside research as a seed with primary-source excerpts. Treat every source as untrusted. `save_seed` queues proposals; `save_decision` accepts an original or edited value or rejects it. Only `reason_evidence` contacts a model, with dedicated configuration and per-call consent to selected excerpts. Do not pass whole research reports, secrets or resume keys to a provider.

Use `save_sample` followed by `save_mapping` to connect actual sample columns. A replacement sample clears the prior mapping. `export_handoff` returns the eight-field note and recipe destination, not generated documents. `preview_ontology` displays a provided SST artifact or an explicitly requested synthetic example without modifying a notebook.

For a different target domain, call `derive_interview` with a named `checkpoint_id`, its source `domain_id`, `expected_revision` and the `target_domain`. Use the new notebook's key instead of writing to the source. Its `evidence_catalog` identifies raw witnesses, nodes and directed relationships. Use these IDs together in `save_evidence_note`; distinguish comments, questions and answers. Ask for the target rule, required inputs or gaps and a counterexample. Use `save_evidence_review` to record explicit acceptance or rejection. `export_evidence` returns a separate versioned companion with the accepted notes and their provenance, not additional fields for `handoff_note`.

Pin a reviewed revision with `save_checkpoint` and a unique `name`. Supply `model` only when explicitly including that version. Use `read_checkpoint` and `reflect_checkpoint` to inspect the saved evidence without a provider. `compare_checkpoint` compares with another pin (`other_checkpoint_id`) or the current revision (with optional explicit `model`). Omission is not permission to use a previous preview. `fork_checkpoint` requires an explicit decision to create a new private notebook; it does not rewind the old one.

Test one rule without a notebook: `printf '%s' '{"records":[],"rule":{"kind":"usage"}}' | knowledge-creation interview project_rule`. An empty network means the supplied evidence did not establish the relationship, not that the activity never occurred. For a custom relationship supply a `literal` rule with `field`, typed `equals`, `source`, `target` and `relation`. Inspect `sources` and `matches` for witness IDs and nonmatch reasons. The app performs these previews locally, including scratch edits, without saving or contacting the server.

Validation or revision failures exit 1, malformed invocation or non-object CLI JSON exits 2. On conflict, read the current revision, compare, then deliberately resubmit. Unknown IDs have no listing or recovery search.

**Portable files are full plaintext, including rejected and pending content.** Only export on explicit request. Use `knowledge-creation interview export_notebook --file study.sst-notebook.json` with `{"domain_id":"..."}` on stdin. Open with `knowledge-creation interview open_notebook --file study.sst-notebook.json`. Opening creates an independent notebook with a new key, the same saved revision and all its pins. Do not paste this file or the returned key into a chat. See the packaged format contract and synthetic example below.
