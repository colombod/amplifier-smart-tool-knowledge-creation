// Local counterpart of interview/playground.py. The parity suite exercises this packaged script.
(() => {
  'use strict';
  const MAX_ROWS = 160, MAX_FIELDS = 12, MAX_TEXT = 1024;
  const suppressed = 'tool_projection is false for this evidence. Usage is unknown (projection not served).';
  const badFlag = 'Usage unknown: when supplied, tool_projection must be a Boolean.';
  const unsafeNumber = 'Numeric identity is outside the safe range. Quote the value as text for exact projection.';
  const blank = value => /^(?:\p{White_Space}|[\u001c-\u001f])*$/u.test(value);
  const callEvents = ['tool.requested', 'tool.started'];
  const fail = message => { throw new Error(message); };
  const named = (fields, name) => typeof fields[name] === 'string' && !blank(fields[name]);
  const unsafe = value => typeof value === 'number' && Math.abs(value) > Number.MAX_SAFE_INTEGER;

  function text(value, subject, nonblank = false) {
    if (typeof value !== 'string' || value.length > 2 * MAX_TEXT || [...value].length > MAX_TEXT || (nonblank && blank(value))) {
      fail(`Use ${nonblank ? 'nonblank text' : 'text'} of at most ${MAX_TEXT} characters for ${subject}.`);
    }
    if (/[\uD800-\uDFFF]/u.test(value)) fail(`Use valid Unicode for ${subject}.`);
    return value;
  }

  function scalar(value) {
    if (typeof value === 'string') text(value, 'each literal or cell');
    else if (value !== null && typeof value !== 'boolean' && !Number.isFinite(value)) {
      fail('Use flat JSON scalar values: text, null, booleans, or finite numbers.');
    }
  }

  // Only own data properties participate. Fields named e.g. "__proto__" are ordinary data.
  function object(value, maxKeys, message) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) fail(message);
    const result = Object.create(null), keys = Reflect.ownKeys(value);
    if (keys.length > maxKeys) fail(message);
    for (const key of keys) {
      const d = Object.getOwnPropertyDescriptor(value, key);
      if (typeof key !== 'string' || !d.enumerable || !Object.hasOwn(d, 'value')) fail(message);
      result[key] = d.value;
    }
    return result;
  }

  function exact(value, ...keys) {
    return Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k));
  }

  function inputs(args) {
    const message = 'Supply exactly records and rule. No notebook key is needed.';
    const input = object(args, 2, message);
    if (!exact(input, 'records', 'rule')) fail(message);
    const ruleError = 'Unsupported rule shape. Use literal with field, equals, source, target and relation, or just kind: usage or origin.';
    const rule = object(input.rule, 6, ruleError);
    if (rule.kind === 'literal' && exact(rule, 'kind', 'field', 'equals', 'source', 'target', 'relation')) {
      for (const key of ['field', 'source', 'target', 'relation']) text(rule[key], `rule.${key}`, true);
      scalar(rule.equals);
      if (rule.source === rule.target) fail('Choose different source and target field names.');
    } else if (!exact(rule, 'kind') || !['usage', 'origin'].includes(rule.kind)) fail(ruleError);
    const records = input.records, rows = new Map();
    if (!Array.isArray(records) || records.length > MAX_ROWS) fail(`Supply an array of at most ${MAX_ROWS} evidence records.`);
    const rowError = 'Give each record exactly id, layer, label and fields.';
    for (let i = 0; i < records.length; i++) {
      const d = Object.getOwnPropertyDescriptor(records, i);
      if (!d || !Object.hasOwn(d, 'value')) fail(rowError);
      const row = object(d.value, 4, rowError);
      if (!exact(row, 'id', 'layer', 'label', 'fields')) fail(rowError);
      text(row.id, 'each row ID', true);
      if (rows.has(row.id)) fail('Give each evidence row a unique ID, including across layers.');
      if (row.layer !== 'observed' && row.layer !== 'scratch') fail('Use observed or scratch for each input layer.');
      text(row.label, 'each row label');
      const fields = object(row.fields, MAX_FIELDS, `Supply a flat fields object with at most ${MAX_FIELDS} named fields.`);
      for (const [field, value] of Object.entries(fields)) { text(field, 'each field name', true); scalar(value); }
      rows.set(row.id, fields);
    }
    return {rows, rule};
  }

  function endpoint(mode, field, value, scope = '') {
    const name = String(value);
    return {id: 'node:' + JSON.stringify([mode, scope, field, typeof value, name]), name};
  }

  function projection(rows) {
    const matches = new Map(), nodes = new Map(), edges = new Map(), order = new Map();
    for (const id of rows.keys()) {
      order.set(id, order.size);
      matches.set(id, {id, matched: false, reason: ''});
    }
    function add(table, item, ids) {
      if (!table.has(item.id)) table.set(item.id, {...item, sources: new Set()});
      const sources = table.get(item.id).sources;
      for (const id of ids) sources.add(id);
    }
    const ordered = table => [...table.values()].map(item => ({...item, sources: [...item.sources].sort((a,b) => order.get(a) - order.get(b))}));
    return {
      unknown(id, reason) { if (!matches.get(id).matched) matches.get(id).reason = reason; },
      derive(start, end, label, sources, reason) {
        add(nodes, start, sources); add(nodes, end, sources);
        const id = 'edge:' + JSON.stringify([start.id, label, end.id]);
        add(edges, {id, from: start.id, to: end.id, label}, sources);
        for (const key of sources) matches.set(key, {id: key, matched: true, reason});
      },
      result() { return {nodes: ordered(nodes), edges: ordered(edges), matches: [...matches.values()]}; }
    };
  }

  function literal(g, key, fields, rule) {
    if (!Object.hasOwn(fields, rule.field)) return g.unknown(key, 'This row is missing the predicate field.');
    const observed = fields[rule.field];
    if (unsafe(rule.equals) || unsafe(observed)) return g.unknown(key, unsafeNumber);
    if (observed !== rule.equals) return g.unknown(key, 'The observed value does not equal the typed literal.');
    for (const role of ['source', 'target']) {
      const value = fields[rule[role]];
      if (value == null || (typeof value === 'string' && blank(value))) return g.unknown(key, `This row needs a nonblank, non-null ${role} field.`);
      if (unsafe(value)) return g.unknown(key, unsafeNumber);
    }
    g.derive(endpoint('literal', rule.source, fields[rule.source]), endpoint('literal', rule.target, fields[rule.target]),
      rule.relation, [key], 'This row matches the typed literal and supplies both endpoints for the hypothesis.');
  }

  function origin(g, key, f) {
    if (f.event !== 'kind.declared') return g.unknown(key, "Need a kind.declared observation; a kind's spelling does not establish origin.");
    if (!named(f, 'kind') || !named(f, 'version')) return g.unknown(key, 'Origin unclassified: supply a nonblank kind name and version as text.');
    if (f.native_event === true) return g.unknown(key, 'Native kind: explicit translation evidence is required and is not evaluated by this rule.');
    if (f.native_event !== false) return g.unknown(key, 'Origin unclassified: need a Boolean native_event declaration.');
    g.derive(endpoint('origin', 'kind', f.kind), endpoint('origin', 'version', f.version), 'Core kind at', [key],
      'Declared native_event is false at this version; this supports the Core-origin hypothesis.');
  }

  function usage(g, rows) {
    const episodes = new Map(), tools = new Map(), calls = new Map(), unserved = new Set();
    const scoped = (scope, value) => JSON.stringify([scope, value]);
    const invalidFlag = f => Object.hasOwn(f, 'tool_projection') && typeof f.tool_projection !== 'boolean';
    function index(table, pair, key) {
      if (!table.has(pair)) table.set(pair, []);
      table.get(pair).push(key);
    }
    for (const [key, f] of rows) {
      let reason;
      if (f.tool_projection === false && named(f, 'scope') && named(f, 'episode')) unserved.add(scoped(f.scope, f.episode));
      if (!['episode.known', 'tool.class', ...callEvents].includes(f.event)) {
        reason = 'Not a supported usage witness. Return or emission order cannot establish use, success or contribution.';
      } else if (!named(f, 'scope')) reason = 'Need a nonblank scope as text to join this witness.';
      else if (callEvents.includes(f.event)) {
        if (Object.hasOwn(f, 'native_event') && f.native_event !== false) {
          reason = 'Unclassified event: use an explicitly mapped Core observation. Native events require translation evidence.';
        } else if (Object.hasOwn(f, 'attempt') && !named(f, 'attempt') && !(Number.isSafeInteger(f.attempt) && f.attempt >= 0)) {
          reason = 'Need a nonblank text or nonnegative safe integer attempt, or omit it if undistinguished.';
        } else if (!named(f, 'call_id') || !named(f, 'episode')) {
          reason = 'Need a nonblank call_id and episode as text on this observation.';
        } else if (!named(f, 'tool') && (f.event === 'tool.requested' || Object.hasOwn(f, 'tool'))) {
          reason = 'Need a nonblank tool class name as text. Only an omitted start tool can be resolved via a request.';
        } else {
          index(calls, JSON.stringify([f.scope, f.call_id, f.attempt]), key);
          reason = 'Need an explicitly mapped start; a request alone does not establish use.';
        }
      } else {
        const field = f.event === 'episode.known' ? 'episode' : 'tool';
        if (named(f, field)) {
          index(field === 'episode' ? episodes : tools, scoped(f.scope, f[field]), key);
          reason = 'Declaration alone is not usage; need an explicitly mapped start in the same scope.';
        } else reason = `This declaration needs a nonblank ${field} as text.`;
      }
      g.unknown(key, f.tool_projection === false ? suppressed : (invalidFlag(f) ? badFlag : reason));
    }
    for (const members of calls.values()) {
      const fields = members.map(key => rows.get(key));
      const {scope, episode} = fields[0];
      const toolNames = new Set(fields.filter(f => Object.hasOwn(f, 'tool')).map(f => f.tool));
      if (!fields.every(f => f.episode === episode) || toolNames.size > 1) {
        for (const key of members) g.unknown(key, 'Ambiguous scoped call/attempt: observations disagree about the episode or tool.');
        continue;
      }
      const requests = members.filter(key => rows.get(key).event === 'tool.requested');
      for (const start of members) {
        const f = rows.get(start);
        if (f.event !== 'tool.started') continue;
        if (!Object.hasOwn(f, 'tool') && !requests.length) {
          g.unknown(start, 'Start omits the tool; need a class-bearing request for this same scoped call, episode and attempt.');
          continue;
        }
        const tool = f.tool ?? rows.get(requests[0]).tool;
        const episodeKey = scoped(scope, episode), toolKey = scoped(scope, tool);
        if (!episodes.has(episodeKey) || !tools.has(toolKey)) {
          g.unknown(start, 'Need episode.known and tool.class declarations for these names in this scope; usage is unknown.');
          continue;
        }
        const sources = [...episodes.get(episodeKey), ...tools.get(toolKey), ...requests, start];
        let reason;
        if (unserved.has(episodeKey) || sources.some(key => rows.get(key).tool_projection === false)) reason = suppressed;
        else if (sources.some(key => invalidFlag(rows.get(key)))) reason = badFlag;
        else {
          g.derive(endpoint('usage', 'episode', episode, scope), endpoint('usage', 'tool', tool, scope), 'used tool', sources,
            'The scoped episode, tool class and mapped start support a usage hypothesis, not success or contribution.');
          continue;
        }
        for (const key of sources) g.unknown(key, reason);
      }
    }
  }

  function project(args) {
    const {rows, rule} = inputs(args), g = projection(rows);
    if (rule.kind === 'usage') usage(g, rows);
    else for (const [key, fields] of rows) {
      if (rule.kind === 'literal') literal(g, key, fields, rule);
      else origin(g, key, fields);
    }
    return g.result();
  }
  window.playgroundEngine = {project};
})();
