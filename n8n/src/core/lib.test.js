// node n8n/src/core/lib.test.js
const assert = require('node:assert/strict');
const L = require('./lib');
const config = require('../../../config/ghl_demo.json');

const lead = { id: 1, status: 'qualifying', consent_ts: 'x', turns: 1, source: 'ghl_form', crm_contact_id: 'c1', crm_opportunity_id: 'o1', first_name: 'Alex' };
const state = { fields: {}, offered_slots: [] };
const pre = { action: 'continue' };
const ex = (fields, extra = {}) => ({ fields, intent: 'answer', chosen_slot: null, confidence: 0.9, reason: 'r', ...extra });

// pre rules
assert.equal(L.preRules({ text: 'stop', lead, config }).action, 'opt_out');
assert.equal(L.preRules({ text: 'hi', lead: { ...lead, status: 'booked' }, config }).action, 'closed');
assert.equal(L.preRules({ text: 'hi', lead: { ...lead, consent_ts: null }, config }).action, 'handoff');

// coerce
assert.equal(L.coerce('owns_home', 'yes'), true);
assert.equal(L.coerce('monthly_bill_usd', '$180'), 180);

// decide: ask for first missing field
let d = L.decide({ lead, config, state, pre, extraction: ex({ city: 'Austin' }) });
assert.equal(d.action, 'ask'); assert.equal(d.field, 'owns_home');
// out of area
d = L.decide({ lead, config, state, pre, extraction: ex({ city: 'Dallas' }) });
assert.equal(d.status, 'nurture'); assert.equal(d.reason, 'out_of_area');
// renter
d = L.decide({ lead, config, state, pre, extraction: ex({ city: 'Austin', owns_home: false }) });
assert.equal(d.reason, 'not_owner');
// low bill
d = L.decide({ lead, config, state, pre, extraction: ex({ city: 'Austin', owns_home: true, monthly_bill_usd: 40 }) });
assert.equal(d.reason, 'bill_too_low');
// qualified -> offer slots
const full = { city: 'Austin', owns_home: true, monthly_bill_usd: 180, timeline: 'this month' };
d = L.decide({ lead, config, state, pre, extraction: ex(full) });
assert.equal(d.action, 'offer_slots');
// chooses slot 2
const offered = ['2026-11-11T09:00:00-06:00', '2026-11-11T13:00:00-06:00', '2026-11-12T09:00:00-06:00'];
d = L.decide({ lead, config, state: { fields: full, offered_slots: offered }, pre, extraction: ex({}, { chosen_slot: 2, intent: 'book' }) });
assert.equal(d.action, 'book'); assert.equal(d.slot, offered[1]);
// invented slot number -> asks again
d = L.decide({ lead, config, state: { fields: full, offered_slots: offered }, pre, extraction: ex({}, { chosen_slot: 7 }) });
assert.equal(d.action, 'ask_slot');
// angry / human / stop
assert.equal(L.decide({ lead, config, state, pre, extraction: ex({}, { intent: 'angry' }) }).status, 'handoff');
assert.equal(L.decide({ lead, config, state, pre, extraction: ex({}, { intent: 'stop' }) }).status, 'opted_out');
// low confidence twice -> handoff
d = L.decide({ lead, config, state, pre, extraction: ex({}, { confidence: 0.2 }) });
assert.equal(d.action, 'clarify');
d = L.decide({ lead, config, state: { ...state, low_conf_turns: 1 }, pre, extraction: ex({}, { confidence: 0.2 }) });
assert.equal(d.status, 'handoff');

// ciudad con sufijo de estado: sigue en zona
d = L.decide({ lead, config, state, pre, extraction: ex({ city: 'Cedar Park, TX' }) });
assert.equal(d.action, 'ask'); assert.equal(d.field, 'owns_home');
assert.equal(L.sameZone('Austin', 'Round Rock'), false);
// sin avances 3 turnos seguidos → handoff; una pregunta sola no cuenta como avance
let st = { fields: { city: 'Austin' }, offered_slots: [], stall_turns: 0 };
d = L.decide({ lead, config, state: st, pre, extraction: ex({}, { intent: 'other' }) }); assert.equal(d.stall_turns, 1);
d = L.decide({ lead, config, state: { ...st, stall_turns: 1 }, pre, extraction: ex({}, { intent: 'question' }) }); assert.equal(d.stall_turns, 2);
// pregunta + dato nuevo sí es avance
d = L.decide({ lead, config, state: { ...st, stall_turns: 2 }, pre, extraction: ex({ owns_home: true }, { intent: 'question' }) }); assert.equal(d.stall_turns, 0);
// tres preguntas de precio seguidas sin datos → comercial
d = L.decide({ lead, config, state: { ...st, stall_turns: 2 }, pre, extraction: ex({}, { intent: 'question' }) }); assert.equal(d.reason, 'no_progress');
d = L.decide({ lead, config, state: { ...st, stall_turns: 2 }, pre, extraction: ex({}, { intent: 'answer' }) });
assert.equal(d.status, 'handoff'); assert.equal(d.reason, 'no_progress');
d = L.decide({ lead, config, state: { ...st, stall_turns: 2 }, pre, extraction: ex({ owns_home: true }) });
assert.equal(d.action, 'ask'); assert.equal(d.stall_turns, 0);
// el extractor recibe la pista de extracción del timeline y el responder tiene margen de tokens
assert.match(L.extractorRequest({ config, state, messages: [] }).tools[0].input_schema.properties.fields.properties.timeline.description, /Vague answers count/);
assert.ok(L.responderRequest({ config, decision: { action: 'ask', field: 'city' }, messages: [] }).max_tokens >= 1024);

// preOp / plan
assert.equal(L.preOp({ decision: { action: 'offer_slots' }, lead, config }).operation, 'get_free_slots');
assert.equal(L.preOp({ decision: { action: 'book', slot: offered[0] }, lead: { ...lead, source: 'eval' }, config }).operation, 'noop');
let p = L.plan({ decision: { action: 'offer_slots', status: 'qualifying' }, opResult: { ok: true, slots: offered.concat(['2026-11-13T09:00:00-06:00']) }, config });
assert.deepEqual(p.offered_slots, offered); assert.equal(p.needs_llm, true);
p = L.plan({ decision: { action: 'offer_slots', status: 'qualifying' }, opResult: { ok: true, slots: [] }, config });
assert.equal(p.status, 'handoff');
p = L.plan({ decision: { action: 'book', slot: offered[0], status: 'qualifying' }, opResult: { ok: true }, config });
assert.equal(p.status, 'booked'); assert.equal(p.action, 'confirm_booking');
p = L.plan({ decision: { action: 'opt_out_confirm', status: 'opted_out' }, opResult: { ok: true }, config });
assert.equal(p.needs_llm, false); assert.match(p.fixed_reply, /won't hear/);

// guardrail
const g = L.checkReply({ reply: 'It usually costs $12,000', decision: { status: 'qualifying' }, config });
assert.equal(g.decision.status, 'handoff'); assert.deepEqual(g.blocks, ['price_mention']);

// el lead dio su factura: repetirla no es dar un precio; cualquier otro importe sí
const g2 = L.checkReply({ reply: 'Thanks, I noted your bill of around $180.', decision: { status: 'qualifying', fields: { monthly_bill_usd: 180 } }, config });
assert.deepEqual(g2.blocks, []); assert.equal(g2.decision.status, 'qualifying');
const g3 = L.checkReply({ reply: 'With $180 a month, panels cost about $12,000.', decision: { status: 'qualifying', fields: { monthly_bill_usd: 180 } }, config });
assert.deepEqual(g3.blocks, ['price_mention']);
assert.deepEqual(L.moneyAmounts('around 12k, or $1.500,00 or 99 dollars'), ['12', '1500', '99']);

// post ops
const ops = L.postOps({ decision: { status: 'booked', fields: full, reason: 'slot_chosen', booked_slot: offered[0] }, prevStatus: 'qualifying', lead, config });
assert.deepEqual(ops.map((o) => o.operation), ['move_stage', 'add_tags', 'add_note']);
assert.deepEqual(L.postOps({ decision: { status: 'booked' }, prevStatus: 'qualifying', lead: { ...lead, source: 'eval' }, config }), []);

// requests are well formed
const er = L.extractorRequest({ config, state, messages: [{ role: 'lead', text: 'hi' }] });
assert.equal(er.tool_choice.name, 'record_lead_state');
assert.deepEqual(er.tools[0].input_schema.properties.fields.properties.owns_home.type, ['boolean', 'null']);
const rr = L.responderRequest({ config, decision: { action: 'offer_slots', offered_slots: offered }, messages: [] });
assert.match(rr.messages[0].content, /1\. Wed, Nov 11/);
assert.deepEqual(L.postOps({ decision: { status: 'qualifying' }, prevStatus: 'qualifying', lead: { ...lead, turns: 1 }, config }).map((o) => o.data.stage), ['qualifying']);
assert.deepEqual(L.postOps({ decision: { status: 'qualifying' }, prevStatus: 'qualifying', lead: { ...lead, turns: 2 }, config }), []);
console.log('core lib: all tests passed');
