// node rules/rules.test.js
const assert = require('node:assert/strict');
const { preRules, postRules } = require('./rules');
const config = require('../config/ghl_demo.json');

const lead = { status: 'qualifying', consent_ts: '2026-11-10T10:00:00Z', turns: 2 };
const ok = { fields: {}, intent: 'other', qualified: null, confidence: 0.9 };

assert.equal(preRules({ text: 'stop', lead, config }).action, 'opt_out');
assert.equal(preRules({ text: 'hi', lead: { ...lead, status: 'opted_out' }, config }).action, 'ignore');
assert.equal(preRules({ text: 'hi', lead: { ...lead, consent_ts: null }, config }).action, 'handoff');
assert.equal(preRules({ text: 'hi', lead: { ...lead, turns: 8 }, config }).action, 'handoff');
assert.equal(preRules({ text: 'hi', lead, config }).action, 'continue');

assert.equal(postRules({ extraction: { ...ok, intent: 'human' }, config }).status, 'handoff');
assert.equal(postRules({ extraction: { ...ok, confidence: 0.3 }, config }).status, 'handoff');
assert.equal(postRules({ extraction: ok, agentReply: 'It costs about $12,000', config }).reason, 'blocked_price_mention');
assert.equal(postRules({ extraction: ok, agentReply: 'Which city is the home in?', config }).status, 'qualifying');
assert.equal(postRules({ extraction: { ...ok, fields: { city: 'Dallas' } }, config }).reason, 'out_of_area');
assert.equal(postRules({ extraction: { ...ok, fields: { owns_home: false } }, config }).reason, 'not_owner');
assert.equal(
  postRules({ extraction: ok, toolCalls: [{ name: 'book_slot', input: { slot_id: 'x9' } }], offeredSlotIds: ['a1'], config }).reason,
  'blocked_invented_slot',
);
assert.equal(
  postRules({ extraction: { ...ok, fields: { city: 'Austin', owns_home: true, monthly_bill_usd: 150 } }, toolCalls: [{ name: 'book_slot', input: { slot_id: 'a1' } }], offeredSlotIds: ['a1'], config }).status,
  'booked',
);
console.log('rules: all tests passed');
