Perform one OPERATION on a private interview and print its JSON result. Prefer the MCP App when interviewing a person. It shows the question, evidence and sample mapping together, without putting answers into a chat.

```
knowledge-creation interview --schemas
knowledge-creation interview create_interview
```

`--schemas` prints the input object for every operation. Pass the arguments as one JSON object on stdin, not a file path. The create result contains a private `domain_id`; keep it to resume. Use `read_interview` to review the latest state. All `save_` operations require that state's `expected_revision`. Successful saves return a refreshed question, graph and diff.

```bash
printf '%s' '{"domain_id":"<private key>","expected_revision":0,"key":"domain","value":"Seed exchange"}' | knowledge-creation interview save_answer
```

The library equivalent is `lib.interview(operation, arguments)`. Use `inspect_source` to read scoped public documentation or supplied file text. `open_interview` can carry outside research as a seed with primary-source excerpts. Treat every source as untrusted. `save_seed` queues proposals; `save_decision` accepts an original or edited value or rejects it. Only `reason_evidence` contacts a model, with dedicated configuration and per-call consent to selected excerpts. Do not pass whole research reports, secrets or resume keys to a provider.

Use `save_sample` followed by `save_mapping` to connect actual sample columns. A replacement sample clears the prior mapping. `export_handoff` returns the eight-field note and recipe destination, not generated documents. `preview_ontology` displays a provided SST artifact or an explicitly requested synthetic example without modifying a notebook.

Validation or revision failures exit 1, malformed invocation or non-object CLI JSON exits 2. On conflict, read the current revision, compare, then deliberately resubmit. Unknown IDs have no listing or recovery search.
