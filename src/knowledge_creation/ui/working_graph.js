/* Local view state only. Nothing here infers types, changes evidence or calls the host. */
(() => {
  'use strict';
  const scopes = new Map(), mounts = new WeakMap();
  const W = 86, H = 30, DX = 314, DY = 112;
  let sequence = 0;
  const html = (tag, text) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const svg = (tag, attrs = {}, text) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const styles = `
    .plot.wg-plot {display:flex;flex-direction:column;overflow:hidden;min-width:0}
    .wg-plot .wg-tools {display:flex;align-items:center;flex-wrap:wrap;gap:4px;padding:4px 9px;background:var(--card);border-bottom:1px solid var(--line)}
    .wg-plot .wg-tools button {font:600 12px/1.1 system-ui;min-height:28px;min-width:29px;padding:3px 7px}
    .wg-plot .wg-tools output,.wg-plot .wg-delta {font:600 11px/1.4 var(--mono,monospace);color:var(--muted)}
    .wg-plot .wg-tools output {min-width:4ch;text-align:center}
    .wg-plot .wg-delta {margin-inline-start:auto}
    .wg-plot .wg-viewport {overflow:auto;overflow-anchor:none;min-height:0;height:clamp(160px,37vh,415px);cursor:grab}
    .wg-plot .wg-viewport:focus-visible {outline-offset:-3px}
    .wg-plot .wg-viewport[data-dragging] {cursor:grabbing;user-select:none}
    .plot.wg-plot .wg-viewport svg {display:block;min-width:0;max-width:none;max-height:none;margin:0;flex:none}
    .wg-plot .node-box {stroke:var(--muted,#526459);fill:var(--card,#fff);stroke-width:1.6}
    .wg-plot [data-source=sample]>.node-box {stroke:var(--accent,#166146)}
    .wg-plot [data-source=hint]>.node-box,.wg-plot [data-source=hint]>.edge-line {stroke-dasharray:5 3}
    .wg-plot [data-type-hint=unknown]>.node-box {stroke-dasharray:2 4}
    .wg-plot .wg-meta,.wg-plot .node-label,.wg-plot .edge-label,.wg-plot .wg-badge {pointer-events:none;text-anchor:middle}
    .wg-plot .wg-meta {font:600 10.5px system-ui;letter-spacing:.5px;fill:var(--muted,#526459)}
    .plot.wg-plot .node-label {font:600 14px system-ui;fill:var(--ink,#202f2b)}
    .plot.wg-plot .edge-label {font:600 12px system-ui;fill:var(--ink,#202f2b)}
    .wg-plot .edge-chip {fill:var(--card,#fff);stroke:var(--line,#c8d1c7)}
    .wg-plot .edge-line {stroke:var(--muted,#526459);stroke-width:1.8;fill:none;pointer-events:none}
    .wg-plot .edge-hit {stroke:transparent;stroke-width:18;fill:none;pointer-events:stroke}
    .wg-plot [data-source=hint]>.edge-chip {stroke-dasharray:3 2}
    .wg-plot [data-change]>.wg-mark {fill:var(--soft,#f7eedc);stroke:var(--signal,#825017)}
    .wg-plot .wg-badge {font:700 13px var(--mono,monospace);fill:var(--signal,#825017)}
    .wg-plot g:is(:focus-visible,[aria-pressed=true])>.node-box,.wg-plot g:is(:focus-visible,[aria-pressed=true])>.edge-chip {stroke:var(--focus,#366bbc);stroke-width:3;fill:var(--tint,#e8f2e9);stroke-dasharray:none}
    @media(max-width:760px){.map-card .plot.wg-plot,.plot.wg-plot {height:clamp(128px,21vh,195px);max-height:none;min-height:0}
      .wg-plot .wg-viewport {flex:1;height:auto}.wg-plot .wg-tools {padding:3px 5px;gap:3px}.wg-plot .wg-tools button {min-height:26px}}
  `;

  // Keep occupied slots fixed. Place new neighbors one rank down/upstream before packing unconnected notes.
  function place(state, nodes, edges) {
    const adjacent = new Map(nodes.map(n => [n.id, []])), incoming = new Set(), used = new Set();
    for (const e of edges) {
      if (e.from === e.to || !adjacent.has(e.from) || !adjacent.has(e.to)) continue;
      adjacent.get(e.from).push([e.to, 1]); adjacent.get(e.to).push([e.from, -1]); incoming.add(e.to);
    }
    const pos = state.pos;
    for (const [id, p] of pos) {
      if (adjacent.has(id)) used.add(`${p.col},${p.row}`);
      else pos.delete(id);
    }
    const queue = Array.from(pos.keys());
    function put(id, col, row) {
      col = Math.max(0, col);
      while (used.has(`${col},${row}`)) row++;
      used.add(`${col},${row}`);
      pos.set(id, {col, row, x:110 + col*DX, y:64 + row*DY}); queue.push(id);
    }
    let cursor = 0;
    function grow() {
      while (cursor < queue.length) {
        const id = queue[cursor++], p = pos.get(id);
        for (const [other, delta] of adjacent.get(id)) if (!pos.has(other)) put(other, p.col + delta, p.row);
      }
    }
    grow();
    for (const id of [...adjacent.keys()].sort((a,b) => Number(incoming.has(a)) - Number(incoming.has(b)))) {
      if (!pos.has(id) && adjacent.get(id).length) { put(id, 0, 0); grow(); }
    }
    let cell = 0;
    for (const n of nodes) if (!pos.has(n.id)) {
      while (used.has(`${cell%2},${Math.floor(cell/2)}`)) cell++;
      put(n.id, cell%2, Math.floor(cell/2));
    }
  }

  const hints = new Set(['temporal', 'stable', 'virtual', 'ambiguous']);
  function hintOf(node) {
    const values = new Set((node.sources || []).filter(s => s.kind === 'answer' && s.key === 'stage2_notes')
      .map(s => hints.has(s.value?.type_hint) ? s.value.type_hint : 'unknown'));
    if (values.size > 1) return 'ambiguous';
    return values.size ? Array.from(values)[0] : 'unknown';
  }
  const sourceOf = item => {
    switch (item.kind) {
      case 'sample-value': case 'sample-link': return 'sample';
      case 'entity-hint': case 'relationship-hint': return 'hint';
      case 'interview-answer': return 'interview';
      default: return 'unspecified';
    }
  };
  const metrics = document.createElement('canvas').getContext('2d');
  function shorten(label, width, font) {
    const s = String(label).replace(/\s+/g,' ').trim();
    metrics.font = font;
    if (metrics.measureText(s).width <= width) return s;
    const chars = Array.from(s); let lo = 0, hi = chars.length;
    while (lo < hi) {
      const mid = Math.ceil((lo+hi)/2);
      if (metrics.measureText(chars.slice(0,mid).join('')+'...').width <= width) lo = mid;
      else hi = mid-1;
    }
    return chars.slice(0,lo).join('')+'...';
  }
  function nodeShape(type, source) {
    if (type === 'temporal') return svg('ellipse',{rx:W,ry:H});
    if (type === 'virtual') return svg('polygon',{points:`${-W},0 ${-W+16},${-H} ${W-16},${-H} ${W},0 ${W-16},${H} ${-W+16},${H}`});
    if (type === 'ambiguous') return svg('polygon',{points:`${-W},0 0,${-H-6} ${W},0 0,${H+6}`});
    return svg('rect',{x:-W,y:-H,width:2*W,height:2*H,rx:type === 'stable' ? 0 : source === 'sample' ? 12 : 5});
  }
  function badge(g, x, y, change) {
    if (change) g.append(svg('circle',{cx:x,cy:y,r:9,class:'wg-mark'}),svg('text',{x,y:y+4,class:'wg-badge'},change === 'added' ? '+' : '~'));
  }
  function drawNode(g, n, p, change) {
    const source = sourceOf(n), type = n.kind === 'entity-hint' ? hintOf(n) : '';
    const caption = type === 'unknown' ? 'type unknown' : type ? `${type} hint` : source === 'sample' ? 'sample value' : source === 'interview' ? 'interview note' : 'untyped note';
    const label = `Node: ${n.label} (${caption}${change ? ', '+change : ''})`;
    const shape = nodeShape(type, source); shape.setAttribute('class','node-box');
    g.setAttribute('transform',`translate(${p.x} ${p.y})`); g.setAttribute('aria-label',label);
    Object.assign(g.dataset,{x:p.x,y:p.y,source});
    if (type) g.dataset.typeHint = type; else delete g.dataset.typeHint;
    g.replaceChildren(svg('title',{},label), shape, svg('text',{y:-6,class:'wg-meta'}, caption.toUpperCase()),
      svg('text',{y:13,class:'node-label'},shorten(n.label,type === 'ambiguous' ? 98 : 142,'600 14px system-ui')));
    badge(g, W-6, -H+1, change);
  }

  // Surviving parallel links keep their own lanes even if an earlier sibling disappears.
  function assignLanes(saved, edges) {
    const active = new Set(edges.map(e => e.id)), used = new Map();
    for (const [id, r] of saved) {
      if (!active.has(id)) { saved.delete(id); continue; }
      if (!used.has(r.pair)) used.set(r.pair,new Set());
      used.get(r.pair).add(r.lane);
    }
    for (const e of edges) {
      if (saved.has(e.id)) continue; // Projection IDs include both endpoints.
      const pair = JSON.stringify([e.from,e.to].sort());
      if (!used.has(pair)) used.set(pair,new Set());
      const taken = used.get(pair); let lane = 0;
      while (taken.has(lane)) lane++;
      taken.add(lane); saved.set(e.id,{pair,lane});
    }
  }

  // Route through the gutters between ranks instead of drawing across unrelated node centers.
  function route(a, b, lane, h1, h2) {
    const sign = Math.sign(b.x-a.x) || 1, sy = Math.sign(b.y-a.y) || 1;
    const slot = lane % 2 ? (lane+1)/2 : -lane/2;
    if (a === b) {
      const y = a.y-h1-20-lane*34, x = a.x+W+16+lane*5;
      return {points:[[a.x,a.y-h1-2],[a.x,y],[x,y],[x,a.y],[a.x+W+3,a.y]], chip:[a.x+(W+16)/2,y]};
    }
    if (a.row === b.row && Math.abs(a.col-b.col) === 1 && !slot) {
      return {points:[[a.x+sign*(W+2),a.y],[b.x-sign*(W+3),b.y]],chip:[(a.x+b.x)/2,a.y]};
    }
    if (a.row === b.row) {
      const shift = Math.abs(a.col-b.col) === 1 ? lane-1 : lane;
      const side = shift % 2 ? 1 : -1, y = a.y + side*(DY/2+Math.floor(shift/2)*34);
      return {points:[[a.x,a.y+side*(h1+2)],[a.x,y],[b.x,y],[b.x,b.y+side*(h2+3)]],chip:[(a.x+b.x)/2,y]};
    }
    const x = a.x+sign*(DX/2 + 12*slot), x2 = b.x - sign*(W+3);
    const start = [a.x+sign*(W+2),a.y];
    if (a.col === b.col || Math.abs(a.col-b.col) === 1) {
      return {points:[start,[x,a.y],[x,b.y],[a.col === b.col ? b.x+sign*(W+3) : x2,b.y]],chip:[x,(a.y+b.y)/2+slot*16]};
    }
    const y = b.y-sy*(DY/2+slot*12);
    return {points:[start,[x,a.y],[x,y],[b.x,y],[b.x,b.y-sy*(h2+3)]],chip:[(x+b.x)/2,y]};
  }
  function drawEdge(g, e, byId, path, marker, change) {
    const source = sourceOf(e), hint = source === 'hint';
    const descriptor = hint ? 'relationship hint' : source === 'sample' ? 'mapped sample row' : 'untyped link';
    const label = `Link: ${byId.get(e.from).label} / ${e.label} / ${byId.get(e.to).label} (${descriptor}${change ? ', '+change : ''})`;
    g.setAttribute('aria-label',label); Object.assign(g.dataset,{source,from:e.from,to:e.to});
    const d = path.points.map(([x,y],i) => `${i?'L':'M'}${x} ${y}`).join(' '), [x,y] = path.chip;
    const caption = shorten(e.label,94,'600 12px system-ui');
    const w = Math.ceil(Math.max(56,metrics.measureText(caption).width+14));
    g.replaceChildren(svg('title',{},label),svg('path',{d,class:'edge-hit'}),svg('path',{d,class:'edge-line','marker-end':`url(#${marker})`}),
      svg('rect',{x:x-w/2,y:y-15,width:w,height:30,rx:5,class:'edge-chip'}),svg('text',{x,y:y-3,class:'wg-meta'},hint ? 'HINT' : source === 'sample' ? 'ROW' : 'LINK'),
      svg('text',{x,y:y+10,class:'edge-label'},caption)); badge(g,x+w/2,y-15,change);
  }

  function resize(m) {
    const {box,zoom} = m.state;
    m.drawing.setAttribute('viewBox',`${box.x} ${box.y} ${box.w} ${box.h}`);
    m.drawing.style.width = `${box.w*zoom}px`; m.drawing.style.height = `${box.h*zoom}px`;
    m.viewport.dataset.zoom = String(zoom); m.readout.textContent = `${Math.round(zoom*100)}%`;
  }
  function zoomTo(m, action) {
    const v = m.viewport, s = m.state, old = s.zoom, w = v.clientWidth, h = v.clientHeight;
    const cx = (v.scrollLeft+w/2)/old, cy = (v.scrollTop+h/2)/old;
    s.zoom = action === 'fit' ? Math.min(w/s.box.w,h/s.box.h,1) : action === 'actual' ? 1 :
      Math.max(0.125,Math.min(4,old*(action === 'zoom-in' ? 1.25 : 0.8)));
    if (!(s.zoom > 0)) s.zoom = 1;
    resize(m);
    v.scrollTo(action === 'fit' ? 0 : cx*s.zoom-w/2, action === 'fit' ? 0 : cy*s.zoom-h/2);
  }
  function mount(plot) {
    const tools = html('div'); tools.className = 'wg-tools'; tools.setAttribute('role','group'); tools.setAttribute('aria-label','Graph navigation');
    const viewport = html('div'); viewport.className = 'wg-viewport'; viewport.dataset.graphViewport = ''; viewport.tabIndex = 0;
    viewport.setAttribute('role','region'); viewport.setAttribute('aria-label','Evidence graph viewport. Scroll or use arrow keys to pan.');
    const readout = html('output'); readout.setAttribute('aria-label','Graph zoom');
    const delta = html('span'); delta.className = 'wg-delta';
    const drawing = svg('svg',{role:'group','aria-label':'Interactive evidence sketch'}), defs = svg('defs'), marker = `wg-arrow-${++sequence}`;
    const arrow = svg('marker',{id:marker,viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:6,markerHeight:6,orient:'auto'});
    arrow.append(svg('path',{d:'M0 0 L10 5 L0 10 Z',fill:'var(--muted,#526459)'})); defs.append(arrow);
    const links = svg('g'), notes = svg('g'); drawing.append(defs,links,notes); viewport.append(drawing);
    const empty = html('p','Save an answer or map sample columns to begin the sketch.'); empty.className = 'plot-empty';
    const m = {tools,viewport,drawing,readout,delta,links,notes,empty,marker,buttons:new Map()};
    for (const [key,caption,label] of [['zoom-out','-','Zoom out'],['zoom-in','+','Zoom in'],['fit','Fit','Fit graph'],['actual','1:1','Actual size']]) {
      const b = html('button',caption); b.type = 'button'; b.dataset.graphAction = key; b.setAttribute('aria-label',label); b.title = label;
      b.onclick = () => zoomTo(m,key); tools.append(b); if (key === 'zoom-out') tools.append(readout);
    }
    tools.append(delta);
    viewport.addEventListener('scroll',() => {
      if (viewport.isConnected && viewport.clientWidth) {m.state.left = viewport.scrollLeft; m.state.top = viewport.scrollTop;}
    });
    let drag;
    viewport.onpointerdown = ev => {
      if (ev.button !== 0 || ev.pointerType !== 'mouse' || ev.target.closest('[role=button]')) return;
      ev.preventDefault(); viewport.focus({preventScroll:true});
      drag = [ev.clientX,ev.clientY,viewport.scrollLeft,viewport.scrollTop]; viewport.setPointerCapture(ev.pointerId); viewport.dataset.dragging = '';
    };
    viewport.onpointermove = ev => { if (drag) viewport.scrollTo(drag[2]+drag[0]-ev.clientX,drag[3]+drag[1]-ev.clientY); };
    viewport.onlostpointercapture = () => { drag = null; delete viewport.dataset.dragging; };
    plot.classList.add('wg-plot'); plot.replaceChildren(html('style',styles),tools,viewport,empty); mounts.set(plot,m);
    return m;
  }
  function select(m,id,edge) {
    for (const [key,g] of m.buttons) g.setAttribute('aria-pressed',String(id === key && edge === g.hasAttribute('data-edge-id')));
  }
  function button(m, item, edge, change) {
    let g = m.buttons.get(item.id);
    if (!g) {
      // The native picker addresses every item; the optional drawing is one camera tab stop.
      g = svg('g',{role:'button',tabindex:-1,[edge?'data-edge-id':'data-node-id']:item.id});
      const activate = () => {select(m,item.id,edge); m.onSelect?.(m.items.get(item.id),edge,{user:true});};
      g.onclick = activate; g.onkeydown = ev => { if (ev.key === 'Enter' || ev.key === ' ') {ev.preventDefault(); activate();} };
      (edge ? m.links : m.notes).append(g); m.buttons.set(item.id,g);
    }
    if (change) g.dataset.change = change; else delete g.dataset.change;
    return g;
  }
  function render({plot,nodes,edges,diff,scope,selectedId,onSelect}) {
    let m = mounts.get(plot);
    if (m?.viewport.parentElement === plot && m.viewport.clientWidth) {
      m.state.left = m.viewport.scrollLeft; m.state.top = m.viewport.scrollTop;
    } else if (!m || m.viewport.parentElement !== plot) m = mount(plot);
    if (!scopes.has(scope)) scopes.set(scope,{pos:new Map(),lanes:new Map(),zoom:1,left:0,top:0});
    const s = scopes.get(scope); m.state = s; m.onSelect = onSelect;
    const byId = new Map(nodes.map(n => [n.id,n]));
    const valid = edges.filter(e => byId.has(e.from) && byId.has(e.to));
    m.items = new Map([...nodes,...valid].map(item => [item.id,item]));
    for (const [id,g] of m.buttons) if (!m.items.has(id)) {g.remove(); m.buttons.delete(id);}
    const changes = new Map();
    for (const key of ['added','changed']) for (const {id} of diff?.[key] || []) changes.set(id,key);
    const counts = ['added','changed','removed'].map(k => diff?.[k]?.length || 0);
    const summary = `${counts[0]} added, ${counts[1]} changed, ${counts[2]} removed`;
    m.delta.textContent = counts.some(Boolean) ? `+${counts[0]} / ~${counts[1]} / -${counts[2]}` : '';
    m.delta.title = summary; m.delta.setAttribute('aria-label',summary);
    m.viewport.hidden = !nodes.length; m.tools.hidden = !nodes.length; m.empty.hidden = Boolean(nodes.length);
    place(s,nodes,valid); assignLanes(s.lanes,valid);
    if (!nodes.length) {
      m.empty.textContent = counts[2] ? `No evidence items remain. Last edit: ${summary}.` : 'Save an answer or map sample columns to begin the sketch.';
      return;
    }
    const height = id => byId.get(id).kind === 'entity-hint' && hintOf(byId.get(id)) === 'ambiguous' ? H+6 : H;
    let minX = 0, minY = 0, maxX = 1, maxY = 1;
    const bound = (x,y,padX,padY) => {minX=Math.min(minX,x-padX);minY=Math.min(minY,y-padY);maxX=Math.max(maxX,x+padX);maxY=Math.max(maxY,y+padY);};
    for (const e of valid) {
      const path = route(s.pos.get(e.from),s.pos.get(e.to),s.lanes.get(e.id).lane,height(e.from),height(e.to)), change = changes.get(e.id);
      drawEdge(button(m,e,true,change),e,byId,path,m.marker,change);
      for (const [x,y] of path.points) bound(x,y,8,8); bound(...path.chip,70,27);
    }
    for (const n of nodes) {
      const p = s.pos.get(n.id), change = changes.get(n.id);
      drawNode(button(m,n,false,change),n,p,change); bound(p.x,p.y,W+17,H+20);
    }
    select(m,selectedId?.id,Boolean(selectedId?.edge));
    const previous = s.box; s.box = {x:minX,y:minY,w:maxX-minX+1,h:maxY-minY+1};
    resize(m);
    m.viewport.scrollTo(s.left+((previous?.x ?? minX)-minX)*s.zoom,s.top+((previous?.y ?? minY)-minY)*s.zoom);
  }
  window.workingGraph = Object.freeze({render,reset:scope => scopes.delete(scope)});
})();
