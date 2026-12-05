/* Render the validated display model. Imported strings only enter text nodes or data attributes. */
(() => {
  'use strict';
  const html = (tag, content) => {
    const e = document.createElement(tag);
    if (content !== undefined) e.textContent = content;
    return e;
  };
  const svg = (tag, attrs = {}, content) => {
    const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
    if (content !== undefined) e.textContent = content;
    return e;
  };
  const short = (s, n) => [...s].length <= n ? s : [...s].slice(0, n-3).join('')+'...';
  const types = new Map([['e','Event'],['t','Thing'],['c','Concept']]);
  const links = new Map([['ST0','NEAR'],['ST1','LEADS_TO'],['ST2','CONTAINS'],['ST3','EXPRESSES']]);
  const reversed = e => e.direction === 'reverse' || e.direction === 'back';
  const edgeLabel = e => (links.get(e.edge_type) || 'Unknown')
    + (e.edge_type === 'ST1' ? (reversed(e) ? '-' : '+') : '') + (e.uncertain ? '[?]' : '') + ':"'+e.semantic_label+'"';
  let sequence = 0;

  // Place each connected component in breadth-first rows; disconnected components never overlap.
  function layout(nodes, edges) {
    const neighbors = new Map(nodes.map(n => [n.id,new Set()]));
    edges.forEach(e => {neighbors.get(e.from).add(e.to); neighbors.get(e.to).add(e.from);});
    const seen = new Set(), pos = new Map();
    let y = 69, width = 520;
    for (const n of nodes) {
      if (seen.has(n.id)) continue;
      let frontier = [n.id]; seen.add(n.id);
      const rows = [];
      while (frontier.length) {
        for (let i = 0; i < frontier.length; i += 5) rows.push(frontier.slice(i, i+5));
        const next = [];
        for (const id of frontier) for (const adj of neighbors.get(id)) {
          if (!seen.has(adj)) { seen.add(adj); next.push(adj); }
        }
        frontier = next;
      }
      // A single-chain component reads in a zigzag instead of a tall one-column list.
      if (rows.every(r=>r.length===1)) {
        const flat = rows.flat(); rows.length = 0;
        for (let i=0;i<flat.length;i+=2) rows.push(i%4 ? flat.slice(i,i+2).reverse() : flat.slice(i,i+2));
      }
      const w = Math.max(520, Math.max(...rows.map(row=>row.length))*218);
      width = Math.max(width,w);
      for (const row of rows) {
        row.forEach((id,i) => pos.set(id, {x:w*(i+.5)/row.length, y}));
        y += 128;
      }
      y += 18;
    }
    return {pos, width, height:Math.max(156,y-60)};
  }
  function marker(defs, id, form) {
    const m = svg('marker',{id, viewBox:'0 0 12 12', refX:10, refY:6,
      markerWidth:8, markerHeight:8, orient:'auto-start-reverse'});
    const path = form==='diamond' ? 'M0 6 L5 2 L10 6 L5 10 Z' : 'M1 1 L10 6 L1 11';
    m.append(svg('path',{d:path,stroke:'var(--accent)','stroke-width':1.4,fill:form==='open'?'none':'var(--accent)'}));
    defs.append(m);
  }
  function render(container, model, onSelect) {
    const {nodes,edges} = model;
    const labelById = new Map(nodes.map(n=>[n.id,n.name]));
    const {pos,width,height} = layout(nodes,edges);
    const root = html('section'); root.className='ontology-viz';
    const style = html('style',`
      .ontology-viz .atlas {overflow:auto;max-height:clamp(300px,52vh,600px);border:1px solid var(--line);border-radius:8px;
        background:radial-gradient(var(--dot) .8px, transparent .8px) 0 0/16px 16px var(--paper)}
      .ontology-viz svg {display:block;margin:auto}
      .ontology-viz svg g[role=button] {outline:none;cursor:pointer}
      .ontology-viz .tag {font:600 12px system-ui;fill:var(--ink);pointer-events:none}
      .ontology-viz .kind {font:600 10px system-ui;fill:var(--muted);letter-spacing:.7px;pointer-events:none}
      .ontology-viz .shape {stroke:var(--accent);stroke-width:1.7;fill:var(--card)}
      .ontology-viz g:focus>.shape,.ontology-viz g[aria-pressed=true]>.shape,.ontology-viz g:hover>.shape {stroke-width:3.1;fill:var(--tint)}
      .ontology-viz .trace {margin:.65rem 0;padding:.85rem;border-left:3px solid var(--accent);background:var(--tint);border-radius:4px}
      .ontology-viz .trace blockquote {white-space:pre-wrap;margin:.35rem 0 .65rem;border-left:2px solid var(--accent);padding-left:.6rem}
      .ontology-viz .legend {color:var(--muted);font-size:.82rem;margin:.45rem 0}.ontology-viz .tools {display:flex;align-items:center;gap:.5rem;margin:.5rem 0}
    `);
    const head = html('strong',model.example?'Synthetic example':'Supplied artifact');
    const count = html('span',` / ${nodes.length} nodes, ${edges.length} relationships`); count.className='helper';
    const atlas = html('div'); atlas.className='atlas';
    const graph = svg('svg',{viewBox:`0 0 ${width} ${height}`,role:'group','aria-label':'SST ontology graph'});
    const defs = svg('defs'), ns='st-'+(++sequence);
    ['arrow','diamond','open'].forEach(f=>marker(defs,`${ns}-${f}`,f)); graph.append(defs); atlas.append(graph);
    const tools = html('div'); tools.className='tools';
    const zoom = html('button','Enlarge graph'); zoom.type='button'; let enlarged=false;
    const resize = () => {graph.style.width=enlarged ? `${width}px`:'100%';graph.style.minWidth=enlarged?'100%':`${Math.min(390,width)}px`;};
    zoom.onclick=()=>{enlarged=!enlarged;resize();zoom.textContent=enlarged?'Fit graph':'Enlarge graph';};resize();
    tools.append(head,count,zoom);tools.style.flexWrap='wrap';
    const inspector = html('div'); inspector.className='trace'; inspector.dataset.ontologyInspector=''; inspector.hidden=true;
    const selector = html('select'); selector.setAttribute('aria-label','Inspect a graph element');
    const first=html('option','Select a node or relationship to see its evidence');first.value='';selector.append(first);
    const entries = new Map(), groups = new Map();
    function inspect(id) {
      const item=entries.get(id);
      if(onSelect) onSelect(item ? id : '');
      for(const [key,g] of groups) g.setAttribute('aria-pressed',String(key===id));
      selector.value=id;inspector.replaceChildren();inspector.hidden=!item;
      if(!item)return;
      const {data:d,label}=item, grounding=d.grounding;
      inspector.append(html('strong',label),html('p',`Artifact ID: ${d.id}`));
      if ('from' in d) inspector.append(html('p',
        `${labelById.get(d.from)} / ${d.direction || (d.edge_type==='ST0'?'symmetric':'forward')} / ${labelById.get(d.to)}`));
      if (d.uncertain) inspector.append(html('p','Tentative classification, as reported in the artifact.'));
      inspector.append(html('p','Reported grounding: '+(grounding?.tier || 'not supplied')));
      if(grounding?.rationale) inspector.append(html('p',grounding.rationale));
      for(const s of grounding?.sources || []) inspector.append(html('strong',s.ref),html('blockquote',s.quote));
      if(grounding?.derived_from?.length) inspector.append(html('p','Derived from: '+grounding.derived_from.join(', ')));
      if(grounding?.human_annotation) inspector.append(html('p','Reported annotation: '+grounding.human_annotation));
    }
    function control(g,d,label) {
      entries.set(d.id,{data:d,label});groups.set(d.id,g);
      const opt=html('option',label);opt.value=d.id;selector.append(opt);
      g.setAttribute('role','button');g.setAttribute('tabindex','0');g.setAttribute('aria-label',label);g.setAttribute('aria-pressed','false');
      g.append(svg('title',{},label));g.addEventListener('click',()=>inspect(d.id));
      g.addEventListener('keydown',ev=>{if(['Enter',' '].includes(ev.key)){ev.preventDefault();inspect(d.id);}});
    }
    selector.onchange=()=>inspect(selector.value);
    const pairs=new Map(), chips=[];
    for(const e of edges) {
      const a=pos.get(e.from), b=pos.get(e.to), dx=b.x-a.x,dy=b.y-a.y,dist=Math.hypot(dx,dy)||1;
      const pair=JSON.stringify([e.from,e.to].sort()), nth=pairs.get(pair)||0;pairs.set(pair,nth+1);
      const pad=1/Math.max(Math.abs(dx)/72,Math.abs(dy)/29,1), bend=(nth%2?-1:1)*Math.ceil(nth/2)*55;
      let mid={x:(a.x+b.x)/2-dy/dist*bend,y:(a.y+b.y)/2+dx/dist*bend};
      let path=`M${a.x+dx*pad} ${a.y+dy*pad} Q${mid.x-dy/dist*bend} ${mid.y+dx/dist*bend} ${b.x-dx*pad} ${b.y-dy*pad}`;
      if(e.from===e.to){path=`M${a.x-52} ${a.y-18} c-62 -65 160 -65 113 0`;mid={x:a.x+5,y:a.y-65};}
      const g=svg('g',{'data-edge-id':e.id});control(g,e,edgeLabel(e));
      const opts={d:path,fill:'none',stroke:'var(--accent)','stroke-width':1.9};
      if(e.edge_type==='ST0'||e.uncertain)opts['stroke-dasharray']=e.uncertain?'5 4':'2 4';
      if(e.edge_type!=='ST0'&&links.has(e.edge_type))opts[reversed(e)?'marker-start':'marker-end']=
        `url(#${ns}-${e.edge_type==='ST2'?'diamond':e.edge_type==='ST3'?'open':'arrow'})`;
      g.append(svg('path',{d:path,stroke:'transparent','stroke-width':18,fill:'none'}),svg('path',opts));
      const caption=short(edgeLabel(e),27),w=Math.max(64,caption.length*6.15+10);
      let x=Math.max(w/2+2,Math.min(width-w/2-2,mid.x)), y=Math.max(11,mid.y);
      for(let i=0;i<10&&chips.some(c=>Math.abs(c.y-y)<21&&Math.abs(c.x-x)<(w+c.w)/2);i++)y+=21;
      chips.push({x,y,w});
      g.append(svg('rect',{x:x-w/2,y:y-10,width:w,height:20,rx:6,class:'shape'}),svg('text',{x,y:y+4,'text-anchor':'middle',class:'tag'},caption));
      graph.append(g);
    }
    for(const n of nodes) {
      const {x,y}=pos.get(n.id),t=n.sst_type,kind=types.get(t)||'Unknown',g=svg('g',{'data-node-id':n.id,transform:`translate(${x} ${y})`});
      control(g,n,`${kind}: ${n.name}`);
      const shape=t==='e'?svg('ellipse',{rx:80,ry:31}):t==='t'?svg('rect',{x:-76,y:-28,width:152,height:56}):
        svg('polygon',{points:t==='c'?'-79,0 -65,-28 65,-28 79,0 65,28 -65,28':'-80,0 0,-38 80,0 0,38'});
      shape.setAttribute('class','shape');
      if(t==='c'||!types.has(t)||n.uncertain)shape.setAttribute('stroke-dasharray',n.uncertain&&t==='c'?'2 4':'6 4');
      g.append(shape,svg('text',{y:-6,'text-anchor':'middle',class:'kind'},(n.uncertain?'? ':'')+kind.toUpperCase()),
        svg('text',{y:12,'text-anchor':'middle',class:'tag'},short(n.name,20)));graph.append(g);
    }
    const legend=html('p','Ellipse: Event / Box: Thing / Dashed hexagon: Concept / Diamond: Unknown. NEAR has no arrow; LEADS_TO points in the causal direction; CONTAINS ends in a diamond; EXPRESSES has an open arrow.');legend.className='legend';
    root.append(style,tools,atlas,legend,selector,inspector);
    if(model.unresolved?.length){const more=html('details');more.append(html('summary',`Unresolved (${model.unresolved.length})`));
      for(const u of model.unresolved)more.append(html('p',typeof u==='string'?u:JSON.stringify(u)));root.append(more);}
    container.replaceChildren(root);
  }
  window.knowledgeOntology=Object.freeze({render});
})();