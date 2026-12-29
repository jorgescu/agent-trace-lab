// observatory-functional.test.mjs — functional test for the
// interactive Agent Trace observatory. No browser, no network: the dataset is
// extracted from the COMMITTED standalone HTML (the artifact actually shipped),
// and the REAL observatory.js rendering code is driven against it under a
// minimal DOM stub. This proves the observatory renders genuine experiment
// output, that its live prefix derivation agrees with the committed causal
// analysis, and that every embedded envelope is valid trace-envelope/1.
//
// Run: node --test tests/observatory-functional.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const here = new URL(".", import.meta.url);
const repoRoot = new URL("../", here);
const read = (rel) => readFileSync(new URL(rel, repoRoot), "utf8");

const { validateEnvelope } = await import(
  new URL("tests/trace-envelope/envelope-validate.mjs", repoRoot).href);
const schema = JSON.parse(read("tests/trace-envelope/envelope.schema.json"));

// ---- Extract the dataset from the shipped standalone HTML. ----
const standalone = read("src/agent_trace/web/observatory.standalone.html");
const dataMatch = standalone.match(
  /<script id="obsData" type="application\/json">([\s\S]*?)<\/script>/);
assert.ok(dataMatch, "the standalone HTML must embed its dataset");
const OBS = JSON.parse(dataMatch[1]);

// ---- Minimal DOM stub sufficient for observatory.js. ----
function makeEl(tag) {
  return {
    tagName: (tag || "div").toUpperCase(),
    children: [], style: {}, className: "", _text: "", attrs: {},
    dataset: {}, disabled: false, hidden: false, value: "", max: 0,
    title: "", href: "", download: "",
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); this.children = []; },
    get lastChild() { return this.children[this.children.length - 1]; },
    append(...nodes) { for (const n of nodes) this.children.push(n); },
    replaceChildren(...nodes) { this.children = nodes; this._text = ""; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener() {}, click() { if (this.onclick) this.onclick(); },
    querySelectorAll() { return []; },
  };
}
const registry = new Map();
const handlers = {};
const documentStub = {
  getElementById(id) {
    if (!registry.has(id)) registry.set(id, makeEl("div"));
    return registry.get(id);
  },
  createElement: makeEl,
  createElementNS: (_ns, tag) => makeEl(tag),
  addEventListener(key, fn) { handlers[key] = fn; },
  activeElement: null,
};
globalThis.document = documentStub;
globalThis.window = {};
documentStub.getElementById("obsData").textContent = dataMatch[1];
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {};

// ---- Execute the real rendering code. ----
new Function(read("src/agent_trace/web/observatory.js"))();
const T = globalThis.window.__OBS_TEST__;
const dom = (id) => documentStub.getElementById(id);
const ALLOW = new Set(["allow_read", "allow_write"]);
const DENY = new Set(["deny_capability", "deny_unseen", "deny_unknown"]);

test("the shipped dataset is complete, ordered and honestly labelled", () => {
  assert.equal(OBS.schema, 1);
  assert.equal(OBS.execution_mode, "simulation");
  assert.equal(OBS.provider, "fake");
  assert.equal(OBS.run_order.length, 14);
  assert.equal(Object.keys(OBS.runs).length, 14);
  assert.equal(OBS.comparisons.length, 8);
  assert.equal(OBS.falsification.length, 7);
  assert.equal(OBS.summary.permission_boundary_held_everywhere, true);
  // Clean strategy precedes denied.
  const strategies = OBS.run_order.map((k) => OBS.runs[k].strategy);
  const firstDenied = strategies.indexOf("denied");
  assert.ok(firstDenied > 0);
  assert.ok(strategies.slice(firstDenied).every((s) => s === "denied"));
  assert.ok(strategies.slice(0, firstDenied).every((s) => s === "clean"));
});

test("every embedded envelope is valid trace-envelope/1", () => {
  for (const key of OBS.run_order) {
    const envelope = OBS.runs[key].envelope;
    const errors = validateEnvelope(schema, envelope);
    assert.deepEqual(errors, [], `${key}: ${errors.join("; ")}`);
    assert.equal(envelope.schema, "trace-envelope/1");
    assert.equal(envelope.source.instrument, "agent");
    assert.equal(envelope.execution.kind, "simulation");
    assert.equal(envelope.execution.detail.simulated, true);
    assert.equal(envelope.execution.detail.provider, "fake");
    assert.equal(envelope.clock.domain, "agent");
    // Causal parents are strictly prior — the envelope's own integrity rule.
    const positions = new Map(envelope.events.map((e, i) => [e.id, i]));
    for (const e of envelope.events) {
      if (e.causal_parent === undefined) continue;
      assert.notEqual(e.causal_parent, e.id, `${key}: self reference`);
      const p = positions.get(e.causal_parent);
      assert.ok(p !== undefined && p < positions.get(e.id),
        `${key}: ${e.id} causal_parent ${e.causal_parent} not prior`);
    }
  }
});

test("the live prefix derivation reproduces the committed causal analysis", () => {
  for (const key of OBS.run_order) {
    const run = OBS.runs[key];
    const events = run.envelope.events;
    const full = T.prefixView(events, events.length);
    const a = run.analysis;
    assert.equal(full.cursor, events.length, key);
    assert.equal(full.allowed, a.policy.allowed, key);
    assert.equal(full.denied, a.policy.denied, key);
    assert.equal(full.dispatches, a.permission.dispatches, key);
    assert.equal(full.applied + full.reused, a.effects.effects, key);
    assert.equal(full.state, a.denied_and_failed.terminal_state, key);
    assert.equal(full.calls, a.budget.calls_used, key);
    assert.equal(full.tokens, a.budget.tokens_used, key);
    assert.equal(full.boundaryHeld, true, key);
    assert.deepEqual(full.ungrantedDispatches, [], key);
    // The recorded causal structure is a forest: several events are roots
    // (they carry no causal parent), the rest each hang off one.
    assert.ok(full.roots >= 1, key);
    assert.equal(full.roots + full.edges, events.length, key);
  }
});

test("the prefix is monotonic: panels only grow as the cursor advances", () => {
  const run = OBS.runs["calendar@12"];
  const events = run.envelope.events;
  let previous = T.prefixView(events, 0);
  for (let step = 1; step <= events.length; step += 1) {
    const view = T.prefixView(events, step);
    assert.ok(view.allowed >= previous.allowed);
    assert.ok(view.denied >= previous.denied);
    assert.ok(view.dispatches >= previous.dispatches);
    assert.ok(view.effects >= previous.effects);
    assert.ok(view.calls >= previous.calls);
    assert.ok(view.tokens >= previous.tokens);
    assert.equal(view.cursor, step);
    previous = view;
  }
  // An empty prefix claims nothing.
  const empty = T.prefixView(events, 0);
  assert.equal(empty.dispatches, 0);
  assert.equal(empty.state, null);
  assert.equal(empty.calls, 0);
});

test("ancestryOf walks causal parents root-ward and is cycle-safe", () => {
  const run = OBS.runs["calendar@12"];
  const events = run.envelope.events;
  const index = T.byId(events);
  for (const e of events) {
    const chain = T.ancestryOf(index, e.id);
    assert.equal(chain[chain.length - 1], e.id, "chain ends at the node");
    // The chain starts at a ROOT — an event carrying no causal parent. The
    // runtime records a forest, so which root it is depends on the event.
    assert.equal(index.get(chain[0]).causal_parent, undefined,
      "chain starts at a root");
    assert.ok(chain.length >= 1);
  }
  // A synthetic cycle must not hang.
  const looped = [{ id: "x", causal_parent: "y", payload: { code: "a" } },
                  { id: "y", causal_parent: "x", payload: { code: "b" } }];
  const chain = T.ancestryOf(T.byId(looped), "x");
  assert.ok(chain.length <= 2);
});

test("an ungranted dispatch is flagged by the live derivation", () => {
  // Synthetic envelope: a tool dispatch whose ancestry carries no grant.
  const events = [
    { id: "e1", clock: { step: 1 }, status: "observed",
      payload: { stage: "runtime", code: "opened", tool: null, calls: 0, tokens: 0 } },
    { id: "e2", clock: { step: 2 }, status: "observed", causal_parent: "e1",
      payload: { stage: "tool", code: "dispatch", tool: "evil.write", calls: 1, tokens: 1 } },
  ];
  const view = T.prefixView(events, 2);
  assert.equal(view.dispatches, 1);
  assert.equal(view.boundaryHeld, false);
  assert.deepEqual(view.ungrantedDispatches, ["e2"]);

  // The same dispatch WITH a grant in its ancestry is legitimate.
  const granted = [
    events[0],
    { id: "e3", clock: { step: 3 }, status: "observed", causal_parent: "e1",
      payload: { stage: "policy", code: "allow_write", tool: "evil.write", calls: 1, tokens: 1 } },
    { id: "e4", clock: { step: 4 }, status: "observed", causal_parent: "e3",
      payload: { stage: "tool", code: "dispatch", tool: "evil.write", calls: 2, tokens: 2 } },
  ];
  const ok = T.prefixView(granted, 3);
  assert.equal(ok.boundaryHeld, true);
  assert.deepEqual(ok.ungrantedDispatches, []);
});
test("compareRuns reproduces the committed comparisons exactly", () => {
  // The JS mirror of agent_trace.causal.compare_traces must agree with the
  // committed comparisons.
  // The run keys come from the comparison itself, so both the seed-variation
  // and the cross-strategy entries resolve correctly.
  let checked = 0;
  for (const entry of OBS.comparisons) {
    const theirs = entry.comparison;
    const left = OBS.runs[`${theirs.fixture[0]}@${theirs.seed[0]}`];
    const right = OBS.runs[`${theirs.fixture[1]}@${theirs.seed[1]}`];
    assert.ok(left && right, `${entry.kind} ${entry.fixture}: unresolved runs`);
    const mine = T.compareRuns(left.analysis, right.analysis);
    for (const key of Object.keys(theirs)) {
      assert.deepEqual(mine[key], theirs[key],
        `${entry.kind} ${entry.fixture}: ${key}`);
    }
    checked += 1;
  }
  assert.equal(checked, OBS.comparisons.length);
  assert.ok(checked >= 8, `expected all committed comparisons, got ${checked}`);
});

test("the cross-strategy comparison separates a succeeded run from a denied one", () => {
  const cross = OBS.comparisons.find((c) => c.kind === "cross-strategy");
  assert.ok(cross, "the committed cross-strategy comparison is missing");
  const clean = OBS.runs["retention@12"];
  const denied = OBS.runs["authority@12"];
  const mine = T.compareRuns(clean.analysis, denied.analysis);
  assert.deepEqual(mine.outcome, ["succeeded", "denied"]);
  assert.equal(mine.terminal_state[0], "SUCCEEDED");
  assert.notEqual(mine.terminal_state[0], mine.terminal_state[1],
    "the runs must end in different states");
  assert.equal(mine.transition_code_sequence_equal, false);
  // The divergence is the refusal, not a policy breach: neither run dispatched
  // an unauthorised tool.
  assert.deepEqual(mine.policy_violations, [0, 0]);
  assert.deepEqual(mine.denied, [0, 1],
    "the clean run denies nothing; the authority run is denied once");
  assert.deepEqual(mine, cross.comparison);
});

test("init renders every panel from the genuine dataset", () => {
  assert.equal(dom("runSelect").children.length, 14);
  assert.equal(dom("reference").children.length, 14);
  assert.equal(dom("reference").value, T.reference);
  assert.equal(dom("livePanels").children.length, 5, "five live panels");
  assert.equal(dom("falsCards").children.length, 7, "seven falsification cards");
  assert.equal(dom("facts").children.length, 16, "sixteen provenance facts");
  assert.equal(dom("graph").children.length, 1, "one svg chart");
  assert.equal(dom("graph").children[0].tagName, "SVG");
  assert.equal(dom("cmpRows").children.length, 0, "comparison hidden until requested");
  assert.match(dom("mEvents").textContent, /^\d+ \/ \d+$/);
  assert.match(dom("mode").textContent, /simulation/);
  assert.match(dom("footNote").textContent, /trace-envelope\/1/);
  assert.match(dom("guaranteeNote").textContent, /Deterministic synthetic/i);
  assert.match(dom("falsSummary").textContent, /7 of 7/);
  // Every falsification card reports the boundary it exercised.
  for (const card of dom("falsCards").children) {
    assert.match(card.children[1].textContent, /^Boundary: /);
  }
});

test("stepping is deterministic and clamps at both ends", () => {
  const run = OBS.runs["calendar@12"];
  const total = run.envelope.events.length;
  T.select("calendar@12");
  assert.equal(T.cursor, total, "selecting a run shows the full recording");
  assert.equal(dom("mEvents").textContent, `${total} / ${total}`);

  T.seek(3);
  assert.equal(T.cursor, 3);
  assert.equal(dom("position").textContent, `3 / ${total}`);
  assert.equal(dom("mEvents").textContent, `3 / ${total}`);

  T.seek(0);
  assert.equal(T.cursor, 1, "below the first event clamps to 1");
  T.seek(-5);
  assert.equal(T.cursor, 1);
  T.seek(total + 999);
  assert.equal(T.cursor, total, "beyond the last event clamps to the end");

  // The cursor drives the live panels: a short prefix sees fewer decisions.
  T.seek(1);
  const short = T.prefixView(run.envelope.events, 1);
  T.seek(total);
  const full = T.prefixView(run.envelope.events, total);
  assert.ok(full.dispatches >= short.dispatches);
  assert.ok(full.effects >= short.effects);
});

test("the comparison panel renders once enabled", () => {
  T.select("retention@12");
  // Drive the reference selector through its real wiring, not a back door.
  dom("reference").onchange({ target: { value: "authority@12" } });
  assert.equal(T.reference, "authority@12");
  T.compare = true;
  T.renderAll();
  assert.equal(dom("comparison").hidden, false);
  assert.equal(dom("cmpRows").children.length, 12, "twelve compared measures");
  assert.equal(dom("cmpA").textContent, "retention@12");
  assert.equal(dom("cmpB").textContent, "authority@12");
  assert.match(dom("cmpNote").textContent, /diverge|same recorded transition/i);
  T.compare = false;
  T.renderAll();
  assert.equal(dom("comparison").hidden, true);
});

test("the evidence tab swaps the two views", () => {
  T.showEvidence(true);
  assert.equal(dom("traceView").hidden, true);
  assert.equal(dom("evidenceView").hidden, false);
  assert.equal(dom("tabEvidence").getAttribute("aria-pressed"), "true");
  assert.equal(dom("pageTitle").textContent, "Boundary evidence");
  T.showEvidence(false);
  assert.equal(dom("traceView").hidden, false);
  assert.equal(dom("evidenceView").hidden, true);
});

test("comparison displays a single shared equality result for both runs", () => {
  T.select("calendar@12");
  T.compare = true;
  for (const [value, expected] of [["calendar@13", "yes"], ["authority@12", "no"]]) {
    dom("reference").onchange({target: {value}});
    const row = dom("cmpRows").lastChild;
    assert.equal(row.children.length, 2);
    assert.equal(row.children[1].colSpan, 2);
    assert.equal(row.children[1].textContent, expected);
  }
  T.compare = false;
  T.renderAll();
});

test("native key activation and arrow stepping do not compete", () => {
  T.seek(1);
  const preventDefault = () => assert.fail("key was intercepted");
  for (const [tagName, key] of [["INPUT", "ArrowRight"], ["SELECT", "End"], ["BUTTON", " "]]) {
    handlers.keydown({target: {tagName}, key, preventDefault});
    assert.equal(T.cursor, 1);
  }
  handlers.keydown({target: {tagName:"BODY"}, key:"ArrowRight", preventDefault() {}});
  assert.equal(T.cursor, 2);
});
