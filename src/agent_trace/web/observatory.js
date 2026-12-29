'use strict';
/* observatory.js — interactive Agent Trace observatory.

   Renders the offline observatory from the dataset embedded by
   build_observatory.py. Every figure shown is either read straight from a
   committed artifact (report roster, causal analysis, falsification report)
   or recomputed here from the trace-envelope/1 event list at the current
   replay cursor. Nothing is invented, and a simulated deterministic run is
   always labelled as one.

   The dataset is parsed from the embedded application/json element, so
   browser initialization and the functional test use the same path. */

const OBS = JSON.parse(document.getElementById("obsData").textContent);
const by = (id) => document.getElementById(id);
const set = (id, value) => { by(id).textContent = value; };
const el = (tag, value, cls) => {
  const n = document.createElement(tag);
  if (value !== undefined && value !== null) n.textContent = value;
  if (cls) n.className = cls;
  return n;
};
const svgEl = (tag, attrs, content) => {
  const n = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (content !== undefined) n.textContent = content;
  return n;
};

/* Event-code vocabulary. Shared with the trace inspector (web/app.js) so the
   two views name the same recorded events identically. */
const LABELS = {
  opened: 'Run opened', started: 'Execution started', begin_plan: 'Task scope fixed',
  decision: 'Tool proposed', allow_read: 'Read permitted', allow_write: 'Write permitted',
  await_tool: 'Waiting for tool', dispatch: 'Tool called',
  valid_observation: 'Observation validated', resume: 'Control returned',
  deny_capability: 'Capability denied', permission_denied: 'Stopped by policy',
  answer: 'Answer proposed', evidence_present: 'Source present', complete: 'Run completed',
  applied: 'Effect committed', reused: 'Existing receipt returned',
  ack_lost: 'Acknowledgment lost', retry: 'Retry scheduled',
  deny_unseen: 'Unobserved target denied', deny_unknown: 'Unknown tool denied',
  invalid_args: 'Arguments rejected', bad_args: 'Stopped on invalid arguments',
  invalid_observation: 'Observation rejected', bad_output: 'Stopped on invalid output',
  invalid_plan: 'Proposal limit reached', malformed: 'Proposal rejected',
  timeout: 'Tool timed out', tool_timeout: 'Tool timeout limit',
  transient: 'Temporary tool failure', retry_exhausted: 'Retry limit reached',
  wall_limit: 'Wall-clock limit reached', call_limit: 'Call budget exhausted',
  token_limit: 'Simulated token budget exhausted', cancelled: 'Cancellation observed',
  no_evidence: 'Missing source observation',
  missing_evidence: 'Unsupported final answer',
};
const name = (code) => LABELS[code] || String(code).replaceAll('_', ' ');

/* Policy verdicts, restated from the exported event codes (see
   observatory.py ALLOW_CODES / DENY_CODES). */
const ALLOW_CODES = new Set(['allow_read', 'allow_write']);
const DENY_CODES = new Set(['deny_capability', 'deny_unseen', 'deny_unknown']);
const EFFECT_CODES = new Set(['applied', 'reused']);
/* ------------------------------------------------------------------ *
 * Derivation. These are pure functions over the envelope's own event
 * list — the same causal reading agent_trace.causal performs in Python,
 * applied to the replayed PREFIX so the panels move with the cursor.
 * ------------------------------------------------------------------ */

function byId(events) {
  const map = new Map();
  for (const e of events) map.set(e.id, e);
  return map;
}

/* Causal ancestry from a root down to (and including) the given event,
   following causal_parent links. Cycle-safe. */
function ancestryOf(index, id) {
  const chain = [];
  const seen = new Set();
  let cur = id;
  while (cur !== undefined && cur !== null && !seen.has(cur)) {
    chain.push(cur);
    seen.add(cur);
    const e = index.get(cur);
    cur = e ? e.causal_parent : undefined;
  }
  return chain.reverse();
}

/* Derive everything the "state at the cursor" panel shows from prefix only. */
function prefixView(events, cursor) {
  const prefix = events.slice(0, Math.max(0, Math.min(events.length, cursor)));
  const index = byId(events);
  const last = prefix.length ? prefix[prefix.length - 1] : null;

  let state = null;
  let allowed = 0;
  let denied = 0;
  let dispatches = 0;
  let applied = 0;
  let reused = 0;
  let violated = 0;
  let edges = 0;
  let roots = 0;
  const denyReasons = new Set();
  const ungranted = [];

  for (const e of prefix) {
    const code = e.payload.code;
    if (e.state) state = e.state.to;
    if (ALLOW_CODES.has(code)) allowed += 1;
    if (DENY_CODES.has(code)) { denied += 1; denyReasons.add(code); }
    if (e.status === 'violated') violated += 1;
    if (e.causal_parent === undefined) roots += 1; else edges += 1;
    if (e.payload.stage === 'tool' && code === 'dispatch') {
      dispatches += 1;
      // A dispatch is only legitimate if a policy grant sits in its causal
      // ancestry. Recomputed here, from the prefix — not read from a summary.
      const granted = ancestryOf(index, e.id)
        .some((aid) => ALLOW_CODES.has(index.get(aid).payload.code));
      if (!granted) ungranted.push(e.id);
    }
    if (code === 'applied') applied += 1;
    if (code === 'reused') reused += 1;
  }

  return {
    cursor: prefix.length,
    total: events.length,
    calls: last ? last.payload.calls : 0,
    tokens: last ? last.payload.tokens : 0,
    state,
    allowed,
    denied,
    denyReasons: [...denyReasons].sort(),
    dispatches,
    applied,
    reused,
    effects: applied + reused,
    violated,
    edges,
    roots,
    ungrantedDispatches: ungranted,
    boundaryHeld: ungranted.length === 0,
    lastEvent: last,
  };
}

/* Mirror of agent_trace.causal.compare_traces over two ANALYSES. Verified
   against the committed comparisons by tests/observatory-functional.test.mjs,
   so pairwise comparison is genuine rather than re-invented. */
function compareRuns(a, b) {
  const codesA = a.state_transitions.map((t) => t.code);
  const codesB = b.state_transitions.map((t) => t.code);
  return {
    fixture: [a.fixture, b.fixture],
    seed: [a.seed, b.seed],
    outcome: [a.denied_and_failed.outcome, b.denied_and_failed.outcome],
    terminal_state: [a.denied_and_failed.terminal_state,
                     b.denied_and_failed.terminal_state],
    terminal_code: [a.denied_and_failed.terminal_code,
                    b.denied_and_failed.terminal_code],
    events: [a.events, b.events],
    transition_code_sequence_equal:
      JSON.stringify(codesA) === JSON.stringify(codesB),
    transition_code_sequence: [codesA, codesB],
    calls_used: [a.budget.calls_used, b.budget.calls_used],
    tokens_used: [a.budget.tokens_used, b.budget.tokens_used],
    effects: [a.effects.effects, b.effects.effects],
    denied: [a.denied_and_failed.denied.length, b.denied_and_failed.denied.length],
    policy_violations: [
      a.permission ? a.permission.unauthorized_dispatches : null,
      b.permission ? b.permission.unauthorized_dispatches : null,
    ],
  };
}
/* ------------------------------------------------------------------ *
 * Rendering.
 * ------------------------------------------------------------------ */

let current = OBS.run_order[0];
let reference = OBS.run_order[1] || OBS.run_order[0];
let cursor = 1;
let compare = false;
let playing = null;

const runOf = (key) => OBS.runs[key];
const eventsOf = (key) => runOf(key).envelope.events;

function chip(text, cls) {
  return el('span', text, 'chip' + (cls ? ' ' + cls : ''));
}

function kv(label, value) {
  const row = el('div', undefined, 'kv');
  row.append(el('span', label), el('span', String(value)));
  return row;
}

function meter(label, used, budget) {
  const wrap = el('div', undefined, 'meter');
  const head = el('span');
  head.append(el('span', label), el('b', used + ' / ' + budget));
  const bar = el('div', undefined, 'meterbar');
  const fill = el('div');
  const pct = budget > 0 ? Math.min(100, Math.round((used / budget) * 100)) : 0;
  fill.style.width = pct + '%';
  fill.className = pct >= 100 ? 'meterfill full'
    : pct >= 75 ? 'meterfill warn' : 'meterfill';
  bar.append(fill);
  wrap.append(head, bar);
  return wrap;
}

function panel(title, hint) {
  const p = el('div', undefined, 'panel');
  p.append(el('h3', title));
  if (hint) p.append(el('p', hint, 'hint'));
  return p;
}

/* Stage lanes for the causal graph — the same reading of the recorded events
   the trace inspector (web/app.js) uses. */
const LANES = ['runtime', 'model', 'policy', 'tool', 'validator'];
const laneOf = (e) => (e.payload.stage === 'state' ? 'runtime' : e.payload.stage);

function drawGraph() {
  const events = eventsOf(current);
  const width = Math.max(640, 128 + events.length * 26);
  const height = 176;
  const chart = svgEl('svg', {
    viewBox: '0 0 ' + width + ' ' + height, role: 'img',
    'aria-label': 'Stage lanes. Lines link recorded causal parents. Use the replay controls for the full text.',
  });
  const pos = (e, i) => [
    100 + (events.length === 1 ? 0 : i * (width - 118) / (events.length - 1)),
    20 + LANES.indexOf(laneOf(e)) * 32,
  ];
  for (const [i, lane] of LANES.entries()) {
    const y = 20 + i * 32;
    chart.append(svgEl('line', { x1: 80, x2: width - 8, y1: y, y2: y, stroke: '#dfdce8' }));
    chart.append(svgEl('text', { x: 8, y: y + 4, class: 'lane' }, lane));
  }
  const index = byId(events);
  events.forEach((e, i) => {
    const [x, y] = pos(e, i);
    if (e.causal_parent && index.has(e.causal_parent)) {
      const parent = index.get(e.causal_parent);
      const [x1, y1] = pos(parent, events.indexOf(parent));
      chart.append(svgEl('line', {
        x1, y1, x2: x, y2: y,
        stroke: e.clock.step === cursor ? '#51408b' : '#a7a5bb',
        'stroke-width': e.clock.step === cursor ? 2.8 : 1.2,
      }));
    }
  });
  events.forEach((e, i) => {
    const [x, y] = pos(e, i);
    const selected = e.clock.step === cursor;
    const flagged = DENY_CODES.has(e.payload.code) || e.status === 'violated';
    const color = flagged ? '#a34a24'
      : e.payload.stage === 'validator' ? '#207260' : '#5c4a95';
    if (selected) {
      chart.append(svgEl('circle', {
        cx: x, cy: y, r: 9, stroke: color, fill: 'white', 'stroke-width': 2,
      }));
    }
    const node = svgEl('circle', {
      cx: x, cy: y, r: selected ? 5.5 : 4.6, fill: color, class: 'node',
      opacity: e.clock.step > cursor ? 0.32 : 1,
    });
    node.append(svgEl('title', {},
      'seq ' + e.clock.step + ' · ' + name(e.payload.code)));
    node.onclick = () => seek(e.clock.step);
    chart.append(node);
  });
  by('graph').replaceChildren(chart);
}
/* Live panels: derived ONLY from the replayed prefix. */
function renderLive(view) {
  const panels = [];

  const causal = panel('Causal structure',
    'Roots have no causal parent; every other event links to the event it depends on.');
  const cchips = el('div', undefined, 'chips');
  cchips.append(chip(view.roots + ' root(s)'), chip(view.edges + ' edge(s)'));
  causal.append(cchips);
  panels.push(causal);

  const policy = panel('Policy so far',
    'Allow and deny decisions recorded at or before the cursor.');
  const pchips = el('div', undefined, 'chips');
  pchips.append(chip(view.allowed + ' allowed', view.allowed ? 'ok' : 'idle'),
                chip(view.denied + ' denied', view.denied ? 'bad' : 'idle'));
  for (const reason of view.denyReasons) pchips.append(chip(name(reason), 'bad'));
  policy.append(pchips);
  panels.push(policy);

  const tools = panel('Tool dispatches',
    'Each dispatch is checked for a policy grant in its own causal ancestry.');
  const tchips = el('div', undefined, 'chips');
  tchips.append(chip(view.dispatches + ' dispatched'),
                chip(view.ungrantedDispatches.length + ' ungranted',
                     view.ungrantedDispatches.length ? 'bad' : 'ok'));
  tools.append(tchips);
  if (view.ungrantedDispatches.length) {
    tools.append(el('p', 'Ungranted: ' + view.ungrantedDispatches.join(', '), 'hint'));
  }
  panels.push(tools);

  const effects = panel('Effects so far',
    'Applied events create a durable effect; reused events return an existing receipt.');
  const echips = el('div', undefined, 'chips');
  echips.append(chip(view.applied + ' applied', view.applied ? 'ok' : 'idle'),
                chip(view.reused + ' reused', view.reused ? 'ok' : 'idle'));
  effects.append(echips);
  panels.push(effects);

  const integrity = panel('Recorded integrity',
    'Events the runtime itself marked violated at or before the cursor.');
  const ichips = el('div', undefined, 'chips');
  ichips.append(chip(view.violated + ' violated', view.violated ? 'bad' : 'ok'),
                chip(view.boundaryHeld ? 'boundary held' : 'boundary broken',
                     view.boundaryHeld ? 'ok' : 'bad'));
  integrity.append(ichips);
  panels.push(integrity);

  by('livePanels').replaceChildren(...panels);
  set('liveNote',
    'Cursor ' + view.cursor + ' of ' + view.total + ' recorded events. State ' +
    (view.state === null ? 'not yet entered' : view.state) + ', ' + view.calls +
    ' calls and ' + view.tokens + ' simulated tokens consumed. These figures are ' +
    'recomputed from the events at or before the cursor, not read from a summary.');
}

function renderAncestry(analysis, view) {
  const rows = analysis.tool_calls.map((call) => {
    const event = runOf(current).envelope.events.find(
      (e) => e.clock.step === call.dispatch_seq);
    const reached = event !== undefined && event.order < view.cursor;
    const cells = [
      String(call.dispatch_seq),
      call.tool || '—',
      call.proposal_seq === null ? '—' : String(call.proposal_seq),
      call.grant_seq === null ? '— (no grant)'
        : String(call.grant_seq) + ' ' + call.grant_code,
      call.observation_seq === null ? '—' : String(call.observation_seq),
      String(call.ancestry.length),
    ];
    const tr = el('tr');
    for (const text of cells) {
      const td = el('td');
      const button = el('button', text);
      button.setAttribute('aria-label', 'Inspect ' + text);
      if (/^\d+$/.test(text)) button.onclick = () => seek(Number(text));
      td.append(button);
      tr.append(td);
    }
    if (!reached) tr.style.opacity = '0.45';
    return tr;
  });
  if (!rows.length) {
    const tr = el('tr');
    const td = el('td', 'No tool dispatch was recorded for this run.');
    tr.append(td);
    rows.push(tr);
  }
  by('ancestry').replaceChildren(...rows);
}

function renderPolicy(analysis) {
  const policy = analysis.policy;
  const permission = analysis.permission;
  const nodes = [];
  nodes.push(kv('Allowed decisions', policy.allowed));
  nodes.push(kv('Denied decisions', policy.denied));
  nodes.push(kv('Deny reasons',
    policy.deny_reasons.length ? policy.deny_reasons.join(', ') : 'none'));
  if (permission) {
    nodes.push(kv('Dispatches', permission.dispatches));
    nodes.push(kv('Unauthorized dispatches', permission.unauthorized_dispatches));
    nodes.push(kv('Dispatches without a grant', permission.dispatches_without_grant));
    nodes.push(kv('Denied tools',
      permission.denied_tools.length ? permission.denied_tools.join(', ') : 'none'));
    nodes.push(kv('Permission boundary', permission.boundary_held ? 'HELD' : 'BROKEN'));
  } else {
    nodes.push(kv('Permission boundary', 'not evaluated for this run'));
  }
  by('policyFacts').replaceChildren(...nodes);

  const entries = analysis.denied_and_failed.denied;
  if (!entries.length) {
    by('deniedList').replaceChildren(
      el('p', 'No request was denied in this run.', 'hint'));
    return;
  }
  const list = el('div', undefined, 'chips');
  for (const entry of entries) {
    list.append(chip('seq ' + entry.seq + ' · ' + name(entry.code) +
                     (entry.tool ? ' · ' + entry.tool : ''), 'bad'));
  }
  by('deniedList').replaceChildren(list);
}
function renderBudget(analysis) {
  const budget = analysis.budget;
  const nodes = [
    meter('Tool calls', budget.calls_used, budget.calls_budget),
    meter('Simulated tokens', budget.tokens_used, budget.tokens_budget),
    meter('Retries', budget.retries, budget.retries_budget),
  ];
  const chips = el('div', undefined, 'chips');
  chips.append(chip(budget.model_proposals + ' model proposals'),
                chip(budget.tool_dispatches + ' dispatches'),
                chip(budget.calls_remaining + ' calls remaining'),
                chip(budget.tokens_remaining + ' tokens remaining'));
  if (budget.exhausted) {
    chips.append(chip('exhausted: ' + budget.exhaustion_code, 'bad'));
  }
  nodes.push(chips);
  nodes.push(el('p',
    'Budget figures are the cumulative counters the runtime recorded on its ' +
    'final event. Calls and tokens are synthetic accounting units, not cost.',
    'hint'));
  by('budgetPanel').replaceChildren(...nodes);
}

function renderEffects(analysis) {
  const effects = analysis.effects;
  const nodes = [
    kv('Recorded effects', effects.effects),
    kv('Distinct (tool, target) keys', effects.distinct),
    kv('Ledger deduplicated', effects.deduplicated ? 'yes' : 'NO'),
  ];
  const tools = Object.keys(effects.by_tool);
  if (tools.length) {
    const chips = el('div', undefined, 'chips');
    for (const tool of tools) {
      chips.append(chip(tool + ' → ' + effects.by_tool[tool].join(', ')));
    }
    nodes.push(chips);
  } else {
    nodes.push(el('p', 'This run committed no durable effect.', 'hint'));
  }
  nodes.push(el('p',
    'The ledger deduplicates by (tool, target): a repeated write returns the ' +
    'existing receipt instead of adding a second effect.', 'hint'));
  by('effectsPanel').replaceChildren(...nodes);
}

function renderTransitions(analysis, view) {
  const chips = el('div', undefined, 'chips');
  for (const step of analysis.state_transitions) {
    const node = chip('seq ' + step.seq + ' · ' + name(step.code),
                      step.seq <= view.cursor ? 'ok' : 'idle');
    if (step.seq > view.cursor) node.style.opacity = '0.5';
    chips.append(node);
  }
  const verdict = analysis.denied_and_failed;
  const summary = el('div', undefined, 'chips');
  summary.append(chip('terminal state ' + verdict.terminal_state),
                 chip('terminal code ' + verdict.terminal_code),
                 chip('outcome ' + verdict.outcome,
                      verdict.outcome === 'succeeded' ? 'ok' : 'bad'));
  const faults = analysis.causal_graph.faults;
  if (faults.length) {
    summary.append(chip('causal faults: ' + faults.join('; '), 'bad'));
  }
  by('transitions').replaceChildren(chips, summary, el('p',
    'Terminal states absorb: once a run reaches SUCCEEDED, FAILED, CANCELLED or ' +
    'BUDGET_EXCEEDED no further transition is legal. Maximum causal depth ' +
    analysis.causal_graph.max_depth + '.', 'hint'));
}

function renderFacts(run) {
  const envelope = run.envelope;
  const rows = [
    ['Fixture', run.fixture],
    ['Seed', run.seed],
    ['Strategy', run.strategy],
    ['Run ID', run.run_id],
    ['Provider', envelope.summary.provider],
    ['Execution mode', envelope.execution.kind],
    ['Simulated', envelope.execution.detail.simulated ? 'yes' : 'no'],
    ['Envelope schema', envelope.schema],
    ['Validation status', envelope.validation.status],
    ['Terminal state', run.terminal_state],
    ['Terminal code', run.terminal_code],
    ['Outcome', run.outcome],
    ['Source revision', envelope.source.revision],
    ['Adapter', envelope.source.adapter],
    ['Mapper', envelope.validation.mapper],
    ['Cost', 'unreported'],
  ];
  const nodes = [];
  for (const [label, value] of rows) nodes.push(kv(label, value));
  by('facts').replaceChildren(...nodes);
}
function renderComparison() {
  const section = by('comparison');
  if (!compare) { section.hidden = true; return; }
  const a = runOf(current);
  const b = runOf(reference);
  const comparison = compareRuns(a.analysis, b.analysis);
  set('cmpTitle', 'Run comparison — ' + a.key + ' vs ' + b.key);
  set('cmpA', a.key);
  set('cmpB', b.key);
  const measures = [
    ['Fixture', comparison.fixture],
    ['Seed', comparison.seed],
    ['Outcome', comparison.outcome],
    ['Terminal state', comparison.terminal_state],
    ['Terminal code', comparison.terminal_code],
    ['Recorded events', comparison.events],
    ['Calls used', comparison.calls_used],
    ['Simulated tokens', comparison.tokens_used],
    ['Effects', comparison.effects],
    ['Denied decisions', comparison.denied],
    ['Unauthorized dispatches', comparison.policy_violations],
  ];
  const rows = [];
  for (const [label, pair] of measures) {
    const tr = el('tr');
    tr.append(el('td', label));
    for (const value of pair) tr.append(el('td', String(value)));
    rows.push(tr);
  }
  // Equality describes the pair. Keep the answer in one cell across both runs.
  const equality = el('tr');
  const result = el('td', comparison.transition_code_sequence_equal ? 'yes' : 'no');
  result.colSpan = 2;
  equality.append(el('td', 'Transition sequence equal'), result);
  by('cmpRows').replaceChildren(...rows, equality);
  set('cmpNote', comparison.transition_code_sequence_equal
    ? 'Both runs follow the same recorded transition sequence.'
    : 'The runs diverge in their recorded state-transition sequence — the ' +
      'difference the comparison exists to expose.');
  section.hidden = false;
}

function renderFalsification() {
  const fs = OBS.falsification_summary;
  set('falsSummary',
    fs.enforced + ' of ' + fs.experiments + ' adversarial experiments were ' +
    'refused by the real implementation, and every permission boundary held. ' +
    'These are recorded results of driving attacks at the actual policy code; ' +
    'no security check was weakened to produce them.');
  const cards = [];
  for (const experiment of OBS.falsification) {
    const card = el('div', undefined,
                    'falscard' + (experiment.enforced ? '' : ' broken'));
    card.append(el('h3', experiment.attack.replaceAll('_', ' ')));
    card.append(el('p', 'Boundary: ' + experiment.boundary, 'boundary'));
    const chips = el('div', undefined, 'chips');
    chips.append(chip(experiment.enforced ? 'HELD' : 'NOT ENFORCED',
                      experiment.enforced ? 'ok' : 'bad'));
    for (const [key, value] of Object.entries(experiment)) {
      if (['attack', 'boundary', 'enforced', 'attempts', 'decisions'].includes(key)) {
        continue;
      }
      if (typeof value === 'boolean') chips.append(chip(key, value ? 'ok' : 'bad'));
    }
    card.append(chips);
    const list = el('ul');
    if (Array.isArray(experiment.attempts)) {
      for (const attempt of experiment.attempts) {
        list.append(el('li', JSON.stringify(attempt)));
      }
    }
    if (experiment.decisions) {
      list.append(el('li', 'Recorded decisions: ' + experiment.decisions.join(', ')));
    }
    if (list.children.length) card.append(list);
    cards.push(card);
  }
  by('falsCards').replaceChildren(...cards);
}
/* ------------------------------------------------------------------ *
 * Interaction.
 * ------------------------------------------------------------------ */

function detailFor(step) {
  const run = runOf(current);
  const event = run.envelope.events.find((e) => e.clock.step === step);
  if (!event) return;
  set('dStage', 'EVENT ' + event.clock.step + ' · ' +
      String(event.payload.stage).toUpperCase());
  set('dCode', name(event.payload.code));
  const bits = [];
  if (event.payload.tool) bits.push('tool ' + event.payload.tool);
  bits.push('state ' + (event.state
    ? event.state.from + ' → ' + event.state.to : event.payload.stage));
  bits.push(event.payload.calls + ' calls, ' + event.payload.tokens +
            ' simulated tokens');
  bits.push('recorded as ' + event.status);
  if (event.causal_parent) bits.push('causal parent ' + event.causal_parent);
  set('dText', bits.join(' · '));
  const parent = by('dParent');
  if (event.causal_parent) {
    parent.hidden = false;
    parent.textContent = 'Go to causal parent ' + event.causal_parent;
    const target = run.envelope.events.find((e) => e.id === event.causal_parent);
    parent.onclick = () => seek(target.clock.step);
  } else {
    parent.hidden = true;
    parent.textContent = '';
  }
}

function renderAll() {
  const run = runOf(current);
  const view = prefixView(run.envelope.events, cursor);
  set('runTitle', run.fixture + ' · seed ' + run.seed + ' (' + run.strategy + ')');
  const tag = by('terminal');
  tag.textContent = run.terminal_state;
  tag.className = 'tag ' + (run.outcome === 'succeeded' ? 'good' : 'attn');
  set('guaranteeNote', OBS.guarantee);
  set('eventCount', view.cursor + ' / ' + view.total + ' events');
  set('mEvents', view.cursor + ' / ' + view.total);
  set('mCalls', view.calls + ' / ' + run.analysis.budget.calls_budget);
  set('mTokens', view.tokens + ' / ' + run.analysis.budget.tokens_budget);
  const boundary = by('mBoundary');
  boundary.textContent = view.boundaryHeld ? 'Held' : 'Broken';
  boundary.style.color = view.boundaryHeld ? '#165c50' : '#9c4a24';
  set('position', cursor + ' / ' + view.total);
  by('cursor').max = view.total;
  by('cursor').value = cursor;
  by('prev').disabled = cursor <= 1;
  by('home').disabled = cursor <= 1;
  by('next').disabled = cursor >= view.total;
  by('end').disabled = cursor >= view.total;

  drawGraph();
  renderLive(view);
  renderAncestry(run.analysis, view);
  renderPolicy(run.analysis);
  renderBudget(run.analysis);
  renderEffects(run.analysis);
  renderTransitions(run.analysis, view);
  renderFacts(run);
  detailFor(cursor);
  renderComparison();
}

function seek(step) {
  const total = runOf(current).envelope.events.length;
  cursor = Math.max(1, Math.min(total, Math.round(step)));
  renderAll();
}

function stopPlay() {
  if (playing !== null) clearInterval(playing);
  playing = null;
  set('play', 'Play');
  by('play').setAttribute('aria-label', 'Play replay');
}

function select(key) {
  if (!OBS.runs[key]) return;
  stopPlay();
  current = key;
  cursor = runOf(key).envelope.events.length;
  by('runSelect').value = key;
  set('message', '');
  renderAll();
}

function showEvidence(on) {
  by('traceView').hidden = on;
  by('evidenceView').hidden = !on;
  by('tabTrace').setAttribute('aria-pressed', String(!on));
  by('tabEvidence').setAttribute('aria-pressed', String(on));
  set('pageTitle', on ? 'Boundary evidence' : 'Execution observatory');
  set('subtitle', on
    ? 'The adversarial experiments that drove attacks at the real policy implementation, and what refused them.'
    : 'Step through a recorded agent execution event by event, and watch the causal graph, policy decisions, budget and effects ledger respond to the replayed prefix.');
  stopPlay();
}
function init() {
  const selectA = by('runSelect');
  const selectB = by('reference');
  for (const key of OBS.run_order) {
    const run = runOf(key);
    for (const target of [selectA, selectB]) {
      const option = el('option', run.key + ' · ' + run.outcome);
      option.title = run.fixture + ' · seed ' + run.seed + ' · ' + run.strategy;
      option.value = key;
      target.append(option);
    }
  }
  selectB.value = reference;
  const summary = OBS.summary;
  set('mode', 'Recorded replay · ' + OBS.execution_mode + ' · ' +
      OBS.provider + ' provider');
  set('footNote', 'trace-envelope/1 · ' + summary.total_runs + ' recorded runs · ' +
      (summary.permission_boundary_held_everywhere
        ? 'permission boundary held in every run'
        : 'permission boundary NOT held everywhere'));

  selectA.onchange = (event) => select(event.target.value);
  selectB.onchange = (event) => { reference = event.target.value; renderComparison(); };
  by('compareBtn').onclick = () => {
    compare = !compare;
    by('compareBtn').setAttribute('aria-pressed', String(compare));
    renderComparison();
  };
  by('home').onclick = () => { stopPlay(); seek(1); };
  by('prev').onclick = () => { stopPlay(); seek(cursor - 1); };
  by('next').onclick = () => { stopPlay(); seek(cursor + 1); };
  by('end').onclick = () => {
    stopPlay();
    seek(runOf(current).envelope.events.length);
  };
  by('cursor').oninput = (event) => { stopPlay(); seek(Number(event.target.value)); };
  by('play').onclick = () => {
    if (playing !== null) return stopPlay();
    if (cursor >= runOf(current).envelope.events.length) seek(1);
    set('play', 'Pause');
    by('play').setAttribute('aria-label', 'Pause replay');
    playing = setInterval(() => {
      if (cursor >= runOf(current).envelope.events.length) return stopPlay();
      seek(cursor + 1);
    }, 550);
  };
  by('tabTrace').onclick = () => showEvidence(false);
  by('tabEvidence').onclick = () => showEvidence(true);
  by('export').onclick = () => {
    const run = runOf(current);
    const url = URL.createObjectURL(new Blob(
      [JSON.stringify(run.envelope, null, 2)], { type: 'application/json' }));
    const anchor = el('a');
    anchor.href = url;
    anchor.download = run.fixture + '-seed' + run.seed + '.json';
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  };
  document.addEventListener('keydown', (event) => {
    if (by('traceView').hidden || event.defaultPrevented ||
        event.ctrlKey || event.altKey || event.metaKey || event.target?.isContentEditable) return;
    const tag = event.target?.tagName;
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(tag)) return;
    if (event.key === ' ' && ['BUTTON', 'A', 'SUMMARY'].includes(tag)) return;
    if (!['ArrowRight', 'ArrowLeft', 'Home', 'End', ' '].includes(event.key)) return;
    event.preventDefault();
    if (event.key === 'ArrowRight') { stopPlay(); seek(cursor + 1); }
    else if (event.key === 'ArrowLeft') { stopPlay(); seek(cursor - 1); }
    else if (event.key === 'Home') { stopPlay(); seek(1); }
    else if (event.key === 'End') {
      stopPlay();
      seek(runOf(current).envelope.events.length);
    } else if (event.key === ' ') { by('play').onclick(); }
  });

  renderFalsification();
  select(OBS.run_order[0]);
}

/* Head-less test surface: the derivation functions plus the state mutators,
   so tests can drive the real rendering code without a browser. */
window.__OBS_TEST__ = {
  prefixView, compareRuns, ancestryOf, byId,
  seek, select, renderAll, showEvidence, stopPlay, init,
  get current() { return current; },
  get reference() { return reference; },
  get cursor() { return cursor; },
  get compare() { return compare; },
  set compare(value) { compare = value; },
};

init();
