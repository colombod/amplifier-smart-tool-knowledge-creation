/* Checkpoint results are private, request-bound views. A historical view never becomes the live editor. */
(() => {
  'use strict';
  const fields = {domain:'Domain', intent:'Intent', scope_in:'In scope', scope_out:'Out of scope',
    focal_points:'Focal points', principles:'Principles', stage2_notes:'Possible types', relationships:'Possible relationships'};
  const documentKeys = ['answers','sample','mapping','proposals','gaps','question','graph'];
  const evidenceKeys = ['derivation','evidence_catalog','evidence_notes'];
  const groups = ['added','removed','changed'];
  const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const string = v => typeof v === 'string';
  const strings = v => Array.isArray(v) && v.every(string);
  const nonblank = v => string(v) && !!v.trim();
  const uniqueStrings = v => strings(v) && v.every(nonblank) && new Set(v).size === v.length;
  const json = v => v === null || string(v) || typeof v === 'boolean' || (typeof v === 'number' && Number.isFinite(v)) ||
    (Array.isArray(v) ? v.every(json) : object(v) && Object.values(v).every(json));
  const positiveId = v => string(v) && /^[0-9a-f]{32}$/.test(v);
  const revision = v => Number.isSafeInteger(v) && v >= 0;
  const allowed = (v,keys) => object(v) && Object.keys(v).every(k => keys.includes(k));
  const same = (a,b) => a === b || (a != null && b != null && typeof a === 'object' && typeof b === 'object' &&
    Array.isArray(a) === Array.isArray(b) && Object.keys(a).length === Object.keys(b).length &&
    Object.keys(a).every(k => Object.hasOwn(b,k) && same(a[k],b[k])));
  const validName = name => string(name) && name.trim() === name && !!name && [...name].length <= 80 && !/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(name);
  const summary = c => object(c) && positiveId(c.id) && validName(c.name) && revision(c.revision) &&
    (c.captured_at === null || (string(c.captured_at) && /(?:Z|\+00:00)$/.test(c.captured_at) && Number.isFinite(Date.parse(c.captured_at)))) && typeof c.has_model === 'boolean';
  const when = c => `revision ${c.revision} / ${c.captured_at ? c.captured_at.replace('T',' ').replace(/(?:Z|\+00:00)$/,' UTC') : 'capture time unavailable (older pin)'}`;
  const summaries = v => Array.isArray(v.checkpoints) && v.checkpoints.every(c => summary(c) && c.revision < v.revision) &&
    new Set(v.checkpoints.map(c => c.id)).size === v.checkpoints.length;
  const keysEqual = (a,b,keys) => keys.every(k => Object.hasOwn(a,k) && Object.hasOwn(b,k) && same(a[k],b[k]));
  const evidenceValue = (s,k) => s[k] ?? (k === 'derivation' ? null : []);
  const evidenceEqual = (a,b) => evidenceKeys.every(k => same(evidenceValue(a,k),evidenceValue(b,k)));
  const without = (v,keys) => Object.fromEntries(Object.entries(v).filter(([k]) => !keys.includes(k)));
  const notebookScope = v => string(v) && /^notebook:[0-9a-f]{32}$/.test(v);
  const evidenceIds = v => uniqueStrings(v) && v.every(positiveId);
  function validOrigin(o) {
    return object(o) && (o.kind === 'checkpoint' ? summary(o) :
      o.kind === 'notebook' && notebookScope(o.id) && revision(o.revision));
  }
  function validEntry(e) {
    return object(e) && positiveId(e.id) && validOrigin(e.origin) && ['raw','node','edge'].includes(e.kind) &&
      ['sample','working','source-dialect','sst'].includes(e.layer) && string(e.label) && object(e.record) && json(e) &&
      (e.witness_ids == null || evidenceIds(e.witness_ids));
  }
  function criterionResult(input,evidence) {
    if (!input.match) return null;
    const entry = evidence.find(e => e.id === input.match.evidence_id);
    const values = entry?.layer === 'sample' ? entry.record : entry?.record.fields;
    if (!object(values) || !Object.hasOwn(values,input.match.field)) return 'unavailable';
    return same(values[input.match.field],input.match.equals) ? 'matched' : 'mismatched';
  }
  function validNote(n) {
    if (!object(n) || !positiveId(n.id) || !['comment','question','answer'].includes(n.kind) || !nonblank(n.text) ||
        !['pending','accepted','rejected'].includes(n.status) || !evidenceIds(n.selection) || !n.selection.length ||
        !Array.isArray(n.evidence) || !n.evidence.every(validEntry) || !same(n.selection,n.evidence.map(e => e.id)) ||
        !Array.isArray(n.required_inputs) || !n.required_inputs.every(object) ||
        !revision(n.created_revision) || !revision(n.evidence_revision) ||
        !notebookScope(n.created_in) || !(n.target_domain === null || string(n.target_domain)) ||
        ![n.rule,n.counterexample].every(v => v === null || nonblank(v)) ||
        (n.status === 'pending' ? n.reviewed_revision !== null || n.reviewed_in !== null :
          !revision(n.reviewed_revision) || !notebookScope(n.reviewed_in))) return false;
    const coverage = n.required_inputs.length ? n.required_inputs.every(i => i.status === 'witnessed') ? 'witnessed' : 'partial' : 'not_assessed';
    return n.coverage === coverage && n.required_inputs.every(i => object(i) && nonblank(i.name) && nonblank(i.detail) &&
      ['witnessed','missing','ambiguous','contradicted'].includes(i.status) && evidenceIds(i.evidence_ids) &&
      i.evidence_ids.every(id => n.selection.includes(id)) && (i.status !== 'witnessed' || i.evidence_ids.length > 0) &&
      (i.match == null || (object(i.match) && i.evidence_ids.includes(i.match.evidence_id) && nonblank(i.match.field) &&
        Object.hasOwn(i.match,'equals') && (i.match.equals === null || ['string','boolean','number'].includes(typeof i.match.equals)) && json(i.match.equals))) &&
      i.match_result === criterionResult(i,n.evidence) && (!i.match || i.status !== 'witnessed' || i.match_result === 'matched'));
  }
  function validEvidence(s) {
    const d = s.derivation, catalog = s.evidence_catalog ?? [], notes = s.evidence_notes ?? [];
    return (d == null || (object(d) && nonblank(d.target_domain) && summary(d.source) &&
      Object.hasOwn(d.source,'artifact') && (d.source.artifact === null || object(d.source.artifact)) && json(d))) &&
      Array.isArray(catalog) && catalog.every(validEntry) && new Set(catalog.map(e => e.id)).size === catalog.length &&
      Array.isArray(notes) && notes.every(validNote) && new Set(notes.map(n => n.id)).size === notes.length;
  }
  function checkedForkEvidence(out,s) {
    requireResult(validEvidence(out) && same(out.derivation ?? null,s.derivation ?? null));
    const before = s.evidence_notes ?? [], after = out.evidence_notes ?? [];
    requireResult(before.length === after.length);
    const ids = new Map(), reverse = new Map(), pairs = [];
    function bind(a,b) {
      requireResult(positiveId(a) && positiveId(b) && a !== b && (!ids.has(a) || ids.get(a) === b) &&
        (!reverse.has(b) || reverse.get(b) === a));
      ids.set(a,b); reverse.set(b,a);
    }
    function refs(a,b) {
      requireResult(Array.isArray(a) && Array.isArray(b) && a.length === b.length);
      a.forEach((id,i) => bind(id,b[i]));
    }
    function entry(a,b) {
      requireResult(same(without(a,['id','witness_ids']),without(b,['id','witness_ids'])));
      bind(a.id,b.id);
      if (a.witness_ids == null) requireResult(same(a.witness_ids,b.witness_ids));
      else refs(a.witness_ids,b.witness_ids);
      pairs.push([a,b]);
    }
    for (let i=0;i<before.length;i++) {
      const a = before[i], b = after[i];
      requireResult(a.id !== b.id && same(without(a,['id','selection','evidence','required_inputs']),
        without(b,['id','selection','evidence','required_inputs'])) && a.evidence.length === b.evidence.length &&
        a.required_inputs.length === b.required_inputs.length);
      refs(a.selection,b.selection);
      a.evidence.forEach((e,j) => entry(e,b.evidence[j]));
      a.required_inputs.forEach((r,j) => {
        const next = b.required_inputs[j];
        requireResult(same(without(r,['evidence_ids','match']),without(next,['evidence_ids','match'])));
        refs(r.evidence_ids,next.evidence_ids);
        if (r.match == null) requireResult(same(r.match,next.match));
        else {
          requireResult(same(without(r.match,['evidence_id']),without(next.match,['evidence_id'])));
          bind(r.match.evidence_id,next.match.evidence_id);
        }
      });
    }
    const catalog = out.evidence_catalog ?? [];
    for (const e of s.evidence_catalog ?? []) {
      const candidates = catalog.filter(n => same(without(e,['id','witness_ids']),without(n,['id','witness_ids'])));
      // Refresh can replace the old carried artifact, but not frozen citations or saved graph/sample records.
      const required = e.origin.kind === 'checkpoint' || ['working','sample'].includes(e.layer);
      requireResult(candidates.length <= 1 && (!required || candidates.length === 1));
      if (candidates.length) entry(e,candidates[0]);
    }
    for (const [a,b] of pairs) {
      requireResult(ids.get(a.id) === b.id && (a.witness_ids == null || same(a.witness_ids.map(id => ids.get(id)),b.witness_ids)));
      const local = catalog.find(e => e.id === b.id);
      if (local) requireResult(same(local,b));
    }
  }
  function requireResult(ok) {
    if (!ok) throw new Error('Unexpected interview state. No unverified result was opened. Read the latest state before retrying.');
  }
  const itemBrief = i => object(i) && string(i.id) && !!i.id && string(i.kind) && string(i.label);
  const workingRecord = i => itemBrief(i) && Array.isArray(i.sources) && i.sources.every(s => object(s) && string(s.kind));
  const validDiff = d => allowed(d,groups) && groups.every(k => Array.isArray(d[k]) && d[k].every(itemBrief)) &&
    new Set(groups.flatMap(k => d[k].map(i => i.id))).size === groups.reduce((n,k) => n+d[k].length,0);
  const emptyDiff = d => validDiff(d) && groups.every(k => d[k].length === 0);
  function validGraph(g, model = false) {
    if (!object(g) || !Array.isArray(g.nodes) || !Array.isArray(g.edges)) return false;
    const nodeIds = new Set(g.nodes.map(n => n?.id)), ids = new Set();
    return [...g.nodes,...g.edges].every((i,index) => {
      if (!object(i) || !string(i.id) || !i.id || ids.has(i.id)) return false;
      ids.add(i.id);
      const edge = index >= g.nodes.length;
      if (edge && (!nodeIds.has(i.from) || !nodeIds.has(i.to))) return false;
      if (!model) return workingRecord(i);
      const gnd = i.grounding;
      if (gnd !== undefined && (!object(gnd) || (gnd.sources !== undefined && !(Array.isArray(gnd.sources) &&
        gnd.sources.every(s => object(s) && string(s.ref) && string(s.quote)))) ||
        (gnd.derived_from !== undefined && !strings(gnd.derived_from)))) return false;
      return edge ? string(i.semantic_label) && ['ST0','ST1','ST2','ST3'].includes(i.edge_type) :
        string(i.name) && ['e','t','c','?'].includes(i.sst_type);
    });
  }
  const dialect = m => m?.format === 'source-dialect/v1';
  const modelLabel = m => dialect(m) ? 'Source dialect' : 'SST model';
  const dialectName = v => nonblank(v) && [...v].length <= 256;
  const dialectNames = (v,limit) => uniqueStrings(v) && v.length <= limit && v.every(dialectName);
  const scalar = v => v === null || typeof v === 'boolean' || (string(v) && [...v].length <= 1024) ||
    (typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= Number.MAX_SAFE_INTEGER);
  const dialectFields = v => object(v) && Object.keys(v).length <= 32 &&
    Object.entries(v).every(([k,value]) => dialectName(k) && scalar(value));
  function validDialect(m) {
    if (!allowed(m,['format','name','version','node_types','relationship_types','witnesses','nodes','edges','example','unresolved']) ||
        !dialect(m) || !dialectName(m.name) || !dialectName(m.version) || !dialectNames(m.node_types,120) ||
        !dialectNames(m.relationship_types,240) || m.example !== false || !Array.isArray(m.unresolved) || m.unresolved.length ||
        !Array.isArray(m.witnesses) || m.witnesses.length > 120 || !Array.isArray(m.nodes) || m.nodes.length > 120 ||
        !Array.isArray(m.edges) || m.edges.length > 240) return false;
    const witnesses = new Set(), ids = new Set(), nodes = new Set();
    for (const w of m.witnesses) {
      if (!allowed(w,['id','label','fields']) || !dialectName(w.id) || ids.has(w.id) ||
          !dialectName(w.label) || !dialectFields(w.fields)) return false;
      witnesses.add(w.id); ids.add(w.id);
    }
    for (const [edge,items] of [[false,m.nodes],[true,m.edges]]) for (const i of items) {
      if (!allowed(i,edge ? ['id','from','to','relation','fields','witness_ids'] : ['id','type','name','fields','witness_ids']) ||
          !dialectName(i.id) || ids.has(i.id) || !dialectFields(i.fields) ||
          !dialectNames(i.witness_ids,32) || !i.witness_ids.every(id => witnesses.has(id))) return false;
      ids.add(i.id);
      if (edge ? !nodes.has(i.from) || !nodes.has(i.to) || !m.relationship_types.includes(i.relation) :
          !m.node_types.includes(i.type) || !dialectName(i.name)) return false;
      if (!edge) nodes.add(i.id);
    }
    return true;
  }
  const validModel = m => dialect(m) ? validDialect(m) : object(m) && m.format === undefined &&
    validGraph(m,true) && typeof m.example === 'boolean' && Array.isArray(m.unresolved);
  function parseDialect(text) {
    let m;
    try { m = JSON.parse(text); } catch { throw new Error('Supply a source-dialect/v1 JSON object. No JSON is needed to reuse an existing pin.'); }
    const error = 'Use source-dialect/v1 with name, version, node_types, relationship_types, nodes and edges. Omit example and unresolved. Witnesses, fields and witness_ids are optional; fields must be flat scalars and all references must resolve.';
    if (!allowed(m,['format','name','version','node_types','relationship_types','witnesses','nodes','edges']) ||
        new TextEncoder().encode(text).length > 65536 || !Array.isArray(m.nodes) || !Array.isArray(m.edges) ||
        (Object.hasOwn(m,'witnesses') && !Array.isArray(m.witnesses))) throw new Error(error);
    const record = i => object(i) ? {fields:{},witness_ids:[],...i} : i;
    const normalized = {...m,example:false,unresolved:[],witnesses:(m.witnesses ?? []).map(w => object(w) ? {fields:{},...w} : w),
      nodes:m.nodes.map(record),edges:m.edges.map(record)};
    if (!validDialect(normalized)) throw new Error(error);
    return normalized;
  }
  function validSnapshot(s) {
    if (!allowed(s,['revision','diff',...documentKeys,...evidenceKeys]) || !validEvidence(s) ||
        !revision(s.revision) || !validGraph(s.graph) || !validDiff(s.diff) ||
        !object(s.answers) || !Object.keys(s.answers).every(k => Object.hasOwn(fields,k)) || !strings(s.gaps)) return false;
    const {sample,mapping} = s;
    return (s.question === null || (object(s.question) && Object.hasOwn(fields,s.question.key) && string(s.question.prompt))) &&
      (sample === null || (object(sample) && ['csv','tsv','json'].includes(sample.format) && string(sample.text) && strings(sample.columns) && Array.isArray(sample.rows) && sample.rows.every(object))) &&
      (mapping === null || (sample && object(mapping) && sample.columns.includes(mapping.source) && sample.columns.includes(mapping.target) && string(mapping.label))) &&
      Array.isArray(s.proposals) && s.proposals.every(p => object(p) && Object.hasOwn(fields,p.key) &&
        ['pending','accepted','rejected'].includes(p.status) && Array.isArray(p.citations) &&
        p.citations.every(c => object(c) && [c.kind,c.locator,c.excerpt].every(string)));
  }
  function checkedRead(result,expected) {
    requireResult(allowed(result,['checkpoint','snapshot','model','reflection']) && same(result.checkpoint,expected) &&
      validSnapshot(result.snapshot) && result.snapshot.revision === expected.revision &&
      (expected.has_model ? validModel(result.model) : result.model === null));
    checkedReflection(result.reflection,result,'');
    return result;
  }
  function previewType(p) {
    if (p === null) return 'none';
    if (allowed(p,['text']) && string(p.text) && p.text.trim()) return 'supplied';
    if (allowed(p,['dialect_text']) && nonblank(p.dialect_text)) {
      try { parseDialect(p.dialect_text); return 'dialect'; } catch { return 'invalid'; }
    }
    if (allowed(p,['example']) && p.example === true) return 'example';
    if (allowed(p,['carried']) && p.carried === true) return 'carried';
    return 'invalid';
  }
  const h = (tag,text,cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  function at(suffix,n) { n.id = 'checkpoint-'+suffix; return n; }
  function button(id,text,fn,cls) {
    const n = h('button',text,cls); n.type = 'button'; n.onclick = fn;
    return id ? at(id,n) : n;
  }
  function label(control,text) { const n = h('label',text); n.htmlFor = control.id; return n; }
  function actionRow(...buttons) { const n = h('div',undefined,'actions'); n.append(...buttons); return n; }
  function fold(title,...nodes) { const n = h('details'); n.append(h('summary',title),...nodes); return n; }
  const valueText = v => string(v) ? v : JSON.stringify(v,null,2);
  const readValue = v => h('div',valueText(v),'readable');
  const list = (items,make) => { const n = h('ul'); for (const i of items) { const li = h('li'); li.append(make(i)); n.append(li); } return n; };
  function savedEntry(e) {
    const n = h('section',undefined,'review-item'), o = e.origin;
    n.append(h('strong',e.label),h('p',`${e.layer} / ${e.kind} / evidence ${e.id}`,'folio'),
      h('p',o.kind === 'checkpoint' ? `Pinned source: ${o.name} / ${when(o)}` : `Notebook evidence at revision ${o.revision}.`,'helper'));
    if (e.artifact) n.append(h('p',`${e.artifact.format === 'source-dialect/v1' ? 'Source dialect' : 'Supplied model'}${e.artifact.name ? ': '+e.artifact.name : ''}${e.artifact.version ? ' / version '+e.artifact.version : ''}`));
    if (e.witness_ids?.length) n.append(h('p',`Witness evidence IDs: ${e.witness_ids.join(', ')}`,'helper'));
    n.append(fold('Exact sealed evidence and origin',readValue(e)));
    return n;
  }
  function savedNote(note) {
    const n = h('section',undefined,'review-item'); n.dataset.noteId = note.id;
    n.dataset.reviewStatus = note.status; n.dataset.coverage = note.coverage;
    n.append(h('h4',`Evidence ${note.kind}`),h('p',`Review status: ${note.status}`,'folio'),
      h('p',`Coverage: ${note.coverage.replaceAll('_',' ')}`,'folio'),readValue(note.text),
      h('p',`Created at revision ${note.created_revision}${note.reviewed_revision === null ? '; not reviewed.' : `; reviewed at revision ${note.reviewed_revision}.`}`,'helper'));
    if (note.target_domain !== null) n.append(h('p',`Target domain: ${note.target_domain}`));
    n.append(h('strong','Target rule'),note.rule === null ? h('p','No rule recorded.','helper') : readValue(note.rule),
      h('h4',`Required inputs (${note.required_inputs.length})`));
    if (!note.required_inputs.length) n.append(h('p','Coverage was not assessed.','helper'));
    for (const i of note.required_inputs) {
      const input = h('section',undefined,'note');
      input.append(h('strong',i.name),h('p',`Input status: ${i.status}`),readValue(i.detail),
        h('p',`Cited evidence: ${i.evidence_ids.join(', ') || 'none'}`,'helper'));
      if (i.match) input.append(h('p',`Field criterion: ${i.match.field} = ${valueText(i.match.equals)}`),
        h('p',`Criterion result: ${i.match_result} / evidence ${i.match.evidence_id}`,'helper'));
      n.append(input);
    }
    n.append(h('strong','Counterexample'),note.counterexample === null ? h('p','None recorded.','helper') : readValue(note.counterexample),
      fold(`Sealed selected evidence (${note.evidence.length})`,...note.evidence.map(savedEntry)),
      fold('Exact saved note and review provenance',readValue(note)));
    return n;
  }
  function savedEvidence(s) {
    const box = at('saved-evidence',h('section',undefined,'data-section'));
    box.append(h('h3','Saved derivation and evidence'),
      h('p','Read-only. Curator acceptance or rejection is separate from coverage. Partial coverage stays partial even after acceptance; no review decision changes interview answers or proves execution. Return to the current notebook to review a pending note.','helper'));
    const d = s.derivation, notes = s.evidence_notes ?? [], catalog = s.evidence_catalog ?? [];
    if (d) {
      const source = d.source;
      box.append(h('h4',`Derived target: ${d.target_domain}`),h('p',`Pinned source: ${source.name} / ${when(source)}`),
        h('p',source.artifact ? `Source vocabulary: ${source.artifact.format === 'source-dialect/v1' ? 'source dialect' : 'supplied model'}${source.artifact.name ? ' / '+source.artifact.name : ''}${source.artifact.version ? ' / version '+source.artifact.version : ''}.` : 'No source model was pinned.','helper'),
        fold('Exact immutable derivation',readValue(d)));
    } else box.append(h('p','No derivation was recorded in this snapshot.','helper'));
    if (!evidenceKeys.some(k => Object.hasOwn(s,k))) {
      box.append(h('p','This pin has no separate evidence catalog or notes. Plain and older snapshots retain evidence in the saved graph, sample and source decisions.','helper'));
    }
    box.append(h('h4',`Evidence notes (${notes.length})`),
      h('p',`Review decisions: ${notes.filter(n => n.status === 'pending').length} pending; ${notes.filter(n => n.status === 'accepted').length} accepted; ${notes.filter(n => n.status === 'rejected').length} rejected.`),
      ...(notes.length ? notes.map(savedNote) : [h('p','No evidence notes were saved.','helper')]),
      fold(`Saved evidence catalog (${catalog.length})`,...(catalog.length ? catalog.map(savedEntry) : [h('p','No separate catalog was saved.','helper')])));
    return box;
  }
  function material(s) {
    const box = at('material',h('div',undefined,'data-section'));
    const answers = h('dl');
    for (const [key,title] of Object.entries(fields)) {
      const val = s.answers[key], dd = h('dd');
      dd.append(Object.hasOwn(s.answers,key) ? (val === '' || (Array.isArray(val) && !val.length) ? h('span','Left open.') : readValue(val)) : h('span','Not answered.','helper'));
      answers.append(h('dt',title),dd);
    }
    const proposals = s.proposals.map(p => {
      const n = h('section',undefined,'review-item'); n.append(h('h4',`${fields[p.key]} / ${p.status}`),readValue(p.value));
      if (p.status === 'accepted') n.append(h('strong','Accepted value'),readValue(p.accepted_value));
      for (const c of p.citations) n.append(h('p',`${c.kind}: ${c.locator}`,'helper'),h('blockquote',c.excerpt,'readable'));
      return n;
    });
    box.append(h('h3','Saved notebook material'),fold(`Interview answers (${Object.keys(s.answers).length} of 8)`,answers,
      h('p',s.question ? `Next question at this point: ${s.question.prompt}` : 'Interview complete at this point.','helper')),
      fold('Sample and mapping',s.sample ? h('p',`${s.sample.rows.length} saved rows / ${s.sample.format.toUpperCase()}`) : h('p','No sample saved.'),
        ...(s.sample ? [readValue(s.sample.text)] : []),h('strong','Saved mapping'),s.mapping ? readValue(s.mapping) : h('p','No mapping saved.')),
      fold(`Source proposals (${proposals.length}) and gaps (${s.gaps.length})`,
        h('p','These decisions are as saved. Opening a checkpoint never accepts a proposal.','helper'),...proposals,
        h('h4','Unresolved source gaps'),s.gaps.length ? list(s.gaps,g => h('span',g)) : h('p','None recorded.')),
      savedEvidence(s));
    return box;
  }
  function evidenceEntry(s) {
    if (s.kind === 'answer') return `${fields[s.key] || s.key}${Number.isInteger(s.index) ? `, item ${s.index+1}` : ''}: ${valueText(s.value)}`;
    if (s.kind === 'citation') return `${s.source_kind} / ${s.locator}: ${s.excerpt}`;
    if (s.kind === 'cell') return `${s.format} row ${s.row}, ${s.column}: ${valueText(s.value)}`;
    if (s.kind === 'row' && s.source && s.target) return `${s.format} row ${s.row}: ${s.source.column} = ${valueText(s.source.value)}, ${s.target.column} = ${valueText(s.target.value)}`;
    return valueText(s);
  }
  const graphRecords = g => [...g.nodes,...g.edges];
  const brief = i => ({id:i.id,kind:i.kind,label:i.label});
  const unordered = (a,b) => a.length === b.length && a.every(i => b.some(j => same(i,j)));
  function checkedWorkingComparison(result,data,view,target) {
    const left = new Map(graphRecords(data.snapshot.graph).map(i => [i.id,i]));
    const d = result.diff;
    requireResult(Array.isArray(result.working_changes) && result.working_changes.length === d.changed.length);
    const changes = new Map();
    for (const row of result.working_changes) {
      requireResult(allowed(row,['id','before','after']) && !changes.has(row.id) && left.has(row.id) &&
        same(row.before,left.get(row.id)) && workingRecord(row.after) && row.after.id === row.id && !same(row.before,row.after) &&
        d.changed.some(i => same(i,brief(row.after))));
      changes.set(row.id,row);
    }
    requireResult(d.removed.every(i => left.has(i.id) && same(i,brief(left.get(i.id)))) &&
      d.added.every(i => !left.has(i.id)) && d.changed.every(i => changes.has(i.id)));
    if (!target) {
      const right = new Map(graphRecords(view.graph).map(i => [i.id,i]));
      requireResult(unordered(d.added,[...right.values()].filter(i => !left.has(i.id)).map(brief)) &&
        unordered(d.removed,[...left.values()].filter(i => !right.has(i.id)).map(brief)) &&
        unordered(d.changed,[...right.values()].filter(i => left.has(i.id) && !same(left.get(i.id),i)).map(brief)) &&
        [...changes.values()].every(r => same(r.after,right.get(r.id))));
      const changed = [...Object.keys(fields).filter(k => !same(data.snapshot.answers[k] ?? null,view.answers[k] ?? null)).map(k => 'answers.'+k),
        ...['sample','mapping','proposals','gaps'].filter(k => !same(data.snapshot[k],view[k])),
        ...['derivation','evidence_notes'].filter(k => !same(evidenceValue(data.snapshot,k),evidenceValue(view,k)))];
      requireResult(unordered(result.changed_fields,changed));
    }
    return changes;
  }
  function checkedModelComparison(m,model) {
    for (const key of dialect(model) ? ['nodes','edges','witnesses'] : ['nodes','edges']) {
      const edge=key==='edges';
      requireResult(allowed(m[key],groups) && groups.every(g => Array.isArray(m[key][g])));
      const left = new Map(model[key].map(i => [i.id,i])), seen = new Set();
      for (const group of groups) for (const row of m[key][group]) {
        const item = group === 'changed' ? row.after : row;
        requireResult(object(item) && nonblank(item.id) && !seen.has(item.id));
        seen.add(item.id);
        if (group === 'removed') requireResult(same(item,left.get(item.id)));
        else {
          if (key==='witnesses') requireResult(allowed(item,['id','fields','label']) && dialectName(item.id) && dialectName(item.label) && dialectFields(item.fields));
          else if (dialect(model)) requireResult(allowed(item,edge ? ['id','from','to','relation','fields','witness_ids'] : ['id','type','name','fields','witness_ids']) &&
            dialectName(item.id) && dialectFields(item.fields) && dialectNames(item.witness_ids,32) &&
            (edge ? [item.from,item.to,item.relation].every(dialectName) : dialectName(item.type) && dialectName(item.name)));
          else requireResult(edge ? [item.from,item.to,item.semantic_label].every(string) && ['ST0','ST1','ST2','ST3'].includes(item.edge_type) :
            string(item.name) && ['e','t','c','?'].includes(item.sst_type));
          if (group === 'added') requireResult(!left.has(item.id));
          else {
            requireResult(allowed(row,['id','before','after','fields']) && row.id === item.id && left.has(item.id) &&
              same(row.before,left.get(item.id)) && uniqueStrings(row.fields) && row.fields.length > 0 &&
              unordered(row.fields,[...new Set([...Object.keys(row.before),...Object.keys(item)])].filter(k => !same(row.before[k] ?? null,item[k] ?? null))));
          }
        }
      }
    }
  }
  function renderComparison(box,result,data,view,target,withModel) {
    requireResult(object(result));
    const d = result.diff, m = result.model_comparison;
    const comparable = data.checkpoint.has_model && (target ? target.has_model : withModel);
    requireResult(allowed(result,['checkpoint','target_checkpoint','current_revision','diff','working_changes','changed_fields','model_comparison']) &&
      same(result.checkpoint,data.checkpoint) && same(result.target_checkpoint,target) && result.current_revision === view.revision && validDiff(d) &&
      strings(result.changed_fields) && new Set(result.changed_fields).size === result.changed_fields.length &&
      result.changed_fields.every(f => ['sample','mapping','proposals','gaps','derivation','evidence_notes',...Object.keys(fields).map(k => 'answers.'+k)].includes(f)) &&
      allowed(m,dialect(data.model) && m?.status==='compared' ? ['status','note','nodes','edges','vocabulary_changed','witnesses'] : ['status','note','nodes','edges']) &&
      (!dialect(data.model) || m.status!=='compared' || typeof m.vocabulary_changed==='boolean') && ['compared','not_comparable'].includes(m.status) &&
      (comparable || m.status === 'not_comparable') && string(m.note));
    const destination = target ? `${target.name} (${when(target)})` : `live revision ${view.revision}`;
    const changes = checkedWorkingComparison(result,data,view,target);
    if (m.status === 'compared') checkedModelComparison(m,data.model);
    else requireResult(m.nodes === null && m.edges === null);
    const output = [h('h4',`${data.checkpoint.name} to ${destination}`),h('strong','Working graph')];
    for (const k of groups) {
      const title = k[0].toUpperCase()+k.slice(1), items = d[k];
      const details = fold(`${title}: ${items.length}`,items.length ? list(items,i => {
        const line = h('div'); line.append(h('strong',i.label),h('span',` / ${i.kind}`,'helper'));
        if (k === 'changed') {
          const change = changes.get(i.id);
          requireResult(change?.before?.id === i.id && change?.after?.id === i.id);
          line.append(fold('Before and after',h('strong',data.checkpoint.name),readValue(change.before),h('strong',destination),readValue(change.after)));
        }
        return line;
      }) : h('p','No items.','helper')); details.open = items.length > 0; output.push(details);
    }
    output.push(h('p',`Changed notebook fields: ${result.changed_fields.join(', ') || 'none'}.`),
      h('h4',dialect(data.model) ? 'Source dialect changes' : 'SST model changes','data-section'),
      h('p',`Model comparison / ${m.status.replaceAll('_',' ')}: ${m.note}`,'helper'));
    if (dialect(data.model) && m.status==='compared') output.push(h('p',m.vocabulary_changed?'The declared vocabulary changed.':'The declared vocabulary is unchanged.'));
    if (m.status === 'compared') for (const [key,title] of Object.entries({nodes:'Nodes',edges:'Relationships',...(dialect(data.model)?{witnesses:'Raw witnesses'}:{})})) {
      requireResult(object(m[key]) && groups.every(g => Array.isArray(m[key][g])));
      output.push(h('h4',title));
      for (const kind of groups) {
        const rows = m[key][kind], heading = kind[0].toUpperCase()+kind.slice(1);
        const part = fold(`${heading}: ${rows.length}`,list(rows,row => {
          const changed = kind === 'changed', item = changed ? row.after : row;
          requireResult(item && string(item.id) && (!changed || (row.id === item.id && row.before?.id === item.id && strings(row.fields))));
          const name = key === 'nodes' ? item.name : key === 'witnesses' ? item.label : item.relation || item.semantic_label;
          const line = h('div'); line.append(h('strong',`${name} (${item.id})`));
          if (changed) line.append(h('span',` / ${row.fields.join(', ')}`),fold('Before and after',readValue(row.before),readValue(item)));
          else line.append(fold('Inspect record',readValue(item)));
          return line;
        })); part.open = rows.length > 0; output.push(part);
      }
    }
    box.replaceChildren(...output);
  }
  function layerItems(data) {
    const items = [];
    for (const [layer,graph] of [['working',data.snapshot.graph],['model',data.model]]) {
      if (!graph) continue;
      for (const kind of ['node','edge']) for (const item of graph[kind+'s']) items.push({layer,kind,item});
    }
    return items;
  }
  function checkedReflection(r,data,id) {
    const expected = layerItems(data).filter(row => row.item.id === id), s = data.snapshot;
    const counts = {working_nodes:s.graph.nodes.length,working_edges:s.graph.edges.length,
      model_nodes:data.model?.nodes.length || 0,model_edges:data.model?.edges.length || 0,model_unresolved:data.model?.unresolved.length || 0,
      sample_rows:s.sample?.rows.length || 0,source_gaps:s.gaps.length,
      ...Object.fromEntries(['pending','accepted','rejected'].map(status => [status,s.proposals.filter(p => p.status === status).length]))};
    requireResult(object(r) && object(r.counts) && Object.values(r.counts).every(revision) &&
      keysEqual(r.counts,counts,Object.keys(counts)) &&
      strings(r.unanswered) && strings(r.explicit_gaps) && strings(r.limits) && Array.isArray(r.items) &&
      same(r.unanswered,Object.keys(fields).filter(k => !Object.hasOwn(s.answers,k))) &&
      same(r.explicit_gaps,Object.keys(fields).filter(k => Object.hasOwn(s.answers,k) && (s.answers[k] === '' || (Array.isArray(s.answers[k]) && !s.answers[k].length)))) &&
      r.items.length === expected.length && expected.every(e => r.items.some(i => same(i,e))));
    requireResult(evidenceKeys.every(k => !Object.hasOwn(r,k) || same(evidenceValue(r,k),evidenceValue(s,k))));
  }
  function renderReflection(box,result,data,id) {
    requireResult(allowed(result,['checkpoint','reflection']) && same(result.checkpoint,data.checkpoint));
    const r = result.reflection;
    checkedReflection(r,data,id);
    const {nodes,edges} = data.snapshot.graph;
    const output = [h('h4',id ? 'Reflection on the selected item' : 'Reflection on the checkpoint'),
      h('p',`${nodes.length} working nodes, ${edges.length} working links. `+
        `${r.counts.pending} pending proposals; ${r.counts.accepted} accepted; ${r.counts.rejected} rejected.`),
      h('p',`Unanswered: ${r.unanswered.join(', ') || 'none'}.`),h('p',`Explicit gaps: ${r.explicit_gaps.join(', ') || 'none'}.`)];
    for (const row of r.items) output.push(h('strong',`${row.layer === 'working' ? 'Working graph' : modelLabel(data.model)} / ${row.kind}`),readValue(row.item));
    output.push(h('strong','Limits'),list(r.limits,t => h('span',t)));
    box.replaceChildren(...output);
  }
  function renderDialect(box,model,onSelect) {
    const records = (items,edge) => list(items,i => {
      const n = h('section');
      n.append(button(null,edge ? `${i.from} -> ${i.to} / ${i.relation}` : `${i.name} / ${i.type}`,() => onSelect(i.id)),
        h('p',`ID: ${i.id} / witnesses: ${i.witness_ids.join(', ') || 'none'}`,'helper'),
        fold('Fields',readValue(i.fields)));
      return n;
    });
    box.replaceChildren(h('h4',`${model.name} / version ${model.version}`),
      h('p','Descriptive source dialect. Named types and relationships are supplied vocabulary, not classifications or evidence of execution.','helper'),
      fold('Named vocabulary',h('strong','Node types'),readValue(model.node_types),
        h('strong','Relationship types'),readValue(model.relationship_types)),
      fold(`Nodes (${model.nodes.length})`,records(model.nodes,false)),
      fold(`Relationships (${model.edges.length})`,records(model.edges,true)),
      fold(`Witnesses (${model.witnesses.length})`,list(model.witnesses,w => {
        const n = h('section'); n.append(h('strong',`${w.label} (${w.id})`),readValue(w.fields)); return n;
      })));
  }
  let graphScope = 0;
  function mount(container,api) {
    const uncertainForks = new Set(); // Reading the source head cannot settle a lost fork receipt.
    let domain = null, epoch = 0, data = null, preview, listed = null, head = null, armed = null;
    let diffBox, reflectBox, compare, fork, confirmation, picker, selected = '', reviewRevision, scope;
    const root = h('section',undefined,'card card-body checkpoint-panel'), live = h('div');
    root.setAttribute('aria-labelledby','checkpoint-heading');
    const heading = at('heading',h('h2','Checkpoints')); heading.tabIndex = -1;
    const revLabel = h('span',undefined,'folio');
    const top = h('div',undefined,'section-head'); top.append(h('span','Notebook history / Saved moments','eyebrow'),revLabel);
    const name = at('name',h('input')); name.type = 'text'; name.autocomplete = 'off';
    const nameHelp = at('name-help',h('p',undefined,'helper')); name.setAttribute('aria-describedby',nameHelp.id);
    const select = at('model',h('select')), explanation = at('model-help',h('p',undefined,'helper'));
    select.setAttribute('aria-describedby',explanation.id);
    const dialectMode = at('dialect-mode',h('select')), dialectText = at('dialect-text',h('textarea'));
    dialectMode.append(new Option('Use the preview selection above (default)','preview'),new Option('Include a generic source dialect','dialect'));
    dialectText.rows = 12; dialectText.spellcheck = false;
    dialectText.placeholder = '{"format":"source-dialect/v1","name":"My dialect","version":"1","node_types":[],"relationship_types":[],"nodes":[],"edges":[]}';
    const dialectHelp = at('dialect-help',h('p',undefined,'helper'));
    dialectText.setAttribute('aria-describedby',dialectHelp.id);
    const dialectInput = h('div'); dialectInput.hidden = true;
    dialectInput.append(label(dialectText,'Source dialect JSON'),dialectText,dialectHelp);
    const dialectControls = at('dialect',fold('Pin a generic source dialect (optional)',
      h('p','Use this only to supply a new generic dialect. No JSON is needed to reuse a pin: review it, compare it, or continue in a new notebook. Source selection uses the saved pin separately.','helper'),
      label(dialectMode,'Generic dialect inclusion'),dialectMode,dialectInput));
    const save = button('save','Pin saved revision',() => run(savePin,true),'primary');
    const catalog = at('list',h('div')), count = h('h3');
    const previewLabel = label(select,'Previewed model to pin');
    const status = at('status',h('p',undefined,'helper')); status.setAttribute('role','status');
    const review = at('review',h('section')); review.hidden = true;
    live.append(h('p','Pin a named copy of the saved answers, graph and evidence. Unsaved edits stay in the live notebook.','helper'),
      label(name,'Checkpoint name'),name,nameHelp,previewLabel,select,explanation,dialectControls,actionRow(save),count,catalog);
    count.className = 'data-section'; root.append(top,heading,live,review,status); container.replaceChildren(root);
    const run = (fn,guarded = false) => api.run(fn,guarded);
    const pinArgs = c => ({domain_id:domain,checkpoint_id:c.id});
    function capture() {
      const v = api.getView();
      requireResult(v && positiveId(domain) && v.domain_id === domain && v.revision === head && summaries(v) && validEvidence(v));
      return {view:v,epoch,data};
    }
    function current(t) {
      return epoch === t.epoch && data === t.data && api.getView()?.domain_id === t.view.domain_id && api.getView().revision === t.view.revision;
    }
    function setStatus(text) { status.textContent = text; }
    function endReview() {
      epoch++; armed = null; selected = '';
      if (scope) window.workingGraph?.reset?.(scope);
      scope = null;
      const wasReview = !!data; data = null;
      review.replaceChildren(); review.hidden = true; live.hidden = false;
      diffBox = reflectBox = compare = fork = confirmation = picker = reviewRevision = undefined;
      if (wasReview) api.setReview(false);
    }
    function reset() {
      endReview(); listed = preview = undefined; head = domain = null; name.value = ''; select.replaceChildren(); catalog.replaceChildren();
      dialectMode.value = 'preview'; dialectText.value = ''; dialectInput.hidden = true; dialectControls.open = false;
      setStatus(''); root.hidden = true;
    }
    function pinControls() {
      const p = previewType(preview), blocked = api.isBlocked(), generic = dialectMode.value === 'dialect';
      let dialectError = '';
      if (generic) try { parseDialect(dialectText.value); } catch (err) { dialectError = err.message; }
      dialectInput.hidden = !generic;
      dialectHelp.textContent = dialectError || 'Send source-dialect/v1 with name, version, node_types, relationship_types, nodes and edges. Witnesses, fields and witness_ids default to empty; omit example and unresolved. The exact JSON text is sent as model.dialect_text. This is descriptive vocabulary.';
      dialectText.setAttribute('aria-invalid',String(generic && !!dialectError));
      select.disabled = generic || p === 'none' || p === 'invalid';
      const nameValid = validName(name.value);
      nameHelp.textContent = name.value && !nameValid ? 'Use 1 to 80 characters, without outer spaces or control characters.' : 'Use a unique name, up to 80 characters.';
      name.setAttribute('aria-invalid',String(!!name.value && !nameValid));
      save.disabled = !!data || blocked || !listed || !nameValid || (generic ? !!dialectError :
        p === 'invalid' || (p !== 'none' && !['include','exclude'].includes(select.value)));
      if (blocked) explanation.textContent = 'Read the latest revision before saving or comparing. Your checkpoint name stays here.';
      else if (generic) explanation.textContent = 'The generic source dialect below replaces the preview selection for this pin only.';
      else if (p === 'invalid') explanation.textContent = 'This preview cannot be identified. Preview the intended model again before pinning.';
      else if (p === 'none') explanation.textContent = 'No model was previewed in this notebook. The pin will contain the working graph only.';
      else {
        const model = p === 'carried' ? (dialect(api.getView()?.carried_model) ? 'carried source dialect' :
          api.getView()?.carried_model?.example ? 'carried synthetic example' : 'carried supplied artifact') :
          p === 'dialect' ? 'source dialect' : p === 'example' ? 'synthetic example' : 'supplied artifact';
        explanation.textContent = `Last successful model preview: ${model}. ` + (select.value === 'include' ? 'This exact preview will be included.' :
          select.value === 'exclude' ? 'This checkpoint will exclude the model. The live preview stays here.' : 'Choose whether this checkpoint should include it. Unpreviewed text edits are not used.');
      }
      if (data && compare && fork) {
        compare.disabled=blocked; fork.disabled=blocked || uncertainForks.has(data.checkpoint.id);
        if (fork.disabled) disarm();
        if (uncertainForks.has(data.checkpoint.id)) setStatus('Fork outcome unknown. Check private tool activity for the new notebook ID before starting another copy.');
      }
    }
    function render() {
      const v = api.getView();
      if (!v) { reset(); return; }
      if (v.domain_id !== domain) { reset(); domain = v.domain_id; }
      root.hidden = false;
      const nextPreview = api.getPreview();
      if (!same(preview,nextPreview)) {
        preview = object(nextPreview) ? {...nextPreview} : nextPreview;
        const p = previewType(preview), options = p === 'none' ? [['exclude','No model to include']] : [
          ['','Choose model inclusion'],['include','Include the last successful model preview'],['exclude','Exclude the model']];
        select.replaceChildren(...options.map(([v,l]) => new Option(l,v))); select.disabled = p === 'none' || p === 'invalid';
      }
      if (head !== v.revision) {
        head = v.revision;
        if (data && reviewRevision) { disarm(); diffBox.replaceChildren(); reviewRevision.textContent = `Read-only / pinned ${when(data.checkpoint)} / live revision ${head}`; }
      }
      revLabel.textContent = `Live revision ${head}`;
      if (!summaries(v)) { endReview(); catalog.replaceChildren(); listed = undefined; save.disabled = true; setStatus('Checkpoint list unavailable in this view. Read the latest notebook before trying again.'); return; }
      if (data && !v.checkpoints.some(c => same(c,data.checkpoint))) { endReview(); setStatus('That checkpoint is not present in the current notebook.'); }
      if (!same(listed,v.checkpoints)) {
        listed = v.checkpoints; count.textContent = `Saved checkpoints (${listed.length})`;
        catalog.replaceChildren(...(listed.length ? listed.map(c => {
          const row = h('div',undefined,'section-head review-item'), text = h('div'); text.append(h('strong',c.name),
            h('p',`Pinned ${when(c)} / ${c.has_model ? 'Model included' : 'No model'}`,'helper'));
          const open = button(null,'Review checkpoint',() => run(() => openPin(c))); open.dataset.checkpointId = c.id;
          open.setAttribute('aria-label',`Review checkpoint ${c.name}`); row.append(text,open); return row;
        }) : [h('p','No saved checkpoints yet.','helper')]));
      }
      pinControls();
    }
    name.oninput = select.onchange = dialectMode.onchange = dialectText.oninput = pinControls;
    async function savePin() {
      const t = capture(), v = t.view, nameText = name.value, source = api.getPreview(), p = previewType(source);
      const generic = dialectMode.value === 'dialect', text = dialectText.value;
      if (data || api.isBlocked()) return;
      if (!validName(nameText)) throw new Error('Use a name of 1 to 80 characters, with no leading or trailing space or control characters.');
      if (generic) parseDialect(text);
      else if (!same(preview,source) || p === 'invalid' || (p !== 'none' && !['include','exclude'].includes(select.value))) {
        render(); throw new Error('Review the last successful model preview and choose whether to include it.');
      }
      const include = generic || (p !== 'none' && select.value === 'include');
      const out = await api.call('save_checkpoint',{domain_id:domain,expected_revision:v.revision,name:nameText,
        ...(include ? {model:generic ? {dialect_text:text} : {...source}} : {})});
      if (!current(t)) return;
      requireResult(object(out) && out.domain_id === domain && out.revision === v.revision+1 && summaries(out) &&
        out.checkpoints.length === v.checkpoints.length+1 && v.checkpoints.every((c,i) => same(c,out.checkpoints[i])) &&
        keysEqual(out,v,documentKeys) && validEvidence(out) && evidenceEqual(out,v) &&
        same(out.carried_model,v.carried_model) && emptyDiff(out.diff));
      const pin = out.checkpoints.at(-1);
      requireResult(pin.name === nameText.normalize('NFC') && pin.revision === v.revision && pin.has_model === include && pin.captured_at !== null);
      api.applySaved(out); name.value = ''; if (p !== 'none') select.value = '';
      dialectMode.value = 'preview'; dialectText.value = ''; render();
      setStatus(`Pinned ${pin.name} at revision ${pin.revision}. ${generic ? 'Source dialect included.' : include ? 'Model included.' : 'No model included.'}`);
    }
    async function openPin(c) {
      if (data) return;
      const t = capture(); requireResult(t.view.checkpoints.some(i => same(c,i)));
      const out = await api.call('read_checkpoint',pinArgs(c));
      if (!current(t)) return;
      checkedRead(out,c);
      if (!window.workingGraph?.render) throw new Error('The working graph renderer is missing. Reopen the packaged app.');
      data = out; epoch++; scope = 'checkpoint:'+ (++graphScope); setStatus('');
      api.setReview(true); live.hidden = true; review.hidden = false;
      try { showReview(); } catch (e) { endReview(); throw e; }
    }
    function disarm() { armed = null; if (confirmation) confirmation.hidden = true; }
    function showReview() {
      const {snapshot:s,checkpoint:c,model} = data;
      let comparisonRequest = 0, reflectionRequest = 0;
      const generic = dialect(model), pinnedLabel = modelLabel(model);
      reviewRevision = h('span',`Read-only / pinned ${when(c)} / live revision ${head}`,'eyebrow');
      const title = at('review-heading',h('h3',c.name)); title.tabIndex = -1; review.setAttribute('aria-labelledby',title.id);
      const back = button('back','Return to current notebook',() => {
        endReview(); render(); setStatus('Back in the current notebook. The saved state and your live drafts were not changed.');
        const origin = [...catalog.querySelectorAll('button')].find(b => b.dataset.checkpointId === c.id); (origin || heading).focus();
      });
      const plot = at('graph',h('div',undefined,'plot')), evidence = at('evidence',h('div',undefined,'note'));
      evidence.setAttribute('aria-live','polite'); picker = at('picker',h('select'));
      const items = layerItems(data);
      picker.append(new Option('Whole checkpoint (no item selected)',''));
      for (const id of new Set(items.map(row => row.item.id))) {
        const labels = items.filter(row => row.item.id === id).map(({layer,kind,item}) =>
          `${layer === 'working' ? 'Working graph' : pinnedLabel} ${kind}: ${item.label || item.name || item.relation || item.semantic_label}`);
        picker.append(new Option(labels.join(' / '),id));
      }
      function inspect(id) {
        if (id !== selected) { reflectionRequest++; reflectBox.replaceChildren(); } selected = id; picker.value = id;
        reflect.textContent=id ? `Reflect on ${picker.selectedOptions[0].textContent}` : 'Reflect on whole checkpoint';
        const rows = items.filter(row => row.item.id === id);
        evidence.replaceChildren();
        if (!rows.length) { evidence.append(h('p','Select a pinned node or link to inspect its evidence.')); return; }
        for (const {layer,item} of rows) {
          if (layer === 'model') {
            evidence.append(h('h4',`${pinnedLabel}: ${item.name || item.relation || item.semantic_label}`),
              h('p',generic ? 'Descriptive vocabulary from the source dialect. It does not classify the working graph.' :
                'Classification is reported by the artifact. It does not type the working graph.','helper'),readValue(item));
            if (generic) evidence.append(fold('Referenced witnesses',list(model.witnesses.filter(w => item.witness_ids.includes(w.id)),readValue)));
            continue;
          }
          evidence.append(h('h4',item.label),h('p',`Working graph / ${item.kind}`,'folio'),
            list(item.sources,src => h('span',evidenceEntry(src),'readable')),fold('Exact pinned item and source records',readValue(item)));
        }
      }
      function draw(id) {
        const row = items.find(r => r.layer === 'working' && r.item.id === id);
        window.workingGraph.render({plot,nodes:s.graph.nodes,edges:s.graph.edges,diff:s.diff,scope,
          selectedId:row ? {id,edge:row.kind === 'edge'} : null,onSelect:(item,edge,meta) => {
            if (meta?.user && item) inspect(item.id);
          }});
      }
      picker.onchange = () => { const id = picker.value; inspect(id); draw(id); };
      const modelBox = at('model-output',h('div')), modelTitle = h('h3',generic ? 'Pinned source dialect' : 'Pinned SST artifact');
      const modelButton = button('show-model',generic ? 'Inspect pinned source dialect' : 'Inspect pinned SST model',() => run(() => {
        if (generic) { renderDialect(modelBox,model,id=>{inspect(id);draw(id);}); modelButton.hidden = true; return; }
        if (!window.knowledgeOntology?.render) throw new Error('The SST renderer is missing. Reopen the packaged app.');
        window.knowledgeOntology.render(modelBox,model,id=>{inspect(id);draw(id);}); modelButton.hidden = true;
      })); modelButton.hidden = !model;
      const target = at('target',h('select'));
      target.add(new Option('Current saved notebook','live'));
      for (const p of listed) if (p.id !== c.id) target.add(new Option(`${p.name} / ${when(p)} / ${p.has_model ? 'with model' : 'no model'}`,p.id));
      const modelChoice = at('compare-model',h('input')); modelChoice.type = 'checkbox';
      const chooseModel = h('label'); chooseModel.append(modelChoice,document.createTextNode(' Include the currently previewed model in this comparison'));
      function targetChanged() {
        comparisonRequest++; modelChoice.checked=false; chooseModel.hidden=target.value!=='live' || !api.getPreview(); diffBox.replaceChildren();
      }
      target.onchange=targetChanged; modelChoice.onchange=()=>{comparisonRequest++;diffBox.replaceChildren();};
      compare = button('compare','Compare selected versions',() => run(async () => {
        if (api.isBlocked()) return;
        const t = capture(), other = target.value==='live' ? null : t.view.checkpoints.find(p=>p.id===target.value);
        const withModel = !other && modelChoice.checked, input = api.getPreview();
        const request = ++comparisonRequest, targetId = target.value;
        requireResult(other !== undefined && (!withModel || ['carried','example','supplied','dialect'].includes(previewType(input))));
        const result = await api.call('compare_checkpoint',{...pinArgs(c),expected_revision:t.view.revision,
          ...(other ? {other_checkpoint_id:other.id} : withModel ? {model:input} : {})});
        if (current(t) && request === comparisonRequest && target.value === targetId &&
            modelChoice.checked === withModel && (!withModel || same(input,api.getPreview()))) {
          renderComparison(diffBox,result,data,t.view,other,withModel);
        }
      },true));
      const reflect = button('reflect','Reflect on checkpoint or selected item',() => run(async () => {
        const t = capture(), id = selected, request = ++reflectionRequest;
        const result = await api.call('reflect_checkpoint',{...pinArgs(c),...(id ? {item_id:id} : {})});
        if (current(t) && id === selected && request === reflectionRequest) renderReflection(reflectBox,result,data,id);
      }));
      diffBox = at('diff',h('div')); reflectBox = at('reflection',h('div')); diffBox.setAttribute('aria-live','polite'); reflectBox.setAttribute('aria-live','polite');
      fork = button('fork','Continue in a new notebook',() => {
        if (api.isBlocked()) return;
        armed = capture(); confirmation.hidden = false; cancel.focus();
      });
      const cancel = button('cancel-fork','Stay here',() => { disarm(); fork.focus(); });
      const confirm = button('confirm-fork','Confirm and open independent notebook',() => run(async () => {
        const t = armed; disarm(); if (!t || !current(t) || api.isBlocked()) return;
        let out;
        try {
          out = await api.call('fork_checkpoint',{...pinArgs(c),expected_revision:t.view.revision});
          if (!current(t)) return;
          requireResult(object(out) && positiveId(out.domain_id) && out.domain_id !== domain && out.revision === 0 &&
            Array.isArray(out.checkpoints) && !out.checkpoints.length && emptyDiff(out.diff) && keysEqual(out,s,documentKeys) &&
            same(out.carried_model,model));
          checkedForkEvidence(out,s);
        } catch (err) {
          if (/revision conflict|stale revision/i.test(err?.message)) throw err;
          uncertainForks.add(c.id);
          throw new Error('No completion could be verified for the independent notebook. Stay on the original and check private tool activity for a returned new ID; reading the original cannot tell whether a copy was created. Do not repeat the fork until you know its outcome.');
        }
        api.applyFork(out); render();
        setStatus(`Continued from ${c.name} in a new notebook. Keep its new private ID. The original still opens at its own latest revision.`);
      },true),'primary');
      confirmation = at('fork-confirmation',h('div',undefined,'note')); confirmation.hidden = true;
      confirmation.append(h('h4','Open an independent copy?'),h('p',`Start from ${c.name} (pinned revision ${c.revision}), not from the latest revision. Later changes and unsaved drafts will not be copied. No proposal will be accepted.`),
        h('p','Before continuing, keep the original private interview ID somewhere safe. If needed, return to the current notebook to find it under private controls. The original and its checkpoints stay available under that ID.'),actionRow(cancel,confirm));
      const continueBox = h('div',undefined,'data-section'); continueBox.append(h('h3','Continue from this point'),
        h('p','A fork creates a separate notebook and private ID. It does not rewind this one.','helper'),actionRow(fork),confirmation,
        h('p','Keep any original model or downstream artifacts separately. This pin is a private review point, not a published bundle. The discovery handoff contains interview fields only.','helper note'));
      review.replaceChildren(reviewRevision,title,h('p','Historical view. Editing the live notebook is paused; inspecting evidence here changes nothing.','helper'),actionRow(back),
        h('h3','Pinned working graph','data-section'),plot,label(picker,'Inspect a pinned item'),picker,evidence,
        h('p','Reflection reads only this saved evidence. No model provider is called.','helper'),actionRow(reflect),reflectBox,
        material(s),modelTitle,h('p',model ? `Included: ${generic ? 'source dialect' : model.example ? 'synthetic example' : 'supplied artifact'}. Separate from the working graph.` : 'No SST model was included in this checkpoint.','helper'),actionRow(modelButton),modelBox,
        h('h3','Compare versions','data-section'),h('p','Compare with the current saved notebook or another pin. A model comparison requires compatible models on both sides. A changed definition is not an observed execution.','helper'),
        label(target,'Compare this checkpoint to'),target,chooseModel,actionRow(compare),diffBox,continueBox);
      targetChanged(); inspect(''); draw(''); pinControls();
      // The host keeps the notebook inert until the read transaction unwinds.
      requestAnimationFrame(() => { if (title.isConnected && !review.hidden) title.focus(); });
    }
    render();
    return Object.freeze({render,reset});
  }
  window.checkpointPanel = Object.freeze({mount});
})();
