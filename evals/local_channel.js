// Canal de pruebas local: la misma lógica que n8n (lib.js), sin n8n, Twilio ni CRM.
//   node evals/local_channel.js [vertical]        (necesita ANTHROPIC_API_KEY en el entorno)
// - http://localhost:5679            chat para enseñar la demo
// - /webhook/test-intake|inbound     mismo contrato que WF_test_channel, para run_evals.py
// Solo escucha en este ordenador y no guarda nada: al cerrarlo se borra todo.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const L = require('../n8n/src/core/lib');

const DIR = path.join(__dirname, '..', 'config');
const CONFIGS = Object.fromEntries(fs.readdirSync(DIR).filter((f) => f.endsWith('.json'))
  .map((f) => JSON.parse(fs.readFileSync(path.join(DIR, f), 'utf8'))).map((c) => [c.vertical, c]));
const DEFAULT = process.argv[2] || 'real_estate_owner';
const PORT = Number(process.env.PORT || 5679);
const API = (process.env.ANTHROPIC_BASE_URL || 'https://api.anthropic.com').replace(/\/$/, '');
const leads = new Map();
let spent = 0;

if (!CONFIGS[DEFAULT]) { console.error(`No existe la configuración "${DEFAULT}". Hay: ${Object.keys(CONFIGS).join(', ')}`); process.exit(1); }
if (process.env.AGENCIA) CONFIGS[DEFAULT].business.name = process.env.AGENCIA; // nombre para la demo
if (!process.env.ANTHROPIC_API_KEY) { console.error('Falta ANTHROPIC_API_KEY en el entorno.'); process.exit(1); }

async function claude(body, model) {
  const r = await fetch(`${API}/v1/messages`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-api-key': process.env.ANTHROPIC_API_KEY, 'anthropic-version': '2023-06-01' },
    body: JSON.stringify(body),
  });
  const j = await r.json();
  if (!r.ok) throw new Error(`Claude ${r.status}: ${j.error?.message || 'error'}`);
  spent += L.costUsd(model, j.usage);
  return j;
}

// Huecos ficticios: próximos días laborables a las 10:00, 12:30 y 17:00, hora local del negocio
function fakeSlots(tz = 'UTC', days = 4) {
  const out = [];
  for (let d = 1; out.length < days * 3; d++) {
    const day = new Date(Date.now() + d * 864e5);
    if ([0, 6].includes(day.getUTCDay())) continue;
    for (const [h, m] of [[10, 0], [12, 30], [17, 0]]) {
      const utc = Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate(), h, m);
      const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric' })
        .formatToParts(new Date(utc)).map((x) => [x.type, Number(x.value)]));
      out.push(new Date(utc - (Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - utc)).toISOString());
    }
  }
  return out;
}

function intake({ lead_ref, first_name, vertical, consent }) {
  const config = CONFIGS[vertical || DEFAULT];
  if (!config) throw new Error(`vertical desconocida: ${vertical}`);
  const reply = config.agent.first_message.replaceAll('{first_name}', first_name || '').replaceAll('{business_name}', config.business.name);
  leads.set(lead_ref, {
    config, seen: new Set(), messages: [{ role: 'agent', text: reply }], state: { fields: {}, offered_slots: [] }, slots: fakeSlots(config.appointment?.timezone), everOffered: [],
    lead: { id: lead_ref, status: 'contacted', consent_ts: consent ? new Date().toISOString() : null, turns: 0, source: 'eval', first_name },
  });
  return { reply, status: 'contacted' };
}

async function inbound({ lead_ref, message_id, text }) {
  const s = leads.get(lead_ref);
  if (!s) throw new Error('lead desconocido');
  const { lead, config } = s;
  const answer = (extra) => ({ reply: null, status: lead.status, offered_slot_ids: s.everOffered, booked_slot_id: null, guardrail_blocks: [], ...extra });
  if (s.seen.has(message_id)) return answer();
  s.seen.add(message_id);
  s.messages.push({ role: 'lead', text });
  lead.turns += 1;

  const pre = L.preRules({ text, lead, config });
  const extraction = pre.action === 'continue'
    ? L.parseExtraction(await claude(L.extractorRequest({ config, state: s.state, messages: s.messages }), L.MODELS.extractor)) : null;
  const first = L.decide({ lead, config, state: s.state, pre, extraction });
  const op = L.preOp({ decision: first, lead, config });
  const opResult = op.operation === 'get_free_slots' ? { ok: true, slots: s.slots } : { ok: true };
  let decision = L.plan({ decision: first, opResult, config });

  let reply = decision.fixed_reply || null;
  let blocks = [];
  if (decision.needs_llm) {
    const body = await claude(L.responderRequest({ config, decision, messages: s.messages }), L.MODELS.responder);
    const draft = (body.content || []).filter((b) => b.type === 'text').map((b) => b.text).join('').trim();
    if (!draft) throw new Error('la IA no devolvió texto');
    ({ reply, blocks, decision } = L.checkReply({ reply: draft, decision, config }));
  }
  s.state = { fields: decision.fields, offered_slots: decision.offered_slots, low_conf_turns: decision.low_conf_turns, stall_turns: decision.stall_turns };
  s.everOffered = [...new Set([...s.everOffered, ...decision.offered_slots])];
  lead.status = decision.status;
  if (reply) s.messages.push({ role: 'agent', text: reply });
  return answer({ reply, booked_slot_id: decision.booked_slot || null, guardrail_blocks: blocks, fields: decision.fields, reason: decision.reason });
}

const PAGE = `<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Demo</title>
<style>*{box-sizing:border-box}body{margin:0;font:16px/1.45 system-ui,sans-serif;background:#e9e4dc;color:#1c2421;height:100vh;display:grid;grid-template-columns:minmax(0,1fr) 320px}
main{display:flex;flex-direction:column;min-height:0}header{background:#0b5c4c;color:#fff;padding:14px 20px;font-weight:600}header small{display:block;font-weight:400;opacity:.85}
#c{flex:1;overflow:auto;padding:20px;display:flex;flex-direction:column;gap:8px}.m{max-width:72%;padding:9px 13px;border-radius:10px;white-space:pre-wrap;background:#fff;align-self:flex-start}.m.l{background:#d5f3c8;align-self:flex-end}.m.e{background:#fbd9d3}
form{display:flex;gap:8px;padding:12px;background:#f5f2ed}input{flex:1;min-width:0;font:inherit;padding:11px 14px;border:1px solid #b9b3a8;border-radius:8px}button{font:inherit;padding:11px 16px;border:0;border-radius:8px;background:#0b5c4c;color:#fff;cursor:pointer}button:disabled{opacity:.5}
aside{background:#fff;padding:20px;overflow:auto;border-left:1px solid #d6d0c5}h2{font-size:16px;margin:0 0 12px}dl{margin:0 0 20px}dt{color:#5d6662;font-size:14px}dd{margin:0 0 10px;font-weight:600;overflow-wrap:anywhere}
@media(max-width:760px){body{grid-template-columns:1fr;grid-template-rows:1fr auto}aside{max-height:34vh;border-left:0;border-top:1px solid #d6d0c5}}</style>
<main><header><span id="n"></span><small>Asistente de IA · demostración</small></header><div id="c" aria-live="polite"></div>
<form id="f"><input id="t" autocomplete="off" aria-label="Mensaje" placeholder="Escribe como si fueras el cliente"><button id="b">Enviar</button></form></main>
<aside><h2>Lo que ve la agencia</h2><dl id="d"></dl><button id="r" type="button">Empezar de nuevo</button></aside>
<script>const $=i=>document.getElementById(i),N=__LABELS__,ST={contacted:'Contactado',qualifying:'En conversación',booked:'Visita reservada',nurture:'No encaja ahora',handoff:'Lo atiende una persona',opted_out:'No quiere mensajes'};let ref;
$('n').textContent=__NAME__;
const add=(t,k)=>{const e=document.createElement('div');e.className='m '+(k||'');e.textContent=t;$('c').append(e);$('c').scrollTop=1e9};
const side=j=>{$('d').textContent='';const p=(a,b)=>{const x=document.createElement('dt'),y=document.createElement('dd');x.textContent=a;y.textContent=b;$('d').append(x,y)};p('Estado',ST[j.status]||j.status);for(const[k,v]of Object.entries(j.fields||{}))p(N[k]||k,v===true?'Sí':v===false?'No':v);if(j.booked)p('Visita',j.booked)};
const post=(u,b)=>fetch(u,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)}).then(async r=>{const j=await r.json();if(!r.ok)throw Error(j.error);return j});
async function start(){ref='web-'+crypto.randomUUID();$('c').textContent='';const j=await post('/webhook/test-intake',{lead_ref:ref,first_name:'Antonio',consent:true});add(j.reply);side(j);$('t').focus()}
$('f').onsubmit=async e=>{e.preventDefault();const t=$('t').value.trim();if(!t||$('b').disabled)return;$('t').value='';add(t,'l');$('b').disabled=true;try{const j=await post('/webhook/test-inbound',{lead_ref:ref,message_id:crypto.randomUUID(),text:t});if(j.reply)add(j.reply);side(j)}catch(x){add('No se pudo responder: '+x.message,'e')}$('b').disabled=false;$('t').focus()};
$('r').onclick=start;start()</script></html>`;
const LABELS = { property_type: 'Vivienda', zone: 'Zona', timeline: 'Plazo', reason: 'Motivo', other_agency: 'Otra agencia', has_exclusive_agency: 'Exclusiva firmada' };

http.createServer(async (req, res) => {
  const send = (code, body, type = 'application/json') => { res.writeHead(code, { 'content-type': `${type}; charset=utf-8` }); res.end(type === 'application/json' ? JSON.stringify(body) : body); };
  try {
    if (req.method === 'GET' && req.url === '/') {
      const js = (v) => JSON.stringify(v).replace(/</g, '\\u003c');
      return send(200, PAGE.replace('__LABELS__', () => js(LABELS)).replace('__NAME__', () => js(CONFIGS[DEFAULT].business.name)), 'text/html');
    }
    const fn = { '/webhook/test-intake': intake, '/webhook/test-inbound': inbound }[req.url];
    if (req.method !== 'POST' || !fn) return send(404, { error: 'no existe' });
    // Solo JSON: así otra web abierta en el navegador no puede gastar tu clave
    if (!String(req.headers['content-type']).startsWith('application/json')) return send(415, { error: 'solo JSON' });
    let raw = ''; req.setEncoding('utf8'); for await (const c of req) raw += c;
    const out = await fn(JSON.parse(raw));
    if (out.booked_slot_id) { const s = leads.get(JSON.parse(raw).lead_ref); out.booked = L.formatSlot(out.booked_slot_id, s.config); }
    send(200, out);
  } catch (e) { console.error(e.message); send(500, { error: e.message }); }
}).listen(PORT, '127.0.0.1', () => console.log(`Demo "${DEFAULT}" en http://localhost:${PORT}  (Ctrl+C para cerrar)`));
process.on('SIGINT', () => { console.log(`\nGasto del agente: ${spent.toFixed(4)} $`); process.exit(0); });
