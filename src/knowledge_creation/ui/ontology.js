/* Offline view of the supplied model. Layout, selection and zoom never change the evidence. */
(() => {
  'use strict';
  const html = (tag, text) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const svg = (tag, attrs = {}, text) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const types = new Map([['e','Event'], ['t','Thing'], ['c','Concept']]);
  const relations = new Map([['ST0','NEAR'], ['ST1','LEADS_TO'], ['ST2','CONTAINS'], ['ST3','EXPRESSES']]);
  const arrows = new Map([['ST1','arrow'], ['ST2','diamond'], ['ST3','open']]);
  const nodeFont = '600 14px system-ui', edgeFont = '500 12px system-ui';
  const pretty = s => String(s).replace(/[_\s]+/gu, ' ').trim();
  const mounts = new WeakMap();
  let sequence = 0;

  const styles = `
    .ontology-viz {min-width:0;--plane:var(--card);--wire:#617080;--event:#267357;--thing:#396799;--concept:#78519a;--unknown:#8b6026}
    :root[data-theme=dark] .ontology-viz {--wire:#aebfc5;--event:#90d3b2;--thing:#9fc5f2;--concept:#cdb3ee;--unknown:#e4bd86}
    .ontology-viz .atlas {display:flex;overflow:auto;overflow-anchor:none;min-width:0;overscroll-behavior:contain;touch-action:pan-x pan-y;
      border:1px solid var(--line);border-radius:7px;background:var(--plane);cursor:grab}
    .ontology-viz .atlas:focus-visible {outline-offset:-3px}.ontology-viz .atlas.is-panning {cursor:grabbing;user-select:none}
    .ontology-viz .atlas>svg {display:block;flex:none;min-width:0;max-width:none;max-height:none;margin:auto}
    .ontology-viz .tools,.ontology-viz .zoom-tools,.ontology-viz .legend,.ontology-viz .swatch,.ontology-viz .find-tools {display:flex;align-items:center;flex-wrap:wrap;gap:.45rem}
    .ontology-viz .tools {justify-content:space-between;margin:.5rem 0}.ontology-viz .tools strong {font-size:.93rem}
    .ontology-viz .total,.ontology-viz .legend,.ontology-viz .zoom-tools output {color:var(--muted);font-size:.8rem}
    .ontology-viz .total {margin-left:.55rem}.ontology-viz .zoom-tools {gap:.2rem}.ontology-viz .zoom-tools output {min-width:4ch;text-align:center;font-variant-numeric:tabular-nums}
    .ontology-viz .zoom-tools button {min-height:30px;min-width:31px;padding:.18rem .45rem;font-size:.88rem}
    .ontology-viz .legend {margin:.45rem 0;gap:.25rem .85rem}.ontology-viz .swatch {gap:.25rem;flex-wrap:nowrap}.ontology-viz .swatch svg {width:24px;height:14px}
    .ontology-viz .find-tools {margin:.5rem 0}.ontology-viz .find-tools input,.ontology-viz .find-tools select {min-width:0;max-width:100%;padding:.4rem .55rem;font-size:.85rem}
    .ontology-viz .find-tools input {flex:1 1 9rem}.ontology-viz .find-tools select {flex:2 1 13rem}
    .ontology-viz .trace {margin-top:.65rem;padding:.75rem 1rem;border-left:3px solid var(--focus);background:var(--paper);border-radius:4px;overflow-wrap:anywhere}
    .ontology-viz .trace p {margin:.15rem 0}.ontology-viz .trace blockquote {margin:.2rem 0 .55rem;padding-left:.6rem;border-left:2px solid var(--line);white-space:pre-wrap}
    .ontology-viz [data-kind=Event] {--tone:var(--event)}.ontology-viz [data-kind=Thing] {--tone:var(--thing)}
    .ontology-viz [data-kind=Concept] {--tone:var(--concept)}.ontology-viz [data-kind=Unknown] {--tone:var(--unknown)}
    .ontology-viz g[role=button] {cursor:pointer;outline:none}.ontology-viz .shape {fill:color-mix(in srgb,var(--tone,var(--wire)) 8%,var(--plane));stroke:var(--tone,var(--wire));stroke-width:1.55}
    .ontology-viz .connector {fill:none;stroke:var(--wire);stroke-width:1.65;stroke-linecap:round}.ontology-viz .edge-hit {fill:none;stroke:transparent;stroke-width:16;pointer-events:stroke}
    .ontology-viz .node-caption {font:${nodeFont};fill:var(--ink);pointer-events:none}
    .ontology-viz .edge-caption {font:${edgeFont};fill:var(--muted);paint-order:stroke;stroke:var(--plane);stroke-width:4;stroke-linejoin:round;pointer-events:none}
    .ontology-viz .muted-match {opacity:.34}.ontology-viz g:is(:hover,:focus-visible,[aria-pressed=true])>.shape {stroke:var(--focus);stroke-width:3}
    .ontology-viz g:is(:hover,:focus-visible,[aria-pressed=true])>.connector {stroke:var(--focus);stroke-width:3}
    .ontology-viz g:is(:hover,:focus-visible,[aria-pressed=true])>.edge-caption {fill:var(--ink);text-decoration:underline}
    .ontology-viz .atlas-note {font:500 12px system-ui;fill:var(--muted)}
  `;

  function prepare(model, generic) {
    const ctx = document.createElement('canvas').getContext('2d');
    const measure = (s,font) => {ctx.font=font; return Math.ceil(ctx.measureText(s).width);};
    function fit(s,max,font) {
      if (measure(s,font)<=max) return s;
      const chars=Array.from(s); let lo=0, hi=chars.length;
      while (lo<hi) {const i=Math.ceil((lo+hi)/2); if (measure(chars.slice(0,i).join('')+'...',font)<=max) lo=i; else hi=i-1;}
      return chars.slice(0,lo).join('')+'...';
    }
    const nodes=model.nodes.map((d,i)=>{
      const kind=generic?'Node':types.get(d.sst_type)||'Unknown', name=d.name||d.label||d.id;
      const text=(d.uncertain?'? ':'')+String(name).trim().replace(/\s+/gu,' '), max=136;
      const words=text.split(' '); let split=1;
      while (split<words.length && measure(words.slice(0,split+1).join(' '),nodeFont)<=max) split++;
      const lines=[words.slice(0,split).join(' '), words.slice(split).join(' ')].filter(Boolean).map(s=>fit(s,max,nodeFont));
      const w=Math.max(...lines.map(s=>measure(s,nodeFont)),30), h=lines.length*16;
      return {d,i,kind,name,label:`${kind}: ${name}`,lines,w:kind==='Unknown'?w*1.7+20:kind==='Event'?w*1.19+28:w+28,h:kind==='Unknown'?h*2+14:h+22,neighbors:new Set(),incoming:0};
    });
    const byId=new Map(nodes.map(n=>[n.d.id,n])), pairs=new Map();
    const edges=model.edges.map(d=>{
      const a=byId.get(d.from), b=byId.get(d.to), reverse=d.direction==='reverse'||d.direction==='back';
      const key=`${Math.min(a.i,b.i)}:${Math.max(a.i,b.i)}`;
      if (!pairs.has(key)) pairs.set(key,[]);
      const relation=relations.get(d.edge_type), name=d.semantic_label||d.label||relation||'Link';
      const caption=fit((d.uncertain?'? ':'')+pretty(name),126,edgeFont);
      const notation=(relation||'Unknown')+(d.edge_type==='ST1'?(reverse?'-':'+'):'')+(d.uncertain?'[?]':'')+':"'+name+'"';
      const e={d,a,b,name,notation,label:generic?`Link: ${name}`:notation,caption,w:measure(caption,edgeFont)+8,reverse,pair:pairs.get(key)};
      e.lane=e.pair.length; e.pair.push(e); a.neighbors.add(b); b.neighbors.add(a);
      if (a!==b && d.direction!=='symmetric') (reverse?a:b).incoming++;
      return e;
    });
    // Breadth-first layers keep endpoints in the same or adjacent columns even in cycles.
    const seen=new Set(), components=[];
    for (const start of [...nodes].sort((a,b)=>a.incoming-b.incoming)) {
      if (seen.has(start)) continue;
      const c={ranks:[],edges:[]}; components.push(c); seen.add(start);
      let row=[start];
      while (row.length) {
        const next=[];
        for (const n of row) {
          n.rank=c.ranks.length; n.component=c;
          for (const b of n.neighbors) if (!seen.has(b)) {seen.add(b);next.push(b);}
        }
        c.ranks.push(row); row=next;
      }
    }
    edges.forEach(e=>e.a.component.edges.push(e));
    return {nodes,edges,components};
  }

  function shape(n) {
    const w=n.w/2,h=n.h/2, inset=Math.min(10,w/3);
    if (n.kind==='Event') return svg('ellipse',{class:'shape',rx:w,ry:h});
    if (n.kind==='Thing'||n.kind==='Node') return svg('rect',{class:'shape',x:-w,y:-h,width:n.w,height:n.h,rx:n.kind==='Node'?8:3});
    return svg('polygon',{class:'shape',points:n.kind==='Concept' ? `${-w},0 ${inset-w},${-h} ${w-inset},${-h} ${w},0 ${w-inset},${h} ${inset-w},${h}` : `${-w},0 0,${-h} ${w},0 0,${h}`});
  }
  const point=(x,y)=>({x,y});
  const box=(p,w,h)=>({x:p.x-w/2,y:p.y-h/2,w,h});
  const overlap=(a,b)=>a.x<b.x+b.w+2 && a.x+a.w+2>b.x && a.y<b.y+b.h+2 && a.y+a.h+2>b.y;
  function port(n,p,q) {
    const x=q.x-p.x,y=q.y-p.y,w=n.w/2,h=n.h/2;
    const ratio=n.kind==='Event'?Math.hypot(x/w,y/h):n.kind==='Unknown'?Math.abs(x)/w+Math.abs(y)/h:
      n.kind==='Concept'?Math.max(Math.abs(y)/h,(Math.abs(x)+10*Math.abs(y)/h)/w):Math.max(Math.abs(x)/w,Math.abs(y)/h);
    return ratio?point(p.x+x/ratio,p.y+y/ratio):p;
  }
  const pathPoint=p=>`${p.x.toFixed(2)} ${p.y.toFixed(2)}`;
  function route(e,pos,vertical) {
    const a=pos.get(e.a), b=pos.get(e.b), slot=e.lane-(e.pair.length-1)/2;
    let u,v,anchor,side=-1;
    if (e.a===e.b) {
      // Each loop has its own returning arc. Bend far enough to clear the top outline.
      const rx=e.a.w*.48+13+e.lane*7, ry=e.a.h/2+39+e.lane*34;
      u=point(a.x-rx,a.y-ry);v=point(a.x+rx,a.y-ry);
    } else if (e.a.rank===e.b.rank) {
      const offset=Math.max(vertical?e.a.h:e.a.w,vertical?e.b.h:e.b.w)/2+40+e.lane*32;
      u=point(a.x+(vertical?0:offset),a.y+(vertical?offset:0));
      v=point(b.x+(vertical?0:offset),b.y+(vertical?offset:0));
    } else {
      const mid=point((a.x+b.x)/2,(a.y+b.y)/2), shift=slot*(vertical?Math.max(...e.pair.map(l=>l.w))+18:42);
      u=point(mid.x+(vertical?shift*1.4:0),mid.y+(vertical?0:shift*1.4)); v=u;
      if (slot>0) side=1;
    }
    const p=port(e.a,a,u), q=port(e.b,b,v);
    // Keep SVG path order in the artifact's from/to order, including reversed causal links.
    const d=`M${pathPoint(p)} C${pathPoint(u)} ${pathPoint(v)} ${pathPoint(q)}`;
    anchor=point((p.x+3*u.x+3*v.x+q.x)/8,(p.y+3*u.y+3*v.y+q.y)/8);
    return {d,anchor,side,points:[p,u,v,q]};
  }

  function componentPlot(c,vertical) {
    const pos=new Map(), boxes=[]; let cursor=0;
    const across=n=>vertical?n.w:n.h, along=n=>vertical?n.h:n.w;
    const gap=vertical?34:46;
    for (const [rank,row] of c.ranks.entries()) {
      const depth=Math.max(...row.map(along)), span=row.reduce((s,n)=>s+across(n)+gap,-gap);
      let start=-span/2;
      for (const n of row) {
        const x=cursor+depth/2,y=start+across(n)/2, p=vertical?point(y,x):point(x,y);
        pos.set(n,p);boxes.push(box(p,n.w,n.h));start+=across(n)+gap;
      }
      const labels=c.edges.filter(e=>Math.min(e.a.rank,e.b.rank)===rank && e.a!==e.b);
      cursor+=depth+(vertical?52:Math.max(44,...labels.map(e=>e.w+22)));
    }
    const paths=c.edges.map(e=>({e,...route(e,pos,vertical)}));
    // Keep captions clear of nodes and of each other. If no local lane is free, use a callout.
    for (const p of paths) {
      const {e,anchor:a,side}=p; let r;
      for (let k=0;!r;k++) {
        for (const dx of (k?[0,-k*12,k*12]:[0])) {
          for (const dy of [side*(12+k*9),-side*(12+k*9)]) {
            const q=box(point(a.x+dx,a.y+dy),e.w,18);
            if (!boxes.some(b=>overlap(b,q))) {r=q;break;}
          }
          if (r) break;
        }
      }
      p.label=point(r.x+r.w/2,r.y+r.h/2);boxes.push(r);
    }
    const bounds=boxes.concat(paths.flatMap(p=>p.points.map(q=>box(q,2,2))));
    const x=Math.min(...bounds.map(b=>b.x)),y=Math.min(...bounds.map(b=>b.y));
    return {pos,paths,x,y,w:Math.max(...bounds.map(b=>b.x+b.w))-x,h:Math.max(...bounds.map(b=>b.y+b.h))-y};
  }
  function pack(components,vertical,available) {
    const margin=22, plots=[];let x=0,y=0,row=0,w=0,group=false,divider=null;
    for (const c of [...components].sort((a,b)=>Number(!a.edges.length)-Number(!b.edges.length))) {
      const plot=componentPlot(c,vertical), gutter=22;
      if (!c.edges.length && group) {divider=y+row+15;y=divider+16;x=0;row=0;group=false;}
      if (x && x+plot.w+2*margin>available) {x=0;y+=row+gutter;row=0;}
      plot.dx=x-plot.x;plot.dy=y-plot.y;plots.push(plot);
      w=Math.max(w,x+plot.w);row=Math.max(row,plot.h);x+=plot.w+gutter;
      if (c.edges.length) group=true;
    }
    return {plots,margin,divider,vertical,w:Math.ceil(w+2*margin),h:Math.ceil(y+row+2*margin)};
  }
  function markers(defs,ns) {
    for (const [id,d] of [['arrow','M1 1.5 10 6 1 10.5Z'],['open','M1.5 1.5 10 6 1.5 10.5'],['diamond','M0.5 6 5.5 2 10 6 5.5 10Z']]) {
      const m=svg('marker',{id:ns+id,viewBox:'0 0 12 12',refX:10,refY:6,markerWidth:11,markerHeight:11,markerUnits:'userSpaceOnUse',orient:'auto-start-reverse'});
      m.append(svg('path',{d,fill:id==='open'?'none':'var(--wire)',stroke:'var(--wire)','stroke-width':1.2,'stroke-linejoin':'round'}));defs.append(m);
    }
  }
  function legend(generic) {
    const key=html('div');key.className='legend';key.setAttribute('aria-label','Graph legend');
    if (!generic) for (const kind of [...types.values(),'Unknown']) {
      const swatch=html('span');swatch.className='swatch';swatch.dataset.kind=kind;
      const icon=svg('svg',{viewBox:'-13 -8 26 16','aria-hidden':true}), s=shape({kind,w:22,h:12});
      if (kind==='Concept'||kind==='Unknown') s.setAttribute('stroke-dasharray','3 2');
      icon.append(s);swatch.append(icon,html('span',kind));key.append(swatch);
    }
    key.append(html('span',generic?'Select a node or link to inspect.':'? Tentative'));return key;
  }

  // No camera transform is applied to the selected relationship or its witnesses.
  function neighborhood(box, item, edges, choose) {
    box.replaceChildren();
    if (!item) {box.append(html('p','No items to inspect.'));return;}
    const edge = item.a ? item : edges.find(e=>e.a===item || e.b===item);
    const related = edges.filter(e => e!==edge && (item.a ?
      [item.a,item.b].includes(e.a)||[item.a,item.b].includes(e.b) : e.a===item || e.b===item));
    function term(i,role) {
      const b=html('button');b.type='button';b.className='local-term';
      b.append(html('small',role),html('strong',i.name));b.setAttribute('aria-pressed',String(i===item));
      b.onclick=()=>{choose(i.d.id);box.querySelector('[aria-pressed=true]')?.focus();};return b;
    }
    if (edge) {
      const row=html('div');row.className='local-relation';
      const symmetric=edge.d.direction==='symmetric', reverse=edge.reverse;
      row.append(term(reverse?edge.b:edge.a,symmetric?'Endpoint':'From'),term(edge,symmetric?'Symmetric link':'Relationship'),
        term(reverse?edge.a:edge.b,symmetric?'Endpoint':'To'));box.append(row);
    } else box.append(term(item,'Node'),html('p','No adjacent relationship in this view.'));
    const witness=html('div');witness.dataset.witness='';
    const s=item.d.grounding?.sources?.[0];
    witness.append(html('strong',s?`Witness: ${s.ref}`:'No source supplied for this item.'));
    if (s?.quote) witness.append(html('p',s.quote));
    box.append(witness);
    if (related.length) {
      const label=html('label',`Other nearby relationships (${related.length})`);
      const list=html('select');list.add(new Option('Choose a nearby relationship',''));
      for (const e of related) list.add(new Option(`${e.a.name} / ${e.name} / ${e.b.name}`,e.d.id));
      list.onchange=()=>{if(list.value){choose(list.value);box.querySelector('[aria-pressed=true]')?.focus();}};
      label.append(list);box.append(label);
    }
  }

  // Produce text from normalized records; do not execute or embed supplied DOT.
  function dotText(nodes, edges) {
    const q=s=>JSON.stringify(String(s));
    return ['digraph model {',...nodes.map(n=>`  ${q(n.d.id)} [label=${q(n.name)}];`),
      ...edges.map(e=>`  ${q(e.a.d.id)} -> ${q(e.b.d.id)} [label=${q(e.name)}, dir=${q(e.reverse?'back':e.d.direction==='symmetric'?'none':'forward')}];`),'}'].join('\n');
  }

  function render(container,model,onSelect,initialId) {
    const generic=Boolean(model.title), graphTitle=model.title||(model.example?'Synthetic example':'Supplied artifact');
    const {nodes,edges,components}=prepare(model,generic);
    const items=[...nodes,...edges], entries=new Map(items.map(i=>[i.d.id,i])), groups=new Map();
    mounts.get(container)?.disconnect();
    const root=html('section');root.className='ontology-viz';
    const head=html('div'), title=html('h3',graphTitle), bar=html('div'), readout=html('output');
    title.tabIndex=-1;title.dataset.graphHeading='';
    head.className='tools';bar.className='zoom-tools';readout.setAttribute('aria-label','Graph scale');
    const count=html('span',`${nodes.length} nodes, ${edges.length} relationships`);count.className='total';
    function button(text,label,fn) {const b=html('button',text);b.type='button';b.title=label;b.setAttribute('aria-label',label);b.onclick=fn;bar.append(b);}
    button('-','Zoom out',()=>zoom(scale/1.35));bar.append(readout);button('+','Zoom in',()=>zoom(scale*1.35));
    button('1:1','Actual size',()=>zoom(1));button('Fit','Fit graph',()=>zoom(null));head.append(title,count);
    const atlas=html('div');atlas.className='atlas';atlas.tabIndex=0;atlas.dataset.graphViewport='';atlas.setAttribute('role','region');atlas.setAttribute('aria-label','Graph viewport');
    atlas.setAttribute('aria-description','Drag the background or use arrow keys to pan. Use + and - to zoom or 0 to fit.');
    const graph=svg('svg',{role:'group','aria-label':generic?graphTitle:'SST ontology graph'}), defs=svg('defs'), ns='ontology-'+(++sequence)+'-', ink=svg('g');
    markers(defs,ns);graph.append(defs,ink);
    const find=html('div'), search=html('input'), picker=html('select'), inspector=html('div');find.className='find-tools';
    search.type='search';search.placeholder='Name, endpoint or ID';search.setAttribute('aria-label','Search graph');picker.setAttribute('aria-label','Inspect a graph element');
    const searchLabel=html('label','Search graph'), pickerLabel=html('label','Inspect a node or relationship');
    searchLabel.append(search);pickerLabel.append(picker);find.append(searchLabel,pickerLabel);
    inspector.className='trace';inspector.dataset.ontologyInspector='';inspector.hidden=true;inspector.setAttribute('aria-live','polite');
    const local=html('section'), whole=html('details'), dot=html('details'), code=html('pre');
    local.dataset.neighborhood='';local.setAttribute('aria-label','Local neighborhood');
    whole.className='whole-model';whole.append(html('summary','Whole model atlas'),bar,atlas,legend(generic));
    code.dataset.dot='';code.textContent=dotText(nodes,edges);dot.append(html('summary','Whole model as DOT text'),code);
    root.append(html('style',styles),head,find,local,inspector,whole,dot);
    if (model.unresolved?.length) {const more=html('details');more.append(html('summary',`Unresolved (${model.unresolved.length})`));
      for (const u of model.unresolved) more.append(html('p',typeof u==='string'?u:JSON.stringify(u)));root.append(more);}
    container.replaceChildren(root);
    let selected='',matches=[],scene,scale=1,camera='auto',dims='';
    function inspect(id,reveal=false) {
      const i=entries.get(id); selected=i?id:''; picker.value=selected; inspector.hidden=!i;inspector.replaceChildren();
      neighborhood(local,i,edges,choose);
      for (const [key,g] of groups) g.setAttribute('aria-pressed',String(key===selected));
      if (i) {
        const d=i.d, g=d.grounding, field=(name,value)=>inspector.append(html('p',name+': '+value));
        inspector.append(html('strong',i.name));field(generic?'Item ID':'Artifact ID',d.id);
        if (i.a) {
          field('From',`${i.a.name} (${d.from})`);field('To',`${i.b.name} (${d.to})`);
          if (!generic) {field('SST relationship',`${d.edge_type} / ${i.notation}`);if (d.edge_type==='ST1') field('Polarity',i.reverse?'-':'+');}
          if (d.direction) field('Direction',d.direction);
          if (d.edge_type==='ST1' && !generic) field('Causal arrow',i.reverse?`${i.b.name} to ${i.a.name}`:`${i.a.name} to ${i.b.name}`);
        } else if (!generic) field('SST node type',`${i.kind} (${d.sst_type})`);
        if (d.uncertain) inspector.append(html('p',generic?'Tentative.':'Tentative classification, as reported in the artifact.'));
        if (g||!generic) field('Reported grounding',g?.tier||'not supplied');
        if (g?.rationale) field('Rationale',g.rationale);
        for (const s of g?.sources||[]) inspector.append(html('strong',s.ref),html('blockquote',s.quote));
        if (g?.derived_from?.length) field('Derived from',g.derived_from.join(', '));if (g?.human_annotation) field('Reported annotation',g.human_annotation);
        if (reveal && groups.has(id)) {
          const el=groups.get(id), r=(el.querySelector('.edge-caption')||el).getBoundingClientRect(), a=atlas.getBoundingClientRect();
          if (r.left<a.left||r.right>a.right) atlas.scrollLeft+=r.left+(r.width-a.width)/2-a.left;
          if (r.top<a.top||r.bottom>a.bottom) atlas.scrollTop+=r.top+(r.height-a.height)/2-a.top;
        }
      }
      if (onSelect) onSelect(selected);
    }
    function choose(id) {
      if (!matches.some(i=>i.d.id===id)) {search.value='';filter();}
      inspect(id,true);
    }
    function filter() {
      const q=pretty(search.value).toLowerCase();matches=items.filter(i=>pretty([i.label,i.d.id,i.a?.name,i.b?.name].join(' ')).toLowerCase().includes(q));
      const ids=new Set(matches.map(i=>i.d.id));picker.replaceChildren(new Option(q?`${matches.length} matches`:'Inspect a node or relationship',''));
      for (const i of matches) picker.add(new Option(i.a?`${i.a.name} / ${i.label} / ${i.b.name}`:i.label,i.d.id));picker.value=ids.has(selected)?selected:'';
      for (const [id,g] of groups) g.classList.toggle('muted-match',!ids.has(id));
    }
    search.oninput=filter;search.onkeydown=ev=>{if(ev.key==='Enter'&&matches.length){ev.preventDefault();choose(matches[0].d.id);}};picker.onchange=()=>{if(picker.value)choose(picker.value);};
    function control(i) {
      const id=i.d.id,g=svg('g',{[i.a?'data-edge-id':'data-node-id']:id,role:'button',tabindex:-1,'aria-label':i.label,'aria-pressed':String(selected===id)});
      groups.set(id,g);g.append(svg('title',{},i.label));g.onclick=()=>choose(id);g.onkeydown=ev=>{if(['Enter',' '].includes(ev.key)){ev.preventDefault();choose(id);}};return g;
    }
    function draw() {
      const focus=document.activeElement,focusId=ink.contains(focus)?(focus.dataset.nodeId??focus.dataset.edgeId):null;
      groups.clear();ink.replaceChildren();ink.setAttribute('transform',`translate(${scene.margin} ${scene.margin})`);
      for (const c of scene.plots) {
        const part=svg('g',{transform:`translate(${c.dx} ${c.dy})`});ink.append(part);
        for (const {e,d,label,anchor} of c.paths) {
          const g=control(e), line=svg('path',{d,class:'connector'}), marker=generic?(e.d.direction==='symmetric'?null:'arrow'):arrows.get(e.d.edge_type);
          if (marker) line.setAttribute(e.reverse?'marker-start':'marker-end',`url(#${ns}${marker})`);
          if (e.d.uncertain||e.d.direction==='symmetric') line.setAttribute('stroke-dasharray',e.d.uncertain?'5 4':'2 4');
          g.append(svg('path',{d,class:'edge-hit'}),line);
          if (Math.hypot(label.x-anchor.x,label.y-anchor.y)>28) g.append(svg('path',{d:`M${pathPoint(anchor)} L${pathPoint(label)}`,stroke:'var(--wire)','stroke-dasharray':'1 3',fill:'none','pointer-events':'none'}));
          g.append(svg('rect',{x:label.x-e.w/2,y:label.y-9,width:e.w,height:18,fill:'transparent'}),svg('text',{x:label.x,y:label.y+4,'text-anchor':'middle',class:'edge-caption'},e.caption));part.append(g);
        }
        for (const [n,p] of c.pos) {
          const g=control(n),s=shape(n),t=svg('text',{'text-anchor':'middle',class:'node-caption'});g.dataset.kind=n.kind;g.setAttribute('transform',`translate(${p.x} ${p.y})`);
          if (n.d.uncertain||n.kind==='Concept'||n.kind==='Unknown') s.setAttribute('stroke-dasharray',n.d.uncertain?'3 3':'6 3');
          n.lines.forEach((line,i)=>t.append(svg('tspan',{x:0,y:5+16*(i-(n.lines.length-1)/2)},line)));g.append(s,t);part.append(g);
        }
      }
      if (scene.divider!==null) ink.append(svg('path',{d:`M0 ${scene.divider} H${scene.w-2*scene.margin}`,stroke:'var(--line)','stroke-dasharray':'2 4'}));
      if (!nodes.length) ink.append(svg('text',{y:8,class:'atlas-note'},'No nodes to display.'));
      graph.setAttribute('viewBox',`0 0 ${scene.w} ${scene.h}`);graph.dataset.rankdir=scene.vertical?'TB':'LR';filter();
      if (focusId!=null) groups.get(focusId)?.focus({preventScroll:true});
    }
    function size() {
      const fit=Math.min(1,atlas.clientWidth/scene.w,atlas.clientHeight/scene.h);
      scale=camera==='auto'?Math.max(.92,fit):camera==='fit'?fit:camera;
      graph.style.width=scene.w*scale+'px';graph.style.height=scene.h*scale+'px';readout.textContent=Math.round(scale*100)+'%';
    }
    function zoom(value) {
      if (!scene) return;
      const a=atlas.getBoundingClientRect(), r=graph.getBoundingClientRect(), cx=a.left+a.width/2, cy=a.top+a.height/2;
      const x=(cx-r.left)/scale,y=(cy-r.top)/scale;
      camera=value===null?'fit':Math.max(.025,Math.min(4,value));size();const b=graph.getBoundingClientRect();
      atlas.scrollLeft+=b.left+x*scale-cx;atlas.scrollTop+=b.top+y*scale-cy;
    }
    function reflow() {
      if (!whole.open) return;
      if (!atlas.contains(graph)) atlas.append(graph);
      const avail=atlas.offsetWidth-2,height=Math.max(210,Math.min(550,window.innerHeight*.55)), key=`${avail}/${height}`;
      if (avail<=0 || key===dims) return; dims=key;
      const prefer=avail<540,candidates=[pack(components,prefer,avail)];
      if (edges.length && nodes.length<=32 && edges.length<=48) candidates.push(pack(components,!prefer,avail));
      const cost=s=>Math.max(1,s.w/avail,s.h/height)+.25*Math.max(0,s.w/avail-1)+.16*Math.max(0,s.h/height-1);
      scene=candidates.reduce((a,b)=>cost(b)+.015<cost(a)?b:a);if (!nodes.length) scene.w=194;
      atlas.style.height=Math.max(120,Math.min(height,scene.h+2))+'px';draw();size();
    }
    const observer=new ResizeObserver(()=>{if (root.isConnected) reflow(); else observer.disconnect();});observer.observe(root);mounts.set(container,observer);
    whole.ontoggle=reflow;filter();inspect(entries.has(initialId)?initialId:(edges[0]||nodes[0])?.d.id);
    atlas.onkeydown=ev=>{
      if (ev.altKey||ev.ctrlKey||ev.metaKey) return;
      const keys={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
      if (Object.hasOwn(keys,ev.key)) {ev.preventDefault();const [x,y]=keys[ev.key];atlas.scrollBy(x*(ev.shiftKey?atlas.clientWidth*.8:48),y*(ev.shiftKey?atlas.clientHeight*.8:48));}
      else if (['+','=','-','0'].includes(ev.key)) {ev.preventDefault();zoom(ev.key==='0'?null:scale*(ev.key==='-'?1/1.35:1.35));}
    };
    let drag;
    atlas.onpointerdown=ev=>{
      if (ev.button||ev.pointerType==='touch'||ev.target.closest('[role=button]')) return;
      drag={x:ev.clientX,y:ev.clientY,left:atlas.scrollLeft,top:atlas.scrollTop};atlas.setPointerCapture(ev.pointerId);atlas.classList.add('is-panning');ev.preventDefault();atlas.focus({preventScroll:true});
    };
    atlas.onpointermove=ev=>{if(drag&&atlas.hasPointerCapture(ev.pointerId)){atlas.scrollLeft=drag.left+drag.x-ev.clientX;atlas.scrollTop=drag.top+drag.y-ev.clientY;}};
    atlas.onlostpointercapture=()=>{drag=null;atlas.classList.remove('is-panning');};
  }
  window.knowledgeOntology=Object.freeze({render,neighborhood,dotText});
})();
