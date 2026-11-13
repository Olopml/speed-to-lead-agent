// SW_crm_ghl · nodo "Build request" (Code, Run Once for Each Item)
// Entrada: { operation, config, contact_id?, opportunity_id?, data? }
// Salida:  { method, url, version, body?, qs?, operation, _t0 }
const BASE = ($json.config?.crm?.api_base) || 'https://services.leadconnectorhq.com';
// Versiones probadas en la sandbox (nov 2026). Si GHL las retira, cambia aquí a 'v3'.
const V_CRM = '2021-07-28';
const V_CAL = '2021-04-15';

const { operation, config = {}, contact_id, opportunity_id, data = {} } = $json;
if (!operation) throw new Error('SW_crm_ghl no se ejecuta solo: recibe { operation, config, ... } de otro workflow. Lánzalo desde "TEST SW_crm_ghl" o desde el agente.');
const crm = config.crm || {};
const appt = config.appointment || {};
const need = (v, name) => {
  if (v === undefined || v === null || v === '') throw new Error(`SW_crm_ghl: falta ${name} para "${operation}"`);
  return v;
};
const stageId = (key) => need((crm.stages || {})[key], `config.crm.stages.${key}`);

if (operation === 'noop') {
  // Sin llamada a GHL (p. ej. leads de evals): se devuelve ok, opcionalmente simulando una reserva
  return { json: { method: 'NOOP', operation: 'noop', simulate: data.simulate || null, slot_id: data.slot_id || null, qs: {}, body: {}, _t0: Date.now() } };
}
let req;
try {
switch (operation) {
  case 'upsert_contact':
    req = {
      method: 'POST', url: `${BASE}/contacts/upsert`, version: V_CRM,
      body: {
        locationId: need(crm.location_id, 'config.crm.location_id'),
        firstName: data.first_name ?? null,
        lastName: data.last_name ?? null,
        email: data.email ?? null,
        phone: data.phone ?? null,
        source: data.source || 'ai-speed-to-lead',
      },
    };
    break;
  case 'create_opportunity':
    req = {
      method: 'POST', url: `${BASE}/opportunities/`, version: V_CRM,
      body: {
        pipelineId: need(crm.pipeline_id, 'config.crm.pipeline_id'),
        locationId: need(crm.location_id, 'config.crm.location_id'),
        name: data.name || 'AI lead',
        status: 'open',
        contactId: need(contact_id, 'contact_id'),
        pipelineStageId: stageId(data.stage || 'contacted'),
      },
    };
    break;
  case 'move_stage':
    req = {
      method: 'PUT', url: `${BASE}/opportunities/${need(opportunity_id, 'opportunity_id')}`, version: V_CRM,
      body: { pipelineStageId: stageId(need(data.stage, 'data.stage')), status: data.status || 'open' },
    };
    break;
  case 'add_tags':
    req = {
      method: 'POST', url: `${BASE}/contacts/${need(contact_id, 'contact_id')}/tags`, version: V_CRM,
      body: { tags: need(data.tags, 'data.tags') },
    };
    break;
  case 'add_note':
    req = {
      method: 'POST', url: `${BASE}/contacts/${need(contact_id, 'contact_id')}/notes`, version: V_CRM,
      body: { body: need(data.body, 'data.body') },
    };
    break;
  case 'get_free_slots': {
    const start = Date.now();
    const days = data.days ?? 7;
    req = {
      method: 'GET',
      url: `${BASE}/calendars/${need(appt.ghl_calendar_id, 'config.appointment.ghl_calendar_id')}/free-slots`,
      version: V_CAL,
      qs: { startDate: start, endDate: start + days * 86400000, timezone: appt.timezone || 'America/Chicago' },
    };
    break;
  }
  case 'book_appointment': {
    const startTime = need(data.slot_id, 'data.slot_id');
    const endTime = new Date(new Date(startTime).getTime() + (appt.duration_min || 45) * 60000).toISOString();
    req = {
      method: 'POST', url: `${BASE}/calendars/events/appointments`, version: V_CAL,
      body: {
        calendarId: need(appt.ghl_calendar_id, 'config.appointment.ghl_calendar_id'),
        locationId: need(crm.location_id, 'config.crm.location_id'),
        contactId: need(contact_id, 'contact_id'),
        startTime,
        endTime,
        title: `${appt.type || 'Appointment'} - ${data.contact_name || 'AI lead'}`,
        appointmentStatus: 'confirmed',
      },
    };
    break;
  }
  default:
    throw new Error(`SW_crm_ghl: operación desconocida "${operation}"`);
}
} catch (e) {
  // Falta un dato o la operación no existe: no rompemos la ejecución, devolvemos ok=false al que llama
  return { json: { method: 'ERROR', operation, error: e.message, qs: {}, body: {}, _t0: Date.now() } };
}
return { json: { ...req, qs: req.qs || {}, body: req.body || {}, operation, _t0: Date.now() } };
