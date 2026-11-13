// Reglas duras en código: lo que el LLM NO puede saltarse.
// Funciones puras → se prueban con `node rules/rules.test.js` y se pegan en nodos Code de n8n
// (al final del archivo hay el envoltorio para n8n).

/**
 * Antes de llamar al LLM. Devuelve { action, reason, reply? }.
 * action: 'continue' | 'opt_out' | 'handoff' | 'ignore'
 */
function preRules({ text, lead, config }) {
  const t = (text || '').trim();
  const stopWords = (config.hard_rules.stop_keywords || []).map((w) => w.toUpperCase());

  if (lead.status === 'opted_out') return { action: 'ignore', reason: 'lead_opted_out' };
  if (stopWords.includes(t.toUpperCase())) {
    return {
      action: 'opt_out',
      reason: 'stop_keyword',
      reply: config.language === 'es'
        ? 'Hecho, no te escribiremos más. Gracias.'
        : "Done, you won't hear from us again. Thanks.",
    };
  }
  if (!lead.consent_ts) return { action: 'handoff', reason: 'no_consent' };
  if (lead.turns >= config.agent.max_turns) return { action: 'handoff', reason: 'max_turns' };
  return { action: 'continue', reason: 'ok' };
}

/**
 * Después del agente y el extractor. Decide el estado final del turno.
 * Devuelve { status, reason, blocked_reply? }.
 * status: 'qualifying' | 'booked' | 'nurture' | 'handoff'
 */
function postRules({ extraction, agentReply, toolCalls, offeredSlotIds, config }) {
  const rules = config.hard_rules;
  const f = extraction.fields || {};
  const threshold = config.agent.handoff_confidence_threshold ?? 0.6;

  // 1. Intención de escalar o confianza baja → persona
  if (['angry', 'human'].includes(extraction.intent)) return { status: 'handoff', reason: `intent_${extraction.intent}` };
  if (typeof extraction.confidence === 'number' && extraction.confidence < threshold) {
    return { status: 'handoff', reason: 'low_confidence' };
  }

  // 2. El agente no puede citar precios/cifras si la config lo prohíbe
  const money = /(\$|€|eur|usd|euros?|dollars?)\s?\d|\d[\d.,]*\s?(\$|€|k\b|mil\b|euros?|dollars?)/i;
  if ((rules.never_quote_prices || rules.never_give_valuation_figures || rules.never_quote_fees) && money.test(agentReply || '')) {
    return { status: 'handoff', reason: 'blocked_price_mention', blocked_reply: agentReply };
  }

  // 3. Solo reservas sobre huecos devueltos por get_slots
  const booking = (toolCalls || []).find((c) => c.name === 'book_slot');
  if (booking && !(offeredSlotIds || []).includes(booking.input?.slot_id)) {
    return { status: 'handoff', reason: 'blocked_invented_slot' };
  }

  // 4. Reglas de encaje deterministas (no se fían del "qualified" del LLM)
  const zoneList = rules.allowed_cities || rules.allowed_zones;
  const zone = f.city ?? f.zone;
  if (zone && zoneList && !zoneList.some((z) => z.toLowerCase() === String(zone).toLowerCase())) {
    return { status: 'nurture', reason: 'out_of_area' };
  }
  if (rules.must_own_home && f.owns_home === false) return { status: 'nurture', reason: 'not_owner' };
  if (rules.min_monthly_bill_usd && typeof f.monthly_bill_usd === 'number' && f.monthly_bill_usd < rules.min_monthly_bill_usd) {
    return { status: 'nurture', reason: 'bill_too_low' };
  }

  if (booking) return { status: 'booked', reason: 'booked_offered_slot' };
  return { status: 'qualifying', reason: 'continue' };
}

if (typeof module !== 'undefined') module.exports = { preRules, postRules };

/* ---------- Envoltorio para un nodo Code de n8n ("Run Once for Each Item") ----------
const { text, lead, config } = $json;
return { json: { ...$json, pre: preRules({ text, lead, config }) } };
---------------------------------------------------------------------------------- */
