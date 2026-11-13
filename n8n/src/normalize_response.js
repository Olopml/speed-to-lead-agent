// SW_crm_ghl · nodo "Normalize response" (Code, Run Once for Each Item)
// Convierte la respuesta de GHL en una salida estable para el resto de workflows:
// { ok, operation, status_code, latency_ms, error?, contact_id?, opportunity_id?, slots?, appointment_id? }
const req = $('Build request').item.json;
if (req.method === 'ERROR') {
  return { json: { ok: false, operation: req.operation, error: req.error, latency_ms: 0 } };
}
if (req.method === 'NOOP') {
  return { json: { ok: true, operation: req.simulate || 'noop', simulated: true, start_time: req.slot_id || null, appointment_id: req.simulate === 'book_appointment' ? 'simulated' : undefined, latency_ms: 0 } };
}
const status = $json.statusCode;
let body = $json.body;
if (typeof body === 'string') { try { body = JSON.parse(body); } catch (e) { /* texto plano */ } }

const out = { ok: status >= 200 && status < 300, operation: req.operation, status_code: status, latency_ms: Date.now() - req._t0 };

if (!out.ok) {
  const msg = body && typeof body === 'object' ? body.message : body;
  out.error = Array.isArray(msg) ? msg.join('; ') : String(msg ?? `HTTP ${status}`);
  return { json: out };
}

switch (req.operation) {
  case 'upsert_contact':
    out.contact_id = body.contact?.id;
    out.is_new = body.new;
    break;
  case 'create_opportunity':
  case 'move_stage':
    out.opportunity_id = body.opportunity?.id ?? body.id;
    break;
  case 'add_tags':
    out.tags = body.tags;
    break;
  case 'add_note':
    out.note_id = body.note?.id ?? body.id;
    break;
  case 'get_free_slots': {
    // Respuesta GHL: { "2026-11-10": { slots: [...] }, ..., traceId }
    // Ofrecemos huecos a partir de dentro de 2 h: el primero de la mañana y el primero de la tarde de cada día, máx. 6.
    const minStart = Date.now() + 2 * 3600 * 1000;
    const picked = [];
    for (const [day, v] of Object.entries(body || {})) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Array.isArray(v?.slots)) continue;
      const future = v.slots.filter((s) => new Date(s).getTime() >= minStart);
      const hour = (s) => Number(s.slice(11, 13));
      const morning = future.find((s) => hour(s) < 12);
      const afternoon = future.find((s) => hour(s) >= 13);
      for (const s of [morning, afternoon]) if (s) picked.push(s);
    }
    out.slots = picked.slice(0, 6);
    out.total_days = Object.keys(body || {}).filter((k) => /^\d{4}-\d{2}-\d{2}$/.test(k)).length;
    break;
  }
  case 'book_appointment':
    out.appointment_id = body.id ?? body.appointment?.id;
    out.start_time = body.startTime;
    break;
}
return { json: out };
