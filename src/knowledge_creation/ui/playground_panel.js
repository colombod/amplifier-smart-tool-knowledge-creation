/* Local adapter: the rule engine receives flat rows, never a notebook handle or a write callback. */
(() => {
  'use strict';
  const common = {scope:'lab', episode:'Session 12', tool:'File reader', call_id:'call-07'};
  const declaration = (version, native_event) => ({event:'kind.declared', kind:'tool.returned', version, native_event});
  const fixtures = [
    ['episode', {event:'episode.known', episode:common.episode, scope:common.scope}],
    ['class', {event:'tool.class', tool:common.tool, scope:common.scope}],
    ['request', {event:'tool.requested', ...common}],
    ['return', {event:'tool.returned', ...common}],
    ['core', declaration('v1',false)], ['native', declaration('v2',true)], ['unclassified', declaration('v3',null)]
  ];
  const templates = {blank:{}, started:{event:'tool.started', ...common},
    returned:{event:'tool.returned', ...common}, origin:declaration('v4',false)};
  // A quoted JSON string lets a one-line control round-trip a literal newline or leading quote.
  const displayText=s=>/[\r\n]|^"/u.test(s)?JSON.stringify(s):s;
  function inputText(text) {
    if(!text.startsWith('"')) return text;
    try { const parsed=JSON.parse(text);if(typeof parsed==='string') return parsed; } catch { /* incomplete edit */ }
    throw new Error('Finish the quoted JSON string, or use unquoted plain text.');
  }
  function decimalKey(text) {
    const m=/^(-?)(0|[1-9]\d*)(?:\.(\d+))?(?:e([+-]?\d+))?$/i.exec(text);
    if(!m || text.length>256) throw new Error('Enter a JSON number of at most 256 characters, or quote the exact value as text.');
    const fraction=m[3]||'', digits=(m[2]+fraction).replace(/^0+/,'');
    if(!digits) return '0';
    const significant=digits.replace(/0+$/,'');
    return `${m[1]}${significant}e${BigInt(m[4]||0)+BigInt(digits.length-significant.length-fraction.length)}`;
  }
  function exactNumber(text) {
    const n=Number(text);
    if(!Number.isFinite(n) || decimalKey(text)!==decimalKey(String(n)))
      throw new Error('Number would lose precision. Use Text or quote the exact value in the row.');
    return n;
  }
  function scratchFields(text,id) {
    let fields;
    try { fields=JSON.parse(text); } catch { throw new Error(`Finish ${id} as a flat JSON object.`); }
    // Inspect the original tokens: JSON.parse alone would overwrite duplicate keys and round numeric evidence.
    const keys=new Set(), tokens=/"(?:\\.|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
    for(const m of text.matchAll(tokens)) {
      if(!m[0].startsWith('"')) exactNumber(m[0]);
      else if(/^\s*:/.test(text.slice(m.index+m[0].length))) {
        const name=JSON.parse(m[0]);if(keys.has(name)) throw new Error(`Use unique field names in ${id}.`);keys.add(name);
      }
    }
    return fields;
  }
  const element = (tag, text, cls) => {
    const el=document.createElement(tag);
    if(text!==undefined) el.textContent=text;
    if(cls) el.className=cls;
    return el;
  };
  function notebookRows(view) {
    const rows=[], citations=new Map();
    for(const p of view.proposals || []) {
      if(p.status!=='accepted') continue;
      for(const i of p.supported_indices || []) {
        const id=`answer:${p.key}:${i+1}`;
        citations.set(id,[...(citations.get(id)||[]), ...p.citations]);
      }
    }
    for(const [key,values] of Object.entries(view.answers)) {
      (Array.isArray(values)?values:[values]).forEach((value,i)=>{
        if(value==='') return;
        const id=`answer:${key}:${i+1}`;
        rows.push({id,layer:'observed',label:`Saved answer: ${key}${Array.isArray(values)?` / entry ${i+1}`:''}`,
          fields:typeof value==='string'?{key,value}:{key,...value}});
      });
    }
    if(view.mapping) view.sample.rows.forEach((fields,i)=>rows.push({id:`sample:${i+1}`, layer:'observed',
      label:`Mapped ${view.sample.format.toUpperCase()} row ${i+1}`, fields}));
    return {rows,citations};
  }
  function mount(root) {
    const $=name=>root.querySelector(`#play-${name}`);
    const source=$('source'), mode=$('rule'), graph=$('network'), reasons=$('reason-list'), controls=$('rows');
    const ruleFields=['rule','field','type','equals','source-field','target-field','relation'], drafts=new Map();
    let view=null, activeSource=null, serial=0, scratch=new Map(), selectedId=null, selectedName='', selectionNotice='';
    const values=()=>Object.fromEntries([...ruleFields,'template'].map(id=>[id,$(id).value]));
    function remember() {
      if(!activeSource) return;
      const current=values(), previous=drafts.get(activeSource);
      drafts.set(activeSource,{values:current,initial:previous?.initial || current,serial,selectedId,selectedName,selectionNotice,
        rows:[...scratch].map(([id,text])=>({id,value:text.value}))});
    }
    function hasDrafts() {
      remember();
      return [...drafts.values()].some(d=>d.rows.length || ruleFields.some(id=>d.values[id]!==d.initial[id]));
    }
    function selectionStatus() {
      if($('selection')) $('selection').textContent=selectionNotice || (selectedId?`Inspecting ${selectedName}.`:'');
    }
    function observed() {
      if(activeSource==='notebook') return notebookRows(view);
      return {rows:fixtures.map(([key,fields])=>({id:`demo:${key}`,layer:'observed',label:`Synthetic ${key}`,fields})),
        citations:new Map()};
    }
    function setDefaults() {
      const demo=activeSource==='demo', map=demo?null:view.mapping;
      const row=map?view.sample.rows.find(r=>Object.hasOwn(r,map.source) && r[map.source]!=null
        && Object.hasOwn(r,map.target) && r[map.target]!=null):null;
      const field=demo?'event':row?Object.keys(row).find(k=>k!==map.source && k!==map.target) || map.source:'key';
      const literal=demo?'tool.requested':row?row[field]:'domain';
      $('field').value=displayText(field);$('type').value=literal===null?'null':typeof literal;
      $('equals').value=literal===null?'':displayText(String(literal));
      $('source-field').value=displayText(demo?'episode':map?.source || 'key');
      $('target-field').value=displayText(demo?'tool':map?.target || 'value');
      $('relation').value=displayText(demo?'requested':map?.label || 'has answer');
      mode.value=demo || (map && view.sample.rows.some(r=>r.event==='episode.known'))?'usage':'literal';
      $('template').value=activeSource==='demo'?'started':'blank';
    }
    function useSource(next) {
      remember();
      activeSource=next;source.value=next;scratch.clear();controls.replaceChildren();
      const draft=drafts.get(next);
      serial=draft?.serial || 0;selectedId=draft?.selectedId || null;selectedName=draft?.selectedName || '';
      selectionNotice=draft?.selectionNotice || '';
      if(draft) {
        for(const [id,value] of Object.entries(draft.values)) $(id).value=value;
        for(const row of draft.rows) appendRow(row.id,row.value);
      } else setDefaults();
      remember();
      $('reasons').open=false;update();
    }
    function refresh(fresh) {
      if(activeSource!==null && view?.domain_id!==fresh?.domain_id) reset();
      view=fresh;source.querySelector('[value=notebook]').disabled=!view;
      if(activeSource===null) useSource(view?'notebook':'demo');
      else update();
    }
    function reset() {
      view=null;activeSource=null;serial=0;scratch.clear();drafts.clear();
      selectedId=null;selectedName='';selectionNotice='';selectionStatus();
      for(const box of [controls,graph,reasons,$('fields')]) box.replaceChildren();
      for(const key of ['basis','sentence','count']) $(key).textContent='';
      for(const key of ['field','equals','source-field','target-field','relation']) $(key).value='';
      $('reasons').open=$('semantics').open=false;
    }
    function rule() {
      if(mode.value!=='literal') return {kind:mode.value};
      const text=$('equals').value, type=$('type').value;
      let equals=type==='string'?inputText(text):text;
      if(type==='null') equals=null;
      if(type==='boolean') {
        if(!['true','false'].includes(text)) throw new Error('Enter true or false for a Boolean literal.');
        equals=text==='true';
      }
      if(type==='number') {
        equals=exactNumber(text);
      }
      return {kind:'literal',field:inputText($('field').value),equals,source:inputText($('source-field').value),
        target:inputText($('target-field').value),relation:inputText($('relation').value)};
    }
    const describe = r => r.kind==='usage'?'Episode used tool: match a scoped start to a known episode and tool class. A request alone cannot establish use.':
      r.kind==='origin'?'Core kind at version: require an explicit non-native declaration for this name and version.':
      `When ${r.field || '(field)'} equals ${JSON.stringify(r.equals)}, connect ${r.source || '(source)'} to ${r.target || '(target)'} as "${r.relation || '(relationship)'}".`;
    function empty(message, hint) {
      const box=element('div',undefined,'play-blank');box.append(element('strong',message),element('p',hint,'helper'));
      graph.replaceChildren(box);
    }
    function appendRow(id,value) {
      const number=id.split(':')[1], group=element('fieldset'), text=element('textarea'), error=element('p',undefined,'helper');
      const name=element('label','Row fields (flat JSON object)');text.id=`play-row-${number}`;name.htmlFor=text.id;
      text.dataset.scratchJson='';text.maxLength=8192;text.rows=3;text.spellcheck=false;text.value=value;
      error.id=`${text.id}-error`;error.dataset.scratchError='';error.hidden=true;error.setAttribute('aria-live','polite');
      const remove=element('button','Remove scratch row'); remove.type='button';remove.dataset.removeScratch='';
      remove.onclick=()=>{scratch.delete(id);group.remove();update();$('add').focus();};
      text.oninput=update;
      group.append(element('legend',`Scratch row ${number}`),name,text,error,remove);controls.append(group);scratch.set(id,text);
      return text;
    }
    function addRow() {
      if(scratch.size>=16) return;
      const text=appendRow(`scratch:${++serial}`,JSON.stringify(templates[$('template').value],null,2));
      update();text.focus();text.scrollIntoView({block:'nearest'});
    }
    function update() {
      if(!activeSource) return;
      $('literal').hidden=mode.value!=='literal';$('equals').disabled=$('type').value==='null';
      $('add').disabled=scratch.size>=16;
      $('refresh').hidden=activeSource!=='notebook';
      const {rows,citations}=observed(), demo=activeSource==='demo';
      const basis=demo?'Built-in synthetic demo':`Current notebook / revision ${view.revision}`;
      $('basis').textContent=`${basis} / ${rows.length} read-only rows + ${scratch.size} scratch.`+
        (demo?' No notebook data.':view.mapping?` Saved mapping: ${view.mapping.source} to ${view.mapping.target} (${view.mapping.label}).`:
          view.sample?' The saved sample has no mapping; its rows are not included.':' No mapped sample.')+
        (!demo?' Drafts, pending and rejected proposals are excluded.':'');
      reasons.replaceChildren();$('sentence').textContent='';
      try {
        const invalid=[];
        for(const [id,entry] of scratch) {
          const error=entry.nextElementSibling, label=`Scratch row ${id.split(':')[1]}`;
          error.hidden=true;error.textContent='';entry.removeAttribute('aria-invalid');entry.removeAttribute('aria-describedby');
          try {
            const fields=scratchFields(entry.value,id), row={id,layer:'scratch',label,fields};
            // Reuse the engine's bounded flat-record validation without duplicating its scalar contract.
            window.playgroundEngine.project({rule:{kind:'origin'},records:[row]});
            rows.push(row);
          } catch(e) {
            error.textContent=`${label}: ${e.message} Edit this row to continue.`;
            error.hidden=false;entry.setAttribute('aria-invalid','true');entry.setAttribute('aria-describedby',error.id);
            invalid.push(error.textContent);
          }
        }
        if(invalid.length) throw new Error(`Fix the scratch evidence below. ${invalid.join(' ')}`);
        const current=rule(), sentence=describe(current);
        $('sentence').textContent=sentence;
        const result=window.playgroundEngine.project({rule:current,records:rows});
        const fields=new Set(rows.flatMap(row=>Object.keys(row.fields)));
        $('fields').replaceChildren(...[...fields].map(name=>new Option(displayText(name),displayText(name))));
        const byId=new Map(rows.map(row=>[row.id,row]));
        function witnesses(id) {
          const row=byId.get(id);
          return [{ref:`${row.label} (${id})`,quote:JSON.stringify(row.fields)},
            ...(citations.get(id)||[]).map(c=>({ref:`${c.kind}: ${c.locator}`,quote:c.excerpt}))];
        }
        const grounding = item => ({tier:'Rule hypothesis (not accepted)',rationale:`Matched rule: ${sentence} Basis: ${basis}.`,
          sources:item.sources.flatMap(witnesses)});
        const nodes=result.nodes.map(n=>({id:n.id,name:n.name,sst_type:'?',grounding:grounding(n)}));
        const edges=result.edges.map(e=>({id:e.id,from:e.from,to:e.to,semantic_label:e.label,label:e.label,edge_type:'derived',
          direction:'forward',grounding:grounding(e)}));
        const names=new Map([...nodes.map(n=>[n.id,`node "${n.name}"`]),
          ...edges.map(e=>[e.id,`link "${e.label}" (${nodes.find(n=>n.id===e.from).name} to ${nodes.find(n=>n.id===e.to).name})`])]);
        if(edges.length) selectionNotice='';
        if(selectedId && !names.has(selectedId)) {
          selectionNotice=`Previously inspected ${selectedName} was retracted: the current rule and evidence no longer support it. `+
            'Inspect evidence and nonmatches for missing witnesses.'+(edges.length?' Showing another result.':' No derived link remains.');
          selectedId=null;selectedName='';
        }
        $('count').textContent=`${edges.length} derived ${edges.length===1?'link':'links'}`;
        if(edges.length) {
          let initializing=true;
          window.knowledgeOntology.render(graph,{title:'Rule preview',nodes,edges},id=>{
            selectedId=id;selectedName=names.get(id) || '';
            if(!initializing) selectionNotice='';
            selectionStatus();remember();
          },selectedId);
          initializing=false;
        }
        else empty('No derived link',demo && mode.value==='usage'?'The demo has a request and return. Add a matching start below to test the rule.':
          'No complete match for this rule. Inspect the evidence below to see why.');
        selectionStatus();
        $('reasons').firstElementChild.textContent=`Inspect evidence and nonmatches (${rows.length} rows)`;
        for(const {id,matched,reason} of result.matches) {
          const row=byId.get(id), item=element('div',undefined,'review-item');
          item.append(element('strong',`${row.label} (${id})`),element('p',`${matched?'Matched':'No match'}: ${reason}`),
            element('pre',JSON.stringify(row.fields)));
          reasons.append(item);
        }
        if(!rows.length) reasons.append(element('p','No saved answers or mapped rows yet. Try the demo or add scratch evidence.'));
      } catch(e) {
        $('count').textContent='Not evaluated';$('reasons').firstElementChild.textContent='Inspect evidence and nonmatches';
        const help=e.message || 'Check the rule fields and the shape of each scratch row.';
        empty('Cannot evaluate this edit',help);reasons.append(element('p',help)); // Never retain a previous match on an incomplete edit.
        if($('selection')) $('selection').textContent=selectedId?
          `Inspection of ${selectedName} is unavailable while this edit is invalid. Fix the edit to evaluate its support.`:'';
      } finally {
        remember();
      }
    }
    source.onchange=()=>useSource(source.value);mode.onchange=update;$('type').onchange=update;
    for(const id of ['field','equals','source-field','target-field','relation']) $(id).oninput=update;
    $('add').onclick=addRow;
    function startNamedRule(name) {
      mode.value='literal';$('relation').value=displayText(name);$('field').value='';$('equals').value='';$('type').value='string';
      update();$('sentence').textContent='Only the relationship name was copied. Choose a field and a value to test against your evidence.';
      $('field').focus();
    }
    return {refresh,reset,startNamedRule,hasDrafts};
  }
  window.playgroundPanel=Object.freeze({mount});
})();