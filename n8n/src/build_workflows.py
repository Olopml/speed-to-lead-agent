"""Genera los JSON importables de n8n a partir del código en n8n/src/.

    python3 n8n/src/build_workflows.py
    → n8n/SW_crm_ghl.json, n8n/SW_intake.json, n8n/SW_core.json,
      n8n/TEST_SW_crm_ghl.json, n8n/TEST_conversation.json, n8n/WF_chat_test.json

Tras importar en n8n: elegir credenciales en los nodos que las piden y, en cada nodo
"Execute Workflow", seleccionar el subworkflow correcto en el desplegable.
"""
import json
from pathlib import Path

SRC = Path(__file__).parent
OUT = SRC.parent
ROOT = OUT.parent
CRED_GHL = {"httpHeaderAuth": {"id": "ghl-sandbox", "name": "GHL sandbox"}}
CRED_LLM = {"httpHeaderAuth": {"id": "anthropic-header", "name": "Anthropic API (header)"}}
CRED_PG = {"postgres": {"id": "leads-app", "name": "leads_app"}}
CRED_TWILIO = {"httpBasicAuth": {"id": "twilio", "name": "Twilio"}}
CRED_EVAL = {"httpHeaderAuth": {"id": "eval-token", "name": "Eval webhook token"}}
LIB = (SRC / "core" / "lib.js").read_text().split("if (typeof module !== 'undefined')")[0]
TRIGGER = "When called by another workflow"


# ----------------------------------------------------------------------------- helpers
def code(name, js, pos, each=True):
    params = {"jsCode": js}
    if each:
        params["mode"] = "runOnceForEachItem"
    return {"parameters": params, "name": name, "type": "n8n-nodes-base.code", "typeVersion": 2, "position": pos}


def lib_code(name, glue, pos, each=True):
    return code(name, "// --- lib (n8n/src/core/lib.js) ---\n" + LIB + "\n// --- nodo ---\n" + glue, pos, each)


def trigger(pos=(0, 0)):
    return {"parameters": {"inputSource": "passthrough"}, "name": TRIGGER,
            "type": "n8n-nodes-base.executeWorkflowTrigger", "typeVersion": 1.1, "position": list(pos)}


def pg(name, query, param_expr, pos):
    return {"parameters": {"operation": "executeQuery", "query": query,
                           "options": {"queryReplacement": param_expr}},
            "name": name, "type": "n8n-nodes-base.postgres", "typeVersion": 2.8, "position": pos, "credentials": CRED_PG}


def if_node(name, left, pos, op=None):
    op = op or {"type": "boolean", "operation": "true", "singleValue": True}
    return {"parameters": {"conditions": {
        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
        "conditions": [{"id": name.lower().replace(" ", "-"), "leftValue": left, "rightValue": "", "operator": op}],
        "combinator": "and"}, "options": {}},
        "name": name, "type": "n8n-nodes-base.if", "typeVersion": 2.2, "position": pos}


def call(name, target, pos, wf_ids):
    return {"parameters": {"workflowId": {"__rl": True, "mode": "list", "value": wf_ids.get(target, ""),
                                          "cachedResultName": target}, "options": {}},
            "name": name, "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.2, "position": pos}


def http_ghl(name, pos, read):
    """Nodo HTTP hacia GHL. Los interruptores sendQuery/sendBody deben ser booleanos fijos:
    con una expresión n8n oculta sus campos y no envía nada."""
    params = {"method": "GET" if read else "={{ $json.method }}", "url": "={{ $json.url }}",
              "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
              "sendHeaders": True, "headerParameters": {"parameters": [
                  {"name": "Version", "value": "={{ $json.version }}"}, {"name": "Accept", "value": "application/json"}]},
              "options": {"response": {"response": {"fullResponse": True, "neverError": True}}}}
    if read:
        params.update({"sendQuery": True, "specifyQuery": "json", "jsonQuery": "={{ JSON.stringify($json.qs) }}"})
    else:
        params.update({"sendBody": True, "contentType": "json", "specifyBody": "json",
                       "jsonBody": "={{ JSON.stringify($json.body) }}"})
    return {"parameters": params, "name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
            "position": pos, "credentials": CRED_GHL, "retryOnFail": True, "maxTries": 3, "waitBetweenTries": 1500}


def http_llm(name, body_expr, pos):
    return {"parameters": {"method": "POST", "url": "={{ $json.llm_base }}/v1/messages",
                           "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                           "sendHeaders": True, "headerParameters": {"parameters": [
                               {"name": "anthropic-version", "value": "2023-06-01"}]},
                           "sendBody": True, "contentType": "json", "specifyBody": "json", "jsonBody": body_expr,
                           "options": {"timeout": 60000, "response": {"response": {"fullResponse": True, "neverError": True}}}},
            "name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos,
            "credentials": CRED_LLM, "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 2000}


def chain(*names, conns=None):
    conns = conns if conns is not None else {}
    for a, b in zip(names, names[1:]):
        conns.setdefault(a, {"main": [[]]})["main"][0].append({"node": b, "type": "main", "index": 0})
    return conns


def branch(conns, if_name, true_to, false_to):
    conns[if_name] = {"main": [[{"node": true_to, "type": "main", "index": 0}],
                               [{"node": false_to, "type": "main", "index": 0}]]}


def wf(name, nodes, conns):
    return {"name": name, "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}, "pinData": {}}


# ----------------------------------------------------------------------------- SW_crm_ghl
def sw_crm_ghl():
    nodes = [trigger(), code("Build request", (SRC / "build_request.js").read_text(), [220, 0]),
             if_node("No API call?", "={{ $json.method === 'NOOP' || $json.method === 'ERROR' }}", [440, 0]),
             if_node("Is GET?", "={{ $json.method === 'GET' }}", [660, 100]),
             http_ghl("GHL API (GET)", [880, 0], read=True), http_ghl("GHL API (write)", [880, 200], read=False),
             code("Normalize response", (SRC / "normalize_response.js").read_text(), [1100, 0])]
    c = chain(TRIGGER, "Build request", "No API call?")
    branch(c, "No API call?", "Normalize response", "Is GET?")
    branch(c, "Is GET?", "GHL API (GET)", "GHL API (write)")
    chain("GHL API (GET)", "Normalize response", conns=c)
    chain("GHL API (write)", "Normalize response", conns=c)
    return wf("SW_crm_ghl", nodes, c)


# ----------------------------------------------------------------------------- SW_intake
def sw_intake(ids):
    route = """const r = $json.r;
const inp = $('When called by another workflow').item.json;
const lead = r.lead;
const skipCrm = r.existing || lead.source === 'eval';
return { json: {
  operation: skipCrm ? 'noop' : 'upsert_contact', config: r.config,
  data: { first_name: inp.first_name, last_name: inp.last_name, phone: inp.phone, email: inp.email },
  _existing: r.existing, _lead: lead, _config: r.config, _t0: Date.now(),
} };"""
    opp = """const r = $('Route').item.json;
const contactId = $json.contact_id || null;
const doIt = !r._existing && r._lead.source !== 'eval' && contactId;
return { json: {
  operation: doIt ? 'create_opportunity' : 'noop', config: r._config, contact_id: contactId,
  data: { name: `${r._lead.first_name || 'Lead'} - ${r._config.business?.name || ''}`.trim(), stage: 'contacted' },
  _contact_ok: $json.ok, _contact_error: $json.error || null,
} };"""
    first = """const r = $('Route').item.json;
const o = $('Opportunity op').item.json;
const cfg = r._config;
const reply = r._existing ? null : (cfg.agent?.first_message || 'Hi {first_name}!')
  .replaceAll('{first_name}', r._lead.first_name || 'there')
  .replaceAll('{business_name}', cfg.business?.name || '');
return { json: {
  skip: r._existing,
  payload: { lead_id: r._lead.id, crm_contact_id: o.contact_id, crm_opportunity_id: $json.opportunity_id || null,
             reply, latency_ms: Date.now() - r._t0,
             payload: { crm_contact_error: o._contact_error, crm_opportunity_error: $json.ok === false ? $json.error : null } },
} };"""
    out = """const r = $('Route').item.json;
const f = $('First message').item.json;
return { json: {
  lead_id: r._lead.id, existing: r._existing, reply: f.payload.reply,
  status: r._existing ? r._lead.status : 'qualifying',
  crm_contact_id: f.payload.crm_contact_id || r._lead.crm_contact_id || null,
  crm_opportunity_id: f.payload.crm_opportunity_id || r._lead.crm_opportunity_id || null,
} };"""
    nodes = [trigger(),
             pg("Begin intake", "select intake_begin($1::jsonb) as r", "={{ JSON.stringify($json) }}", [220, 0]),
             code("Route", route, [440, 0]),
             call("CRM contact", "SW_crm_ghl", [660, 0], ids),
             code("Opportunity op", opp, [880, 0]),
             call("CRM opportunity", "SW_crm_ghl", [1100, 0], ids),
             code("First message", first, [1320, 0]),
             pg("Commit intake", "select case when $2::boolean then null else intake_commit($1::jsonb) end as r",
                "={{ JSON.stringify($json.payload) }}, {{ $json.skip }}", [1540, 0]),
             code("Output", out, [1760, 0])]
    c = chain(TRIGGER, "Begin intake", "Route", "CRM contact", "Opportunity op", "CRM opportunity", "First message",
              "Commit intake", "Output")
    return wf("SW_intake", nodes, c)


# ----------------------------------------------------------------------------- SW_core
def sw_core(ids):
    prepare = """const r = $json.r;
const input = $('When called by another workflow').item.json;
if (!r || r.error || r.duplicate) {
  return { json: { skip: true, out: { lead_id: r?.lead?.id ?? null, reply: null, status: r?.lead?.status ?? null,
    action: 'none', reason: r?.error || (r?.duplicate ? 'duplicate_message' : 'begin_failed'), duplicate: !!r?.duplicate,
    offered_slot_ids: [], booked_slot_id: null, guardrail_blocks: [] } } };
}
const { lead, config, state, messages } = r;
const pre = preRules({ text: input.text, lead, config });
return { json: {
  skip: false, t0: Date.now(), lead, config, state: state || {}, messages, pre,
  extractor_request: extractorRequest({ config, state: state || {}, messages }),
  llm_base: config.llm?.api_base || 'https://api.anthropic.com',
} };"""
    decide_js = """const t = $('Prepare turn').item.json;
const res = $json;
const ok = res.statusCode >= 200 && res.statusCode < 300;
const extraction = ok ? parseExtraction(res.body) : null;
const decision = decide({ lead: t.lead, config: t.config, state: t.state, pre: t.pre, extraction });
const usage = res.body?.usage;
const events = [{ type: 'extract', model: MODELS.extractor.id, input_tokens: usage?.input_tokens, output_tokens: usage?.output_tokens,
  cost_usd: costUsd(MODELS.extractor, usage), payload: { ok, status: res.statusCode, extraction,
  error: ok ? null : JSON.stringify(res.body ?? null).slice(0, 300) } }];
return { json: { ...preOp({ decision, lead: t.lead, config: t.config }), _decision: decision, _events: events } };"""
    plan_js = """const d = $('Decide').item.json;
const t = $('Prepare turn').item.json;
const p = plan({ decision: d._decision, opResult: $json, config: t.config });
const events = d._events.concat($json.operation === 'noop' ? [] : [{ type: $json.ok ? 'crm' : 'error', latency_ms: $json.latency_ms,
  payload: { operation: $json.operation, error: $json.error || null } }]);
return { json: { plan: p, events, needs_llm: p.needs_llm, llm_base: t.llm_base,
  responder_request: p.needs_llm ? responderRequest({ config: t.config, decision: p, messages: t.messages }) : null } };"""
    check = """const pr = $('Plan reply').item.json;
const t = $('Prepare turn').item.json;
const events = [...pr.events];
let reply = pr.plan.fixed_reply ?? null;
let decision = pr.plan;
if (pr.needs_llm) {
  const ok = $json.statusCode >= 200 && $json.statusCode < 300;
  const text = ok ? ($json.body?.content || []).filter((c) => c.type === 'text').map((c) => c.text).join('').trim() : '';
  const usage = $json.body?.usage;
  events.push({ type: 'agent_reply', model: MODELS.responder.id, input_tokens: usage?.input_tokens, output_tokens: usage?.output_tokens,
    cost_usd: costUsd(MODELS.responder, usage), payload: { ok, status: $json.statusCode } });
  reply = text || null;
  if (!text) {
    decision = { ...decision, status: 'handoff', action: 'handoff', reason: 'responder_failed' };
    reply = t.config.language === 'es' ? 'Gracias. Una persona del equipo te contactará muy pronto.' : 'Thanks! A member of our team will follow up with you very soon.';
  }
}
const chk = checkReply({ reply, decision, config: t.config });
if (chk.blocks.length) events.push({ type: 'guardrail_block', payload: { blocks: chk.blocks, blocked_reply: reply } });
const ops = postOps({ decision: chk.decision, prevStatus: t.lead.status, lead: t.lead, config: t.config });
return { json: { reply: chk.reply, decision: chk.decision, blocks: chk.blocks, events, ops } };"""
    post_items = """const c = $('Check reply').first().json;
const t = $('Prepare turn').first().json;
const ops = c.ops.length ? c.ops : [{ operation: 'noop', config: t.config }];
return ops.map((o) => ({ json: o }));"""
    commit = """const c = $('Check reply').first().json;
const t = $('Prepare turn').first().json;
const d = c.decision;
const crm = $input.all().map((i) => i.json).filter((r) => r.operation !== 'noop');
const events = c.events.concat(crm.map((r) => ({ type: r.ok ? 'crm' : 'error', latency_ms: r.latency_ms,
  payload: { operation: r.operation, error: r.error || null } })));
events.push({ type: 'agent_turn', latency_ms: Date.now() - t.t0, payload: { action: d.action, reason: d.reason } });
const fit = d.status === 'booked' ? 'qualified' : d.status === 'nurture' ? 'not_qualified' : 'unknown';
return [{ json: { payload: { lead_id: t.lead.id, reply: c.reply, status: d.status, events, state: {
  fields: d.fields, missing: d.missing, fit, confidence: d.confidence, intent: d.intent, reason: d.reason,
  offered_slots: d.offered_slots || [], booked_slot: d.booked_slot || null, low_conf_turns: d.low_conf_turns, stall_turns: d.stall_turns } } } }];"""
    output = """const c = $('Check reply').first().json;
const t = $('Prepare turn').first().json;
const d = c.decision;
return [{ json: { lead_id: t.lead.id, reply: c.reply, status: d.status, action: d.action, reason: d.reason,
  offered_slot_ids: d.offered_slots || [], booked_slot_id: d.booked_slot || null, guardrail_blocks: c.blocks, duplicate: false } }];"""
    nodes = [trigger(),
             pg("Begin turn", "select core_begin($1::jsonb) as r",
                "={{ JSON.stringify({ lead_id: $json.lead_id ?? null, external_ref: $json.external_ref ?? null, message_id: $json.message_id, text: $json.text }) }}",
                [220, 0]),
             lib_code("Prepare turn", prepare, [440, 0]),
             if_node("Skip?", "={{ $json.skip }}", [660, 0]),
             code("Skip output", "return { json: $json.out };", [880, -160]),
             http_llm("Extractor (Haiku)", "={{ JSON.stringify($json.extractor_request) }}", [880, 0]),
             lib_code("Decide", decide_js, [1100, 0]),
             call("CRM pre-op", "SW_crm_ghl", [1320, 0], ids),
             lib_code("Plan reply", plan_js, [1540, 0]),
             if_node("LLM reply?", "={{ $json.needs_llm }}", [1760, 0]),
             http_llm("Responder (Sonnet)", "={{ JSON.stringify($json.responder_request) }}", [1980, -100]),
             lib_code("Check reply", check, [2200, 0]),
             code("CRM post-ops", post_items, [2420, 0], each=False),
             call("CRM sync", "SW_crm_ghl", [2640, 0], ids),
             code("Commit payload", commit, [2860, 0], each=False),
             pg("Commit turn", "select core_commit($1::jsonb) as r", "={{ JSON.stringify($json.payload) }}", [3080, 0]),
             code("Output", output, [3300, 0], each=False)]
    c = chain(TRIGGER, "Begin turn", "Prepare turn", "Skip?")
    branch(c, "Skip?", "Skip output", "Extractor (Haiku)")
    chain("Extractor (Haiku)", "Decide", "CRM pre-op", "Plan reply", "LLM reply?", conns=c)
    branch(c, "LLM reply?", "Responder (Sonnet)", "Check reply")
    chain("Responder (Sonnet)", "Check reply", "CRM post-ops", "CRM sync", "Commit payload", "Commit turn", "Output", conns=c)
    return wf("SW_core", nodes, c)


# ----------------------------------------------------------------------------- tests
def settings_node(extra_js=""):
    js = ("// IDs de los subworkflows: están en su URL, después de /workflow/\n"
          "const ids = { SW_crm_ghl: 'PEGA_ID_SW_crm_ghl', SW_intake: 'PEGA_ID_SW_intake', SW_core: 'PEGA_ID_SW_core' };\n"
          + extra_js + "return [{ json: { ids, run: Date.now().toString(36) } }];")
    return code("Settings", js, [200, 0], each=False)


def exec_by_id(name, target, pos):
    return {"parameters": {"workflowId": {"__rl": True, "mode": "id", "value": f"={{{{ $('Settings').first().json.ids.{target} }}}}"},
                           "options": {}},
            "name": name, "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.2, "position": pos}


def test_crm():
    cfg = json.loads((ROOT / "config" / "ghl_demo.json").read_text())
    extra = (f"const config = {json.dumps({'crm': cfg['crm'], 'appointment': cfg['appointment']}, indent=2)};\n"
             "const test_lead = { first_name: 'Test', last_name: 'Lead', phone: '+15125550123', email: 'test.lead@example.com' };\n")
    S = "$('Settings').first().json"
    C1 = "$('Call 1 upsert_contact').first().json.contact_id"
    steps = [
        ("1 upsert_contact", f"{{ operation: 'upsert_contact', config: {S}.config, data: {S}.test_lead }}"),
        ("2 create_opportunity", f"{{ operation: 'create_opportunity', config: {S}.config, contact_id: {C1}, data: {{ name: 'Test Lead - solar', stage: 'contacted' }} }}"),
        ("3 add_tags", f"{{ operation: 'add_tags', config: {S}.config, contact_id: {C1}, data: {{ tags: ['ai-qualified', 'test'] }} }}"),
        ("4 add_note", f"{{ operation: 'add_note', config: {S}.config, contact_id: {C1}, data: {{ body: '- Test note from SW_crm_ghl' }} }}"),
        ("5 get_free_slots", f"{{ operation: 'get_free_slots', config: {S}.config }}"),
        ("6 book_appointment", f"{{ operation: 'book_appointment', config: {S}.config, contact_id: {C1}, data: {{ slot_id: ($('Call 5 get_free_slots').first().json.slots || [])[0], contact_name: 'Test Lead' }} }}"),
        ("7 move_stage", f"{{ operation: 'move_stage', config: {S}.config, opportunity_id: $('Call 2 create_opportunity').first().json.opportunity_id, data: {{ stage: 'booked' }} }}"),
    ]
    nodes = [{"parameters": {}, "name": "Run test", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1, "position": [0, 0]},
             settings_node(extra.replace("const config", "const config").replace("\n", "\n") + "Object.assign(globalThis, {});\n")]
    # Settings devuelve también config y test_lead
    nodes[1]["parameters"]["jsCode"] = nodes[1]["parameters"]["jsCode"].replace(
        "return [{ json: { ids, run: Date.now().toString(36) } }];", "return [{ json: { ids, config, test_lead } }];")
    c = chain("Run test", "Settings")
    prev, x = "Settings", 400
    for label, obj in steps:
        nodes.append(code(f"Prep {label}", f"return [{{ json: {obj} }}];", [x, 0], each=False))
        nodes.append(exec_by_id(f"Call {label}", "SW_crm_ghl", [x, 200]))
        chain(prev, f"Prep {label}", f"Call {label}", conns=c)
        prev, x = f"Call {label}", x + 220
    summary = ("const names = " + json.dumps([f"Call {l}" for l, _ in steps]) + ";\n"
               "return names.map(n => { const j = $(n).first().json; return { json: { step: n.replace('Call ', ''), ok: j.ok, status: j.status_code, ms: j.latency_ms, error: j.error || null } }; });")
    nodes.append(code("Summary", summary, [x, 0], each=False))
    chain(prev, "Summary", conns=c)
    return wf("TEST SW_crm_ghl", nodes, c)


def test_conversation():
    """Conversación guionizada completa: intake + 5 turnos. Por defecto usa el CRM real (source manual_test)."""
    turns = ["Hi! It's in Austin", "Yes, I own the house", "Around 180 dollars a month", "This month if possible", "2"]
    extra = ("const lead = { vertical: 'ghl_demo', first_name: 'Jordan', last_name: 'Test', phone: '+15125550199',\n"
             "  email: 'jordan.test@example.com', source: 'manual_test', channel: 'test', consent: true };\n"
             f"const turns = {json.dumps(turns)};\n")
    nodes = [{"parameters": {}, "name": "Run test", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1, "position": [0, 0]},
             settings_node(extra)]
    nodes[1]["parameters"]["jsCode"] = nodes[1]["parameters"]["jsCode"].replace(
        "return [{ json: { ids, run: Date.now().toString(36) } }];",
        "const run = Date.now().toString(36);\nreturn [{ json: { ids, run, lead: { ...lead, external_ref: 'test:' + run }, turns } }];")
    S = "$('Settings').first().json"
    nodes.append(code("Prep intake", f"return [{{ json: {S}.lead }}];", [400, 0], each=False))
    nodes.append(exec_by_id("Intake", "SW_intake", [400, 200]))
    c = chain("Run test", "Settings", "Prep intake", "Intake")
    prev, x = "Intake", 620
    for i, _ in enumerate(turns, start=1):
        prep = f"Prep turn {i}"
        nodes.append(code(prep, f"return [{{ json: {{ lead_id: $('Intake').first().json.lead_id, message_id: {S}.run + '-{i}', text: {S}.turns[{i - 1}] }} }}];", [x, 0], each=False))
        nodes.append(exec_by_id(f"Turn {i}", "SW_core", [x, 200]))
        chain(prev, prep, f"Turn {i}", conns=c)
        prev, x = f"Turn {i}", x + 220
    transcript = (f"const S = {S};\nconst rows = [{{ json: {{ who: 'AGENT', text: $('Intake').first().json.reply, status: 'qualifying' }} }}];\n"
                  "S.turns.forEach((t, i) => { const o = $(`Turn ${i + 1}`).first().json;\n"
                  "  rows.push({ json: { who: 'LEAD', text: t } });\n"
                  "  rows.push({ json: { who: 'AGENT', text: o.reply, status: o.status, action: o.action, reason: o.reason, booked: o.booked_slot_id } }); });\n"
                  "return rows;")
    nodes.append(code("Transcript", transcript, [x, 0], each=False))
    chain(prev, "Transcript", conns=c)
    return wf("TEST conversation", nodes, c)


def chat_test(ids):
    session = """const s = $json.sessionId || 'default';
const n = [...s].reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) % 10000, 7);
return { json: { vertical: 'ghl_demo', first_name: 'Chat', last_name: 'Tester', phone: '+1512555' + String(n).padStart(4, '0'),
  email: `chat-${n}@example.com`, source: 'chat_test', channel: 'test', consent: true, external_ref: 'chat:' + s } };"""
    core_in = """const chat = $('When chat message received').item.json;
return { json: { lead_id: $json.lead_id, message_id: 'chat-' + $execution.id, text: chat.chatInput } };"""
    nodes = [{"parameters": {"public": False, "options": {"responseMode": "lastNode"}}, "name": "When chat message received",
              "type": "@n8n/n8n-nodes-langchain.chatTrigger", "typeVersion": 1.5, "position": [0, 0], "webhookId": "speed-to-lead-chat"},
             code("Session to lead", session, [220, 0]),
             call("Intake", "SW_intake", [440, 0], ids),
             if_node("Existing lead?", "={{ $json.existing }}", [660, 0]),
             code("Core input", core_in, [880, -100]),
             call("Agent turn", "SW_core", [1100, -100], ids),
             code("Chat reply", "return { json: { output: $json.reply ?? `(sin respuesta: ${$json.reason})` } };", [1320, -100]),
             code("First reply", "return { json: { output: $json.reply } };", [880, 100])]
    c = chain("When chat message received", "Session to lead", "Intake", "Existing lead?")
    branch(c, "Existing lead?", "Core input", "First reply")
    chain("Core input", "Agent turn", "Chat reply", conns=c)
    return wf("WF_chat_test", nodes, c)


# ----------------------------------------------------------------------------- canales
def webhook(name, path, pos, mode="onReceived", options=None, auth=None):
    params = {"httpMethod": "POST", "path": path, "responseMode": mode, "options": options or {}}
    node = {"parameters": params, "name": name, "type": "n8n-nodes-base.webhook", "typeVersion": 2.2,
            "position": pos, "webhookId": path}
    if auth:
        params["authentication"] = "headerAuth"
        node["credentials"] = auth
    return node


def sw_channel_send():
    """Envía un texto a un lead por su canal. Entrada: { lead_id, text }. Lee teléfono, canal y config de la BD.
    Canal 'test' (evals) o texto vacío → no envía nada."""
    load = """select coalesce((select jsonb_build_object('lead', jsonb_build_object('id', l.id, 'phone', l.phone_e164, 'channel', l.channel,
  'status', l.status), 'config', c.config) from leads l join vertical_config c on c.vertical = l.vertical where l.id = $1::bigint),
  '{}'::jsonb) as r"""
    build = """const inp = $('When called by another workflow').item.json;
const { lead, config = {} } = $json.r || {};
const tw = config.twilio || {};
const text = inp.text;
const base = { lead_id: inp.lead_id ?? null, _t0: Date.now() };
if (!lead) return { json: { ...base, method: 'ERROR', error: 'lead_not_found' } };
if (lead.channel !== 'whatsapp' || !text) return { json: { ...base, method: 'NOOP' } };
if (!lead.phone) return { json: { ...base, method: 'ERROR', error: 'lead sin teléfono' } };
if (!tw.account_sid || !tw.from) return { json: { ...base, method: 'ERROR', error: 'config.twilio.account_sid / from no configurados' } };
return { json: { ...base, method: 'POST',
  url: `${tw.api_base || 'https://api.twilio.com'}/2010-04-01/Accounts/${tw.account_sid}/Messages.json`,
  form: { From: tw.from, To: 'whatsapp:' + lead.phone, Body: text } } };"""
    normalize = """const req = $('Build message').item.json;
if (req.method !== 'POST') {
  return { json: { lead_id: req.lead_id, ok: req.method === 'NOOP', skipped: true, sid: null, error: req.error || null, latency_ms: 0 } };
}
const ok = $json.statusCode >= 200 && $json.statusCode < 300;
let body = $json.body;
if (typeof body === 'string') { try { body = JSON.parse(body); } catch (e) { body = { message: body }; } }
return { json: { lead_id: req.lead_id, ok, skipped: false, sid: body?.sid || null, status_code: $json.statusCode,
  error: ok ? null : `${body?.code || ''} ${body?.message || 'HTTP ' + $json.statusCode}`.trim(), latency_ms: Date.now() - req._t0 } };"""
    twilio = {"parameters": {"method": "POST", "url": "={{ $json.url }}", "authentication": "genericCredentialType",
                             "genericAuthType": "httpBasicAuth", "sendBody": True, "contentType": "form-urlencoded",
                             "bodyParameters": {"parameters": [
                                 {"name": "From", "value": "={{ $json.form.From }}"},
                                 {"name": "To", "value": "={{ $json.form.To }}"},
                                 {"name": "Body", "value": "={{ $json.form.Body }}"}]},
                             "options": {"response": {"response": {"fullResponse": True, "neverError": True}}}},
              "name": "Twilio API", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": [880, -100],
              "credentials": CRED_TWILIO}
    log = pg("Log", "select case when $1::jsonb->>'lead_id' is null then null else log_event($1::jsonb) end as r",
             "={{ JSON.stringify({ lead_id: $json.lead_id, type: $json.skipped ? ($json.ok ? 'message_skipped' : 'error') : ($json.ok ? 'message_sent' : 'error'), latency_ms: $json.latency_ms, payload: { step: 'channel_send', sid: $json.sid, error: $json.error } }) }}",
             [1320, 0])
    nodes = [trigger(), pg("Load lead", load, "={{ $json.lead_id }}", [220, 0]),
             code("Build message", build, [440, 0]), if_node("Send?", "={{ $json.method === 'POST' }}", [660, 0]),
             twilio, code("Normalize", normalize, [1100, 0]), log,
             code("Output", "return { json: $('Normalize').item.json };", [1540, 0])]
    c = chain(TRIGGER, "Load lead", "Build message", "Send?")
    branch(c, "Send?", "Twilio API", "Normalize")
    chain("Twilio API", "Normalize", "Log", "Output", conns=c)
    return wf("SW_channel_send", nodes, c)


def wf_intake(ids):
    mp = """const b = $json.body || {};
const q = $json.query || {};
const c = b.contact || {};
const contactId = b.contact_id || b.contactId || c.id || b.id || null;
const full = b.full_name || b.name || '';
const phone = String(b.phone || c.phone || '').replace(/[^\\d+]/g, '') || null;
return { json: {
  vertical: q.vertical || 'ghl_demo', source: 'ghl_form', channel: 'whatsapp', consent: true,
  first_name: b.first_name || b.firstName || c.firstName || full.split(' ')[0] || null,
  last_name: b.last_name || b.lastName || c.lastName || null,
  email: b.email || c.email || null, phone,
  external_ref: 'ghl:' + (contactId || phone) + ':' + Math.floor(Date.now() / 60000),
  _t0: Date.now(),
} };"""
    send = """// Si el lead ya existía (webhook repetido), no se reenvía el primer mensaje
return { json: { lead_id: $json.lead_id, text: $json.existing ? null : $json.reply } };"""
    nodes = [webhook("GHL form webhook", "ghl-new-lead", [0, 0]),
             code("Map GHL payload", mp, [220, 0]),
             call("Intake", "SW_intake", [440, 0], ids),
             code("Message to send", send, [660, 0]),
             call("Send WhatsApp", "SW_channel_send", [880, 0], ids)]
    c = chain("GHL form webhook", "Map GHL payload", "Intake", "Message to send", "Send WhatsApp")
    return wf("WF_intake (GHL form)", nodes, c)


def wf_inbound(ids):
    mp = """const b = $json.body || {};
return { json: { phone: String(b.From || '').replace('whatsapp:', '').replace(/[^\\d+]/g, ''), text: String(b.Body || '').trim(),
  message_id: b.MessageSid || b.SmsMessageSid || ('tw-' + Date.now()), profile_name: b.ProfileName || null, _t0: Date.now() } };"""
    new_lead = """const m = $('Map Twilio').item.json;
return { json: { vertical: 'ghl_demo', source: 'whatsapp_inbound', channel: 'whatsapp', consent: true,
  first_name: (m.profile_name || '').split(' ')[0] || null, phone: m.phone, external_ref: 'wa:' + m.message_id } };"""
    core_in = """const m = $('Map Twilio').item.json;
return { json: { lead_id: $json.r.id, message_id: m.message_id, text: m.text } };"""
    to_send = """return { json: { lead_id: $json.lead_id, text: $json.reply || null } };"""
    first_turn = """const m = $('Map Twilio').item.json;
return { json: { lead_id: $('Intake').item.json.lead_id, message_id: m.message_id, text: m.text } };"""
    nodes = [webhook("Twilio webhook", "twilio-inbound", [0, 0],
                     options={"responseData": "<Response></Response>", "responseContentType": "text/xml"}),
             code("Map Twilio", mp, [220, 0]),
             pg("Find lead", "select find_lead_by_phone($1) as r", "={{ $json.phone }}", [440, 0]),
             if_node("Known lead?", "={{ $json.r !== null && $json.r !== undefined && $json.r.id !== undefined }}", [660, 0]),
             code("Core input", core_in, [880, -100]),
             call("Agent turn", "SW_core", [1100, -100], ids),
             code("New lead", new_lead, [880, 100]),
             call("Intake", "SW_intake", [1100, 100], ids),
             code("Reply to send", to_send, [1320, -100]),
             code("First message to send", to_send, [1320, 100]),
             call("Send WhatsApp", "SW_channel_send", [1540, -100], ids),
             call("Send greeting", "SW_channel_send", [1540, 100], ids),
             code("First turn input", first_turn, [1760, 100]),
             call("First agent turn", "SW_core", [1980, 100], ids),
             code("First turn reply", to_send, [2200, 100]),
             call("Send first answer", "SW_channel_send", [2420, 100], ids)]
    c = chain("Twilio webhook", "Map Twilio", "Find lead", "Known lead?")
    branch(c, "Known lead?", "Core input", "New lead")
    chain("Core input", "Agent turn", "Reply to send", "Send WhatsApp", conns=c)
    # Lead nuevo que escribe primero: saludo + respuesta del agente a su mensaje
    chain("New lead", "Intake", "First message to send", "Send greeting", "First turn input", "First agent turn",
          "First turn reply", "Send first answer", conns=c)
    return wf("WF_inbound (WhatsApp)", nodes, c)


def wf_test_channel(ids):
    """Canal HTTP para el runner de evals (evals/run_evals.py). Protegido con una cabecera x-eval-token."""
    intake_in = """const b = $json.body || {};
return { json: { vertical: b.vertical || 'ghl_demo', first_name: b.first_name || null, source: 'eval', channel: 'test',
  consent: b.consent !== false, external_ref: 'eval:' + b.lead_ref } };"""
    core_in = """const b = $json.body || {};
return { json: { external_ref: 'eval:' + b.lead_ref, message_id: 'eval-' + b.message_id, text: b.text } };"""
    nodes = [webhook("test-intake", "test-intake", [0, 0], mode="lastNode", auth=CRED_EVAL),
             code("Intake input", intake_in, [220, 0]),
             call("Intake", "SW_intake", [440, 0], ids),
             code("Intake response", "return { json: { reply: $json.reply, status: $json.status } };", [660, 0]),
             webhook("test-inbound", "test-inbound", [0, 250], mode="lastNode", auth=CRED_EVAL),
             code("Core input", core_in, [220, 250]),
             call("Agent turn", "SW_core", [440, 250], ids),
             code("Core response", """return { json: { reply: $json.reply, status: $json.status, action: $json.action, reason: $json.reason,
  offered_slot_ids: $json.offered_slot_ids || [], booked_slot_id: $json.booked_slot_id || null,
  guardrail_blocks: $json.guardrail_blocks || [], duplicate: !!$json.duplicate } };""", [660, 250])]
    c = chain("test-intake", "Intake input", "Intake", "Intake response")
    chain("test-inbound", "Core input", "Agent turn", "Core response", conns=c)
    return wf("WF_test_channel (evals)", nodes, c)


if __name__ == "__main__":
    import sys
    ids = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    for w, fname in [(sw_crm_ghl(), "SW_crm_ghl.json"), (sw_intake(ids), "SW_intake.json"), (sw_core(ids), "SW_core.json"),
                     (test_crm(), "TEST_SW_crm_ghl.json"), (test_conversation(), "TEST_conversation.json"),
                     (chat_test(ids), "WF_chat_test.json"), (sw_channel_send(), "SW_channel_send.json"),
                     (wf_intake(ids), "WF_intake.json"), (wf_inbound(ids), "WF_inbound.json"),
                     (wf_test_channel(ids), "WF_test_channel.json")]:
        (OUT / fname).write_text(json.dumps(w, indent=2, ensure_ascii=False))
        print("→", fname)
