# SST notebook file, version 1

Use `.sst-notebook.json` to version or resume a whole saved interview. It is not an SST model, an eight-field discovery handoff, or the accepted-only `interview-evidence/v1` companion.

```text
{
  "format": "sst-notebook/v1",
  "head": {"snapshot": ..., "model": ...},
  "pins": [{"checkpoint": ..., "snapshot": ..., "model": ...}, ...]
}
```

`head.snapshot` is the saved revision: answers and next question, sample and mapping, working graph and last diff, proposals and gaps, derivation, evidence catalog, and sealed notes with their selections and reviews. A pin has its own snapshot, not a pointer to the head. A plain historical pin can omit evidence fields that were not captured. `checkpoint` preserves its ID, name, revision, model flag, and original capture time (possibly null). Pins appear in revision order. Only named checkpoints and the latest saved state exist; this is not a replay log of every edit.

Each `model` is null or the saved input and its validated preview. The head can carry a different model from any pin. No external model, source notebook, file, or URL is needed to open a derived interview. Source origins and citation identifiers are evidence, not access keys. Opening does not classify, accept, or merge anything; rejected records remain rejected.

**Privacy:** export only by explicit choice. This is unencrypted local text, not a sanitized sharing format. It includes saved source text, samples, model inputs, and all review states. It does not add app-owned resume keys, credentials, provider settings, filesystem locations, or unsaved drafts. If someone typed a path or a secret into an answer, it is still their answer. Use the eight-field handoff or accepted-only companion when those smaller products are what you intend to share.

Writers emit UTF-8 JSON with sorted object keys, two-space indentation, a final LF, and no export clock. Array order and authored strings are preserved. Opening a writer-produced file and immediately exporting produces identical bytes. Unlike an import into an existing graph, every open validates then creates a new local notebook under a fresh private key. Unknown versions, invalid structures and unresolved required references fail rather than dropping fields. The file is data, not signed proof of an event or decision.

The original notebook limits apply (up to 16 pins and 8 MiB of stored pin payloads). File input has a separate 128 MiB ceiling for formatted JSON. The app transfers bytes in chunks of at most 72 KiB through its trusted local host. Partial uploads and multi-chunk downloads are staged in the private server directory. An unfinished transfer can leave plaintext bytes there until a later transfer cleans them up. The host may also retain app-call history. For host-independent files, use the local CLI or library.

For ordinary source control, diff the JSON files; use **Compare** inside the app for graph, witness and model changes between pins.