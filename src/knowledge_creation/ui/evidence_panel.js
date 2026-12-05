/* The basket is local to a saved revision. A saved note owns frozen copies of its witnesses. */
(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const h = (tag,text,cls) => {
    const n=document.createElement(tag);
    if (text!==undefined) n.textContent=text;
    if (cls) n.className=cls;
    return n;
  };
  const record = x => x!==null && typeof x==='object' && !Array.isArray(x);
  const scalar = x => x===null || ['string','number','boolean'].includes(typeof x);
  const json = x => JSON.stringify(x,null,2);
  const stable = x => JSON.stringify(x,(k,v)=>record(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v);
  const same = (a,b) => stable(a)===stable(b);
  const kinds = {raw:'Raw records',node:'Nodes',edge:'Edges'};
  const names = {comment:'Comment',question:'Clarification question',answer:'Written answer'};
  const coverage = {not_assessed:'not assessed',partial:'partial',witnessed:'witnessed'};
  function btn(text,fn,id) {
    const b=h('button',text); b.type='button'; b.onclick=fn; if (id) b.id=id; return b;
  }
  function fold(title,...body) {
    const d=h('details'); d.append(h('summary',title),...body); return d;
  }
  function labeled(parent,text,control) {
    const l=h('label',text); l.htmlFor=control.id; parent.append(l,control); return control;
  }
  function select(options) {
    const s=h('select'); s.replaceChildren(...options.map(([v,t])=>new Option(t,v))); return s;
  }
  function check(text,value) {
    const label=h('label',undefined,'ev-pick'), input=h('input'); input.type='checkbox'; input.value=value;
    label.append(input,h('span',text)); return {label,input};
  }
  const formatValue = x => typeof x==='string'?x:JSON.stringify(x);
  const scalarFields = entry => {
    const r=entry?.record;
    return entry?.layer==='sample' && record(r) ? r : record(r?.fields) ? r.fields : {};
  };
  function selectedTitle(e) {return `${e.kind}: ${e.label}`;}
  function originText(e) {
    const o=e.origin || {};
    return `${o.kind==='checkpoint'?'Pinned source':'Notebook'} / ${e.layer}${o.name?' / '+o.name:''}${Number.isInteger(o.revision)?' / revision '+o.revision:''}`;
  }
  function line(e) {
    if (e.endpoints) return `From ${e.endpoints.from.name} (${e.endpoints.from.type}) to ${e.endpoints.to.name} (${e.endpoints.to.type})`;
    const fields=Object.entries(scalarFields(e)).filter(([,v])=>scalar(v)).slice(0,4);
    const info=fields.map(([k,v])=>`${k}: ${formatValue(v)}`);
    if (e.kind==='node') info.unshift(`Type: ${e.record.type || e.record.sst_type || e.record.kind || 'not supplied'}`);
    return info.join(' / ');
  }
  function provenance(e,index) {
    const refs=e.witness_ids || [], parts=[h('p',originText(e),'helper')];
    if (refs.length) {
      const ul=h('ul');
      for (const id of refs) {const w=index.get(id);ul.append(h('li',w?`${w.label}: ${line(w)}`:id));}
      parts.push(h('strong','Witness records'),ul);
    }
    parts.push(h('pre',json(e.record),'ev-record'));
    return fold('Inspect record and provenance',...parts);
  }
  const requireReceipt = ok => {if (!ok) throw new Error('Unexpected interview state. Read the latest state before retrying.');};
  const examples = [
    ['Attempt and terminal','Which start and terminal belong to this specific call attempt in this scope? An error result is a terminal, not success. A missing result leaves completion open. Two possible matches make the pairing ambiguous.'],
    ['Containment or dispatch?','A parent contains a child in a trace. Which record actually witnesses a dispatch from that parent to that child? If the only edge is containment, leave dispatch unproven.'],
    ['Local build check','Which invocation and result refer to the same check, local revision and environment? State the criterion, such as exit code 0 for that invocation. A pass from another revision or environment is a counterexample, not support.'],
    ['Another domain','For a shipment, which receipt and inventory entry refer to the same delivery? A catalogue label names a type of item; it does not prove a particular item arrived.']
  ];
  function mount(container,api) {
    let view=null, index=new Map(), serial=0, limit=6;
    const chosen=new Set(), inputs=[];
    const panel=h('section',undefined,'card card-body evidence-panel');
    panel.setAttribute('aria-labelledby','evidence-heading');
    // Static controls stay mounted: a rejected save or a refresh must not replace typed text.
    panel.innerHTML=`
      <span class="eyebrow">Evidence / Review notebook</span>
      <h2 id="evidence-heading" tabindex="-1">Build an evidence note</h2>
      <p class="sub" id="evidence-basis"></p>
      <div class="actions"><button type="button" id="evidence-to-write">Go to writing</button><button type="button" id="evidence-to-review">Go to saved notes</button></div>
      <section id="evidence-vocabulary"></section>
      <section aria-labelledby="evidence-records-title"><h3 id="evidence-records-title">1. Choose records, nodes and edges</h3>
        <p class="helper">Select up to 12 items together. Inspect a record to see its provenance. A relationship label alone does not establish what happened.</p>
        <label for="evidence-search">Filter evidence by label, field, endpoint or value</label><input id="evidence-search" type="search" autocomplete="off">
        <div id="evidence-catalog" class="ev-list"></div>
        <div id="evidence-basket" class="note"></div><p id="evidence-notice" role="status" class="helper"></p>
      </section>
      <section aria-labelledby="evidence-compose"><h3 id="evidence-compose">2. Write about the selection</h3>
        <label for="evidence-kind">Type of note</label><select id="evidence-kind"><option value="comment">Comment</option><option value="question">Clarification question</option><option value="answer">Written answer</option></select>
        <label for="evidence-text" id="evidence-text-label">Your comment</label><textarea id="evidence-text" rows="3" maxlength="2048"></textarea>
        <p class="helper" id="evidence-kind-help"></p>
        <div id="evidence-examples"></div>
        <div id="evidence-requirements">
          <label for="evidence-rule">Rule or criterion for your target</label><textarea id="evidence-rule" rows="2" maxlength="2048"></textarea>
          <h4 class="data-section">Target requirements and gaps</h4>
          <p class="helper">Add one input per fact the rule needs. Attribute each to its own witnesses. Mark missing, ambiguous or contradicted inputs explicitly.</p>
          <div id="evidence-inputs"></div><button id="evidence-add-input" type="button">Add required input</button>
          <label for="evidence-counterexample">Counterexample: what would make this claim fail?</label><textarea id="evidence-counterexample" rows="2" maxlength="2048"></textarea>
        </div>
        <div class="actions"><button type="button" class="primary" id="evidence-save">Save note for review</button></div>
      </section>
      <section aria-labelledby="evidence-review-title"><h3 id="evidence-review-title" tabindex="-1">3. Review saved notes</h3>
        <p class="helper">Acceptance records a review decision. It does not fill missing inputs, prove a rule, or change the eight interview answers.</p><div id="evidence-notes"></div>
      </section>
      <section><h3>Evidence export</h3><p class="helper">Export accepted notes with their witnesses and limitations. Pending and rejected notes stay in the notebook. The separate discovery handoff contains the eight interview fields only.</p>
        <div class="actions"><button type="button" id="export-evidence">Export accepted evidence</button></div>
        <div id="evidence-export" hidden><label for="evidence-json">Evidence export (JSON)</label><textarea id="evidence-json" readonly rows="6" spellcheck="false"></textarea></div>
      </section>`;
    container.replaceChildren(panel);
    // Reflow after a host resize can move keyboard focus offscreen without firing a focus event.
    window.addEventListener('resize',()=>requestAnimationFrame(()=>{
      const active=document.activeElement;
      if (!active || !panel.contains(active) || !active.matches(':focus-visible')) return;
      const bounds=active.getBoundingClientRect();
      if (bounds.height && (bounds.bottom<=0 || bounds.top>=innerHeight)) active.scrollIntoView({block:'nearest'});
    }));
    const $=id=>get('evidence-'+id);
    $('to-write').onclick=()=>$('kind').focus();
    $('to-review').onclick=()=>$('review-title').focus();
    $('examples').append(fold('Examples: distinguish evidence from a claim',...examples.flatMap(([title,desc])=>[h('h4',title),h('p',desc,'helper')])));
    function mode() {
      const k=$('kind').value, isAnswer=k==='answer';
      $('text-label').textContent=k==='comment'?'Your comment':k==='question'?'What needs clarification?':'Your written conclusion';
      $('kind-help').textContent=isAnswer && view?.derivation ?
        'A derived answer needs a pinned source item, a rule, at least one required input with detail, and a counterexample. You can save and review a partial answer.' :
        isAnswer?'Explain what your evidence supports. Record a rule and any input that is still open.':'Describe the specific selection. This note will be pending until reviewed.';
      $('requirements').hidden=!isAnswer; controls();
    }
    function controls() {
      const unavailable=!view || api.isBlocked() || api.isBusy();
      $('save').disabled=unavailable; $('add-input').disabled=inputs.length>=12;
      $('notes').querySelectorAll('[data-decision]').forEach(b=>{b.disabled=unavailable;});
    }
    function notice(message) {$('notice').textContent=message;}
    function basket() {
      const box=$('basket');box.replaceChildren(h('strong',`Selected evidence (${chosen.size} / 12)`));
      if (!chosen.size) box.append(h('p','No evidence selected.','helper'));
      else {
        const ul=h('ul');for (const id of chosen) {
          const e=index.get(id),li=h('li'); li.append(h('span',`${selectedTitle(e)} / ${originText(e)}`));ul.append(li);
        }
        box.append(ul,btn('Clear selection',()=>{
          chosen.clear();relist();syncAttributions();basket();$('search').focus();
        }));
      }
    }
    function relist() {
      const box=$('catalog'), search=$('search').value.trim().toLowerCase();
      box.replaceChildren();
      for (const [kind,title] of Object.entries(kinds)) {
        const items=[...index.values()].filter(e=>e.kind===kind && (!search || [e.label,e.layer,line(e),json(e.record)].join(' ').toLowerCase().includes(search)));
        const group=h('fieldset');group.append(h('legend',`${title} (${items.length})`));
        if (!items.length) group.append(h('p',search?'No matching items.':'None in this revision.','helper'));
        for (const e of items.slice(0,limit)) {
          const row=h('div',undefined,'ev-item'), {input,label}=check(`${e.label} / ${originText(e)}`,e.id);
          input.checked=chosen.has(e.id);input.dataset.evidenceId=e.id;input.dataset.kind=kind;
          input.onchange=()=>{
            if (input.checked && chosen.size>=12) {input.checked=false;notice('Choose at most 12 items. Uncheck one to add another.');return;}
            input.checked?chosen.add(e.id):chosen.delete(e.id); notice('');basket();syncAttributions();
          };
          row.append(label,h('p',line(e),'helper'),provenance(e,index)); group.append(row);
        }
        if (items.length>limit) group.append(btn(`Show more ${title.toLowerCase()}`,()=>{
          const before=limit;limit+=12;relist();const focus=[...box.querySelectorAll(`[data-kind="${kind}"]`)][before];focus?.focus();
        }));
        box.append(group);
      }
    }
    $('search').oninput=()=>{limit=6;relist();};
    function showVocabulary(v) {
      const d=v.derivation, box=$('vocabulary');box.replaceChildren();
      $('basis').textContent=d ? `Target: ${d.target_domain}. Source: ${d.source.name}, pinned revision ${d.source.revision}. This notebook has its own key and decisions.` :
        'Use the saved evidence in this notebook to annotate a record, ask for clarification or write a supported answer.';
      if (!d) return;
      box.append(h('h3','Source vocabulary'),h('p','Declared types describe what can be represented. Individual records below show what was actually supplied. Neither is a conclusion about the target.','helper'));
      const model=d.source.artifact;
      if (model?.format==='source-dialect/v1') {
        box.append(h('p',`${model.name} / ${model.version}`),h('p',`Node types: ${model.node_types.join(', ') || 'none declared'}.`),h('p',`Relationship types: ${model.relationship_types.join(', ') || 'none declared'}.`));
      } else if (model) {
        box.append(h('p','SST types and relationships, as reported by the pinned artifact.'),
          h('p',`Node types: ${(model.node_types || []).join(', ') || 'none listed'}.`),
          h('p',`Relationships: ${(model.relationship_types || []).join(', ') || 'none listed'}.`));
      } else box.append(h('p','No source vocabulary was included. Use the pinned notebook records that are available.','helper'));
      const counts=Object.keys(kinds).map(k=>`${[...index.values()].filter(e=>e.kind===k && e.origin.kind==='checkpoint').length} ${kinds[k].toLowerCase()}`);
      box.append(h('h4','Source instances'),h('p',counts.join(', ')),h('h4','Target requirements'),
        h('p','State the rule in your own words, cite the inputs it requires, and leave gaps visible. Adding a source does not meet a target requirement.','helper'));
    }
    function addInput() {
      if (inputs.length>=12) return;
      const n=++serial, row=h('fieldset');row.dataset.inputRow='';
      const legend=h('legend','Required input');row.append(legend);
      const part=(key,tag,title,options)=>{
        const x=tag==='select'?select(options||[]):h(tag);x.id=`evidence-i${n}-${key}`;x.dataset.part=key;
        labeled(row,title,x);return x;
      };
      const name=part('name','input','Input name'), status=part('status','select','Support for this input',[
        ['missing','Missing'],['witnessed','Witnessed'],['ambiguous','Ambiguous'],['contradicted','Contradicted']]);
      name.maxLength=128;const detail=part('detail','textarea','What do the records show, or what is missing?');detail.rows=2;detail.maxLength=512;
      const witnesses=h('div');row.append(h('strong','Cite items from the selection'),witnesses);
      const match=part('match-record','select','Exact local field check (optional)');
      const fields=part('match-field','select','Field to compare'), equals=part('match-equals','input','Expected JSON scalar');
      equals.placeholder='For example: 0, true, null or "finished"';
      const help=h('p','A match checks one field and its type, not the whole conclusion. Without a check, "witnessed" is your attribution.','helper');row.append(help);
      const item={row,name,detail,status,witnesses,cites:new Set(),match,fields,equals};inputs.push(item);
      row.append(btn('Remove required input',()=>{
        inputs.splice(inputs.indexOf(item),1);row.remove();controls();$('add-input').focus();
      }));
      match.onchange=()=>{
        if (match.value) item.cites.add(match.value);
        syncInput(item);match.focus();
      };
      $('inputs').append(row);syncInput(item);controls();name.focus();
    }
    function syncInput(i) {
      const {cites,witnesses,match,fields,equals}=i;
      for (const id of cites) if (!chosen.has(id)) cites.delete(id);
      const before=match.value,field=fields.value;
      witnesses.replaceChildren();match.replaceChildren(new Option('No field check',''));
      for (const id of chosen) {
        const e=index.get(id),{label,input}=check(selectedTitle(e),id);input.checked=cites.has(id);input.dataset.inputEvidence='';
        input.onchange=()=>{
          if (input.checked) cites.add(id);
          else {cites.delete(id);if (match.value===id) {match.value='';syncFields();}}
        };
        witnesses.append(label);if (Object.values(scalarFields(e)).some(scalar)) match.add(new Option(selectedTitle(e),id));
      }
      if (!chosen.size) witnesses.append(h('p','Choose evidence above to attribute it to this input.','helper'));
      // Do not silently weaken a checked criterion to an untested curator attribution.
      if (before && !chosen.has(before)) {
        match.add(new Option('Previous record unavailable: choose a record or explicitly omit the check','!old'));
        match.value='!old';
      } else match.value=before;
      function syncFields() {
        const keys=Object.entries(scalarFields(index.get(match.value))).filter(([,v])=>scalar(v)).map(([k])=>k);
        fields.replaceChildren(new Option('Select field',''),...keys.map(k=>new Option(k,k)));
        if (keys.includes(field)) fields.value=field;
        fields.disabled=equals.disabled=!match.value;
      }
      syncFields();
    }
    function syncAttributions() {inputs.forEach(syncInput);}
    function resolveWorking(kind,item) {
      const current=api.getView();
      if (!view || view!==current || !Array.isArray(current.evidence_catalog) || api.isBlocked() || api.isBusy() || !['node','edge'].includes(kind) ||
          !record(item) || typeof item.id!=='string' || !item.id) return null;
      const records=current.graph?.[kind==='edge'?'edges':'nodes'];
      if (!Array.isArray(records)) return null;
      const live=records.filter(r=>r?.id===item.id);
      if (live.length!==1 || !same(live[0],item)) return null;
      const matches=current.evidence_catalog.filter(e=>e?.kind===kind && e.layer==='working' &&
        e.origin?.kind==='notebook' && e.record?.id===item.id);
      if (matches.length!==1 || !same(matches[0].record,item)) return null;
      const entry=matches[0];
      return typeof entry.id==='string' && entry.id && current.evidence_catalog.filter(e=>e?.id===entry.id).length===1 &&
        same(index.get(entry.id),entry) ? entry : null;
    }
    function useWorking(kind,item) {
      const entry=resolveWorking(kind,item);
      if (!entry) {notice('This working item is unavailable or ambiguous. Inspect a current saved node or link again.');return false;}
      if (chosen.has(entry.id)) notice('This item is already selected. Your writing and citations were kept.');
      else if (chosen.size>=12) {
        notice('Choose at most 12 items. Uncheck one to add another.');$('search').focus();return false;
      } else {
        chosen.add(entry.id);relist();basket();syncAttributions();
        notice('Working evidence added to the selection. Your writing and citations were kept. Nothing was saved or accepted.');
      }
      $('kind').focus();return true;
    }
    $('kind').onchange=mode;$('add-input').onclick=addInput;
    function invalid(message,control) {
      control.setCustomValidity(message); control.reportValidity();control.focus();
      // A validation message is a prompt, not a saved state.
      control.setCustomValidity(''); return null;
    }
    function draft() {
      const kind=$('kind').value,text=$('text').value.trim(), selection=[...chosen];
      if (!selection.length) {notice('Choose at least one record, node or edge.');$('search').focus();return null;}
      if (!text) return invalid('Write a note before saving.',$('text'));
      const payload={kind,text,selection};
      if (kind!=='answer') return payload;
      const rule=$('rule').value.trim(),counterexample=$('counterexample').value.trim(),required_inputs=[];
      if (view.derivation) {
        if (!selection.some(id=>index.get(id).origin.kind==='checkpoint')) {notice('A derived answer needs at least one item from its pinned source.');$('search').focus();return null;}
        if (!rule) return invalid('State the rule you are applying.',$('rule'));
        if (!inputs.length) {addInput();return invalid('Name a required input.',inputs[0].name);}
        if (!counterexample) return invalid('Describe something that would undermine this claim.',$('counterexample'));
      }
      for (const i of inputs) {
        const name=i.name.value.trim(),detail=i.detail.value.trim(),status=i.status.value,evidence_ids=[...i.cites];
        if (!name) return invalid('Name this input.',i.name);
        if (!detail) return invalid('Explain the support or gap for this input.',i.detail);
        if (status==='witnessed' && !evidence_ids.length) return invalid('Cite at least one selected witness for this input.',i.status);
        const r={name,status,evidence_ids,detail};
        if (i.match.value) {
          if (!chosen.has(i.match.value)) return invalid('Select a current record or explicitly choose No field check.',i.match);
          if (!i.fields.value) return invalid('Select a field from the chosen record.',i.fields);
          let expected;try {expected=JSON.parse(i.equals.value);} catch {}
          if (!scalar(expected) || (typeof expected==='number' && !Number.isFinite(expected))) return invalid('Enter a JSON scalar: text in double quotes, a number, true, false or null.',i.equals);
          r.match={evidence_id:i.match.value,field:i.fields.value,equals:expected};
        }
        required_inputs.push(r);
      }
      if (rule) payload.rule=rule;
      if (counterexample) payload.counterexample=counterexample;
      if (required_inputs.length) payload.required_inputs=required_inputs;
      return payload;
    }
    function clearDraft() {
      chosen.clear();inputs.length=0;$('inputs').replaceChildren();
      for (const key of ['text','rule','counterexample']) $(key).value='';
      $('kind').value='comment';mode();
    }
    function dirty() {return Boolean(chosen.size || inputs.length || ['text','rule','counterexample'].some(key=>$(key).value));}
    function checkHead(before,out) {
      requireReceipt(api.getView()===before && out.domain_id===before.domain_id && out.revision===before.revision+1 &&
        same(out.answers,before.answers) && same(out.derivation,before.derivation) && Array.isArray(out.evidence_notes));
    }
    $('save').onclick=()=>{
      if (!view || api.isBlocked() || api.isBusy()) return;
      const args=draft(), before=view; if (!args) return;
      void api.run(async()=>{
        const out=await api.call('save_evidence_note',{domain_id:before.domain_id,expected_revision:before.revision,...args});
        checkHead(before,out);const next=out.evidence_notes.at(-1);
        const required=args.required_inputs || [];
        requireReceipt(out.evidence_notes.length===before.evidence_notes.length+1 && same(out.evidence_notes.slice(0,-1),before.evidence_notes) &&
          next?.status==='pending' && next.kind===args.kind && next.text===args.text && same(next.selection,args.selection) &&
          same(next.evidence,args.selection.map(id=>index.get(id))) && next.rule===(args.rule ?? null) &&
          next.counterexample===(args.counterexample ?? null) && Array.isArray(next.required_inputs) &&
          next.required_inputs.length===required.length && next.required_inputs.every(({match_result,...input},i)=>{
            if (!same(input,required[i])) return false;
            if (!input.match) return match_result===null;
            const {evidence_id,field,equals}=input.match, values=scalarFields(index.get(evidence_id));
            return match_result===(!Object.hasOwn(values,field)?'unavailable':same(values[field],equals)?'matched':'mismatched');
          }) && next.coverage===(required.length ? required.every(i=>i.status==='witnessed')?'witnessed':'partial' : 'not_assessed'));
        // Validate and install first. If any boundary fails, the editor stays intact.
        api.apply(out);clearDraft();relist();basket();notice('');
        api.info('Note saved for review. Nothing was accepted.');focusNote(next.id);
      },true);
    };
    function focusNote(id) {
      requestAnimationFrame(()=>[...$('notes').children].find(n=>n.dataset.noteId===id)?.focus());
    }
    function decide(note,decision) {
      const before=view;if (!before || api.isBlocked() || !before.evidence_notes.includes(note) || note.status!=='pending') return;
      void api.run(async()=>{
        const out=await api.call('save_evidence_review',{domain_id:before.domain_id,expected_revision:before.revision,note_id:note.id,decision});
        checkHead(before,out);const next=out.evidence_notes.find(n=>n.id===note.id);
        requireReceipt(next?.status===(decision==='accept'?'accepted':'rejected') && next.reviewed_revision===out.revision &&
          same(next,{...note,status:next.status,reviewed_revision:next.reviewed_revision,reviewed_in:next.reviewed_in}) &&
          out.evidence_notes.length===before.evidence_notes.length && same(out.evidence_notes.filter(n=>n.id!==note.id),before.evidence_notes.filter(n=>n.id!==note.id)));
        api.apply(out);api.info(`Note ${next.status}. Evidence coverage is unchanged.`);focusNote(note.id);
      },true);
    }
    function renderNote(note) {
      const card=h('article',undefined,'ev-note'), frozen=new Map(note.evidence.map(e=>[e.id,e]));
      card.tabIndex=-1;card.dataset.noteId=note.id;card.dataset.status=note.status;card.dataset.coverage=note.coverage;
      card.append(h('h4',`${names[note.kind]} / ${note.status}`),h('p',`Review: ${note.status}. Evidence coverage: ${coverage[note.coverage]}.`,'ev-status'),h('p',note.text,'readable'));
      if (note.rule) card.append(h('strong','Rule'),h('p',note.rule,'readable'));
      if (note.required_inputs.length) {
        const dl=h('dl');
        for (const r of note.required_inputs) {
          dl.append(h('dt',`${r.name} / ${r.status}`),h('dd',r.detail));
          if (r.evidence_ids.length) dl.append(h('dd','Cites: '+r.evidence_ids.map(id=>frozen.get(id)?.label || id).join('; ')));
          if (r.match) dl.append(h('dd',`Local field check: ${frozen.get(r.match.evidence_id)?.label || r.match.evidence_id} / ${r.match.field} equals ${json(r.match.equals)}: ${r.match_result}.`));
          else if (r.status==='witnessed') dl.append(h('dd','Witnessed by curator attribution; no field match was tested.'));
        }card.append(dl);
      }
      if (note.counterexample) card.append(h('strong','Counterexample'),h('p',note.counterexample,'readable'));
      const details=fold(`Frozen evidence (${frozen.size})`);
      for (const e of frozen.values()) details.append(h('h4',selectedTitle(e)),h('p',line(e)),provenance(e,frozen));
      card.append(details);
      if (note.status==='pending') {
        const row=h('div',undefined,'actions');
        for (const [value,title] of [['accept','Accept note'],['reject','Reject note']]) {const b=btn(title,()=>decide(note,value));b.dataset.decision=value;row.append(b);}
        card.append(row);
      }return card;
    }
    get('export-evidence').onclick=()=>void api.run(async()=>{
      const before=view,out=await api.call('export_evidence',{domain_id:before.domain_id});
      requireReceipt(api.getView()===before && out.format==='interview-evidence/v1' && out.revision===before.revision &&
        same(out.derivation,before.derivation) && same(out.evidence_notes,before.evidence_notes.filter(n=>n.status==='accepted')));
      $('json').value=json(out);$('export').hidden=false;api.info(`Exported ${out.evidence_notes.length} accepted notes at revision ${out.revision}.`);requestAnimationFrame(()=>$('json').focus());
    });
    function render() {
      const next=api.getView();
      if (!next) {reset();return;}
      if (next===view) {controls();return;}
      const previous=view,changed=previous && next.domain_id!==previous.domain_id;
      if (changed) reset();
      view=next;
      requireReceipt(Array.isArray(next.evidence_catalog) && Array.isArray(next.evidence_notes));
      index=new Map(next.evidence_catalog.map(e=>[e.id,e]));
      if (!changed && previous && previous.revision!==next.revision && chosen.size) {
        // Even stable IDs may refer to a new mapping. Never silently reuse a basket after a revision change.
        chosen.clear();notice('Revision changed. Your writing was kept. Reselect evidence and cite it again against the current revision.');
      }
      showVocabulary(next);relist();basket();syncAttributions();mode();
      $('notes').replaceChildren(...(next.evidence_notes.length?next.evidence_notes.map(renderNote):[h('p','No notes saved yet.','helper')]));
      $('json').value='';$('export').hidden=true;controls();
    }
    function reset() {
      view=null;index.clear();clearDraft();limit=6;$('search').value='';
      for (const key of ['notes','catalog','vocabulary','basket']) $(key).replaceChildren();
      $('basis').textContent='';$('json').value='';$('export').hidden=true;notice('');
    }
    return Object.freeze({render,controls,reset,dirty,resolveWorking,useWorking});
  }
  window.evidencePanel=Object.freeze({mount});
})();