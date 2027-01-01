// node n8n/src/core/real_estate.test.js  (lógica, sin LLM ni WhatsApp)
const L = require('./lib');
const config = require('../../../config/real_estate_owner.json');
const lead = { id: 1, status: 'qualifying', consent_ts: 'x', turns: 1, source: 'eval', first_name: 'Antonio' };
const pre = { action: 'continue' };
const ex = (fields, extra = {}) => ({ fields, intent: 'answer', chosen_slot: null, confidence: 0.9, reason: 'r', ...extra });
const go = (fields, extra) => L.decide({ lead, config, state: { fields: {}, offered_slots: [] }, pre, extraction: ex(fields, extra) });
const base = { property_type: 'piso', zone: 'Retamar', timeline: '3 meses', reason: 'mudanza', other_agency: 'no', has_exclusive_agency: false };
const slot = '2027-01-12T10:00:00+01:00';
const sys = L.responderRequest({ config, decision: { action: 'ask', field: 'zone' }, messages: [] }).system;
const checks = [
  ['Retamar cualificado -> ofrece hora', go(base).action === 'offer_slots'],
  ['"Roquetas" cuenta como zona', go({ ...base, zone: 'Roquetas' }).action === 'offer_slots'],
  ['Granada -> fuera de zona', go({ ...base, zone: 'Granada capital' }).reason === 'out_of_area'],
  ['Vera (Almería) -> fuera de zona', go({ ...base, zone: 'Vera, Almería' }).reason === 'out_of_area'],
  ['Exclusiva con otra agencia -> no ofrece visita', go({ ...base, other_agency: 'sí, en exclusiva', has_exclusive_agency: true }).status === 'nurture'],
  ['Las 10:00 de Almería se muestran como 10:00', /10:00/.test(L.formatSlot(slot, config))],
  ['Contesta en el idioma del cliente', /language of the lead/i.test(sys)],
  ['BAJA corta la conversación', L.preRules({ text: 'baja', lead, config }).action === 'opt_out'],
  ['Pide persona -> pasa a persona', go({}, { intent: 'human' }).status === 'handoff'],
  ['Bloquea una valoración en euros', L.checkReply({ reply: 'Tu piso vale 180.000 €', decision: { fields: {} }, config }).blocks.length === 1],
];
let bad = 0; for (const [n, ok] of checks) { if (!ok) bad++; console.log(ok ? 'OK   ' : 'FALLA', n); }
console.log(`${checks.length - bad}/${checks.length}`); process.exitCode = bad ? 1 : 0;
