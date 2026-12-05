Perform one OPERATION on a private interview and print its JSON result. Prefer the MCP App when interviewing a person. It shows the question, evidence and sample mapping together, without putting answers into a chat.

```
knowledge-creation interview --schemas
knowledge-creation interview create_interview
```

`--schemas` prints the input object for every operation. Pass the arguments as one JSON object on stdin, not a file path. The create result contains a private `domain_id`; keep it to resume. Use `read_interview` to review the latest state. The three `save_` operations require that state's `expected_revision`. Successful saves return a refreshed question, graph and diff.

```bash
printf '%s' '{"domain_id":"<private key>","expected_revision":0,"key":"domain","value":"Seed exchange"}' | knowledge-creation interview save_answer
```

The library equivalent is `lib.interview(operation, arguments)`. Use `save_sample` followed by `save_mapping` to connect actual sample columns. A replacement sample clears the prior mapping. `export_handoff` returns the eight-field note and recipe destination, not generated documents. No provider is contacted.

Validation or revision failures exit 1, malformed invocation or non-object CLI JSON exits 2. On conflict, read the current revision, compare, then deliberately resubmit. Unknown IDs have no listing or recovery search.
