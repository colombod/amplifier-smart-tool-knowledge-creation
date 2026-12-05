/* Checkpoint results are private, request-bound views. A historical view never becomes the live editor. */
(() => {
  'use strict';
  const fields = {domain:'Domain', intent:'Intent', scope_in:'In scope', scope_out:'Out of scope',
    focal_points:'Focal points', principles:'Principles', stage2_notes:'Possible types', relationships:'Possible relationships'};
  const documentKeys = ['answers','sample','mapping','proposals','gaps','question','graph'];
  const groups = ['added','removed','changed'];
  const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const string = v => typeof v === 'string';
  const strings = v => Array.isArray(v) && v.every(string);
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
  function requireResult(ok) {
    if (!ok) throw new Error('Unexpected interview state. No unverified result was opened. Read the latest state before retrying.');
  }
  const itemBrief = i => object(i) && string(i.id) && !!i.id && string(i.kind) && string(i.label);
  const validDiff = d => object(d) && groups.every(k => Array.isArray(d[k]) && d[k].every(itemBrief));
  const emptyDiff = d => validDiff(d) && groups.every(k => d[k].length === 0);
  function validGraph(g, model = false) {
    if (!object(g) || !Array.isArray(g.nodes) || !Array.isArray(g.edges)) return false;
    const nodeIds = new Set(g.nodes.map(n => n?.id)), ids = new Set();
    return [...g.nodes,...g.edges].every((i,index) => {
      if (!object(i) || !string(i.id) || !i.id || ids.has(i.id)) return false;
      ids.add(i.id);
      const edge = index >= g.nodes.length;
      if (edge && (!nodeIds.has(i.from) || !nodeIds.has(i.to))) return false;
      if (!model) return itemBrief(i) && Array.isArray(i.sources) && i.sources.every(s => object(s) && string(s.kind));
      const gnd = i.grounding;
      if (gnd !== undefined && (!object(gnd) || (gnd.sources !== undefined && !(Array.isArray(gnd.sources) &&
        gnd.sources.every(s => object(s) && string(s.ref) && string(s.quote)))) ||
        (gnd.derived_from !== undefined && !strings(gnd.derived_from)))) return false;
      return edge ? string(i.semantic_label) && ['ST0','ST1','ST2','ST3'].includes(i.edge_type) :
        string(i.name) && ['e','t','c','?'].includes(i.sst_type);
    });
  }
  const validModel = m => validGraph(m,true) && typeof m.example === 'boolean' && Array.isArray(m.unresolved);
  function validSnapshot(s) {
    if (!allowed(s,['revision','diff',...documentKeys]) || !revision(s.revision) || !validGraph(s.graph) || !validDiff(s.diff) ||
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
    return result;
  }
  function previewType(p) {
    if (p === null) return 'none';
    if (allowed(p,['text']) && string(p.text) && p.text.trim()) return 'supplied';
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
        h('h4','Unresolved source gaps'),s.gaps.length ? list(s.gaps,g => h('span',g)) : h('p','None recorded.')));
    return box;
  }
  function evidenceEntry(s) {
    if (s.kind === 'answer') return `${fields[s.key] || s.key}${Number.isInteger(s.index) ? `, item ${s.index+1}` : ''}: ${valueText(s.value)}`;
    if (s.kind === 'citation') return `${s.source_kind} / ${s.locator}: ${s.excerpt}`;
    if (s.kind === 'cell') return `${s.format} row ${s.row}, ${s.column}: ${valueText(s.value)}`;
    if (s.kind === 'row' && s.source && s.target) return `${s.format} row ${s.row}: ${s.source.column} = ${valueText(s.source.value)}, ${s.target.column} = ${valueText(s.target.value)}`;
    return valueText(s);
  }
  function renderComparison(box,result,data,view,target,withModel) {
    const d = result.diff, m = result.model_comparison;
    const comparable = data.checkpoint.has_model && (target ? target.has_model : withModel);
    requireResult(same(result.checkpoint,data.checkpoint) && same(result.target_checkpoint,target) && result.current_revision === view.revision && validDiff(d) &&
      strings(result.changed_fields) && result.changed_fields.every(f => ['sample','mapping','proposals','gaps',...Object.keys(fields).map(k => 'answers.'+k)].includes(f)) &&
      object(m) && m.status === (comparable ? 'compared' : 'not_comparable') && string(m.note));
    const destination = target ? `${target.name} (${when(target)})` : `live revision ${view.revision}`;
    requireResult(Array.isArray(result.working_changes));
    const changes = new Map(result.working_changes.map(r=>[r.id,r]));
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
      h('h4','SST model changes','data-section'),h('p',`SST comparison / ${m.status.replaceAll('_',' ')}: ${m.note}`,'helper'));
    if (comparable) for (const [key,title] of [['nodes','Nodes'],['edges','Relationships']]) {
      requireResult(object(m[key]) && groups.every(g => Array.isArray(m[key][g])));
      output.push(h('h4',title));
      for (const kind of groups) {
        const rows = m[key][kind], heading = kind[0].toUpperCase()+kind.slice(1);
        const part = fold(`${heading}: ${rows.length}`,list(rows,row => {
          const changed = kind === 'changed', item = changed ? row.after : row;
          requireResult(item && string(item.id) && (!changed || (row.id === item.id && row.before?.id === item.id && strings(row.fields))));
          const name = key === 'nodes' ? item.name : item.semantic_label;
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
  function renderReflection(box,result,data,id) {
    requireResult(allowed(result,['checkpoint','reflection']) && same(result.checkpoint,data.checkpoint));
    const r = result.reflection, expected = layerItems(data).filter(row => row.item.id === id);
    requireResult(object(r) && object(r.counts) && Object.values(r.counts).every(revision) &&
      strings(r.unanswered) && strings(r.explicit_gaps) && strings(r.limits) && Array.isArray(r.items) &&
      r.items.length === expected.length && expected.every(e => r.items.some(i => same(i,e))));
    const {nodes,edges} = data.snapshot.graph;
    const output = [h('h4',id ? 'Reflection on the selected item' : 'Reflection on the checkpoint'),
      h('p',`${nodes.length} working nodes, ${edges.length} working links. `+
        `${r.counts.pending} pending proposals; ${r.counts.accepted} accepted; ${r.counts.rejected} rejected.`),
      h('p',`Unanswered: ${r.unanswered.join(', ') || 'none'}.`),h('p',`Explicit gaps: ${r.explicit_gaps.join(', ') || 'none'}.`)];
    for (const row of r.items) output.push(h('strong',`${row.layer === 'working' ? 'Working graph' : 'SST model'} / ${row.kind}`),readValue(row.item));
    output.push(h('strong','Limits'),list(r.limits,t => h('span',t)));
    box.replaceChildren(...output);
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
    const save = button('save','Pin saved revision',() => run(savePin,true),'primary');
    const catalog = at('list',h('div')), count = h('h3');
    const modelLabel = label(select,'SST model to pin');
    const status = at('status',h('p',undefined,'helper')); status.setAttribute('role','status');
    const review = at('review',h('section')); review.hidden = true;
    live.append(h('p','Pin a named copy of the saved answers, graph and evidence. Unsaved edits stay in the live notebook.','helper'),
      label(name,'Checkpoint name'),name,nameHelp,modelLabel,select,explanation,actionRow(save),count,catalog);
    count.className = 'data-section'; root.append(top,heading,live,review,status); container.replaceChildren(root);
    const run = (fn,guarded = false) => api.run(fn,guarded);
    const pinArgs = c => ({domain_id:domain,checkpoint_id:c.id});
    function capture() {
      const v = api.getView();
      requireResult(v && positiveId(domain) && v.domain_id === domain && v.revision === head && summaries(v));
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
      setStatus(''); root.hidden = true;
    }
    function pinControls() {
      const p = previewType(preview), blocked = api.isBlocked();
      const nameValid = validName(name.value);
      nameHelp.textContent = name.value && !nameValid ? 'Use 1 to 80 characters, without outer spaces or control characters.' : 'Use a unique name, up to 80 characters.';
      name.setAttribute('aria-invalid',String(!!name.value && !nameValid));
      save.disabled = !!data || blocked || !listed || !nameValid || p === 'invalid' || (p !== 'none' && !['include','exclude'].includes(select.value));
      if (blocked) explanation.textContent = 'Read the latest revision before saving or comparing. Your checkpoint name stays here.';
      else if (p === 'invalid') explanation.textContent = 'This preview cannot be identified. Preview the intended model again before pinning.';
      else if (p === 'none') explanation.textContent = 'No model was previewed in this notebook. The pin will contain the working graph only.';
      else {
        const model = p === 'carried' ? (api.getView()?.carried_model?.example ? 'carried synthetic example' : 'carried supplied artifact') :
          p === 'example' ? 'synthetic example' : 'supplied artifact';
        explanation.textContent = `Last successful SST preview: ${model}. ` + (select.value === 'include' ? 'This exact preview will be included.' :
          select.value === 'exclude' ? 'This checkpoint will exclude the SST model. The live preview stays here.' : 'Choose whether this checkpoint should include it. Unpreviewed text edits are not used.');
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
          ['','Choose model inclusion'],['include','Include the last successful SST preview'],['exclude','Exclude the SST model']];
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
            h('p',`Pinned ${when(c)} / ${c.has_model ? 'SST model included' : 'No SST model'}`,'helper'));
          const open = button(null,'Review checkpoint',() => run(() => openPin(c))); open.dataset.checkpointId = c.id;
          open.setAttribute('aria-label',`Review checkpoint ${c.name}`); row.append(text,open); return row;
        }) : [h('p','No saved checkpoints yet.','helper')]));
      }
      pinControls();
    }
    name.oninput = select.onchange = pinControls;
    async function savePin() {
      const t = capture(), v = t.view, nameText = name.value, source = api.getPreview(), p = previewType(source);
      if (data || api.isBlocked()) return;
      if (!validName(nameText)) throw new Error('Use a name of 1 to 80 characters, with no leading or trailing space or control characters.');
      if (!same(preview,source) || p === 'invalid' || (p !== 'none' && !['include','exclude'].includes(select.value))) {
        render(); throw new Error('Review the last successful SST preview and choose whether to include it.');
      }
      const include = p !== 'none' && select.value === 'include';
      const out = await api.call('save_checkpoint',{domain_id:domain,expected_revision:v.revision,name:nameText,...(include ? {model:{...source}} : {})});
      if (!current(t)) return;
      requireResult(object(out) && out.domain_id === domain && out.revision === v.revision+1 && summaries(out) &&
        out.checkpoints.length === v.checkpoints.length+1 && v.checkpoints.every((c,i) => same(c,out.checkpoints[i])) &&
        keysEqual(out,v,documentKeys) && same(out.carried_model,v.carried_model) && emptyDiff(out.diff));
      const pin = out.checkpoints.at(-1);
      requireResult(pin.name === nameText.normalize('NFC') && pin.revision === v.revision && pin.has_model === include && pin.captured_at !== null);
      api.applySaved(out); name.value = ''; if (include || p !== 'none') select.value = ''; render();
      setStatus(`Pinned ${pin.name} at revision ${pin.revision}. ${include ? 'SST model included.' : 'No SST model included.'}`);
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
          `${layer === 'working' ? 'Working graph' : 'SST'} ${kind}: ${item.label || item.name || item.semantic_label}`);
        picker.append(new Option(labels.join(' / '),id));
      }
      function inspect(id) {
        if (id !== selected) reflectBox.replaceChildren(); selected = id; picker.value = id;
        reflect.textContent=id ? `Reflect on ${picker.selectedOptions[0].textContent}` : 'Reflect on whole checkpoint';
        const rows = items.filter(row => row.item.id === id);
        evidence.replaceChildren();
        if (!rows.length) { evidence.append(h('p','Select a pinned node or link to inspect its evidence.')); return; }
        for (const {layer,item} of rows) {
          if (layer === 'model') { evidence.append(h('h4',`SST artifact: ${item.name || item.semantic_label}`),
            h('p','Classification is reported by the artifact. It does not type the working graph.','helper'),readValue(item)); continue; }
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
      const modelBox = at('model-output',h('div')), modelTitle = h('h3','Pinned SST artifact');
      const modelButton = button('show-model','Inspect pinned SST model',() => run(() => {
        if (!window.knowledgeOntology?.render) throw new Error('The SST renderer is missing. Reopen the packaged app.');
        window.knowledgeOntology.render(modelBox,model,id=>{inspect(id);draw(id);}); modelButton.hidden = true;
      })); modelButton.hidden = !model;
      const target = at('target',h('select'));
      target.add(new Option('Current saved notebook','live'));
      for (const p of listed) if (p.id !== c.id) target.add(new Option(`${p.name} / ${when(p)} / ${p.has_model ? 'with SST' : 'no SST'}`,p.id));
      const modelChoice = at('compare-model',h('input')); modelChoice.type = 'checkbox';
      const chooseModel = h('label'); chooseModel.append(modelChoice,document.createTextNode(' Include the currently previewed SST model in this comparison'));
      function targetChanged() {
        modelChoice.checked=false; chooseModel.hidden=target.value!=='live' || !api.getPreview(); diffBox.replaceChildren();
      }
      target.onchange=targetChanged; modelChoice.onchange=()=>diffBox.replaceChildren();
      compare = button('compare','Compare selected versions',() => run(async () => {
        if (api.isBlocked()) return;
        const t = capture(), other = target.value==='live' ? null : t.view.checkpoints.find(p=>p.id===target.value);
        const withModel = !other && modelChoice.checked, input = api.getPreview();
        requireResult(other !== undefined && (!withModel || ['carried','example','supplied'].includes(previewType(input))));
        const result = await api.call('compare_checkpoint',{...pinArgs(c),expected_revision:t.view.revision,
          ...(other ? {other_checkpoint_id:other.id} : withModel ? {model:input} : {})});
        if (current(t)) renderComparison(diffBox,result,data,t.view,other,withModel);
      },true));
      const reflect = button('reflect','Reflect on checkpoint or selected item',() => run(async () => {
        const t = capture(), id = selected;
        const result = await api.call('reflect_checkpoint',{...pinArgs(c),...(id ? {item_id:id} : {})});
        if (current(t) && id === selected) renderReflection(reflectBox,result,data,id);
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
            Array.isArray(out.checkpoints) && !out.checkpoints.length && emptyDiff(out.diff) && keysEqual(out,s,documentKeys) && same(out.carried_model,model));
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
        h('p','Keep any original SST bundle or downstream artifacts separately. This pin is a private review point, not a published bundle. The discovery handoff contains interview fields only.','helper note'));
      review.replaceChildren(reviewRevision,title,h('p','Historical view. Editing the live notebook is paused; inspecting evidence here changes nothing.','helper'),actionRow(back),
        h('h3','Pinned working graph','data-section'),plot,label(picker,'Inspect a pinned item'),picker,evidence,
        h('p','Reflection reads only this saved evidence. No model provider is called.','helper'),actionRow(reflect),reflectBox,
        material(s),modelTitle,h('p',model ? `Included: ${model.example ? 'synthetic example' : 'supplied artifact'}. Separate from the working graph.` : 'No SST model was included in this checkpoint.','helper'),actionRow(modelButton),modelBox,
        h('h3','Compare versions','data-section'),h('p','Compare with the current saved notebook or another pin. An SST comparison requires models on both sides. A changed definition is not an observed execution.','helper'),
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
