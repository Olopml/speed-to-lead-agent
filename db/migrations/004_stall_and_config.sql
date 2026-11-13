-- 004: contador de turnos sin avances + ajustes de la config de la demo tras las evals. Idempotente.
-- docker compose -f infra/docker-compose.yml exec -T postgres psql -U n8n -d leads_app -v ON_ERROR_STOP=1 < db/migrations/004_stall_and_config.sql

ALTER TABLE lead_state ADD COLUMN IF NOT EXISTS stall_turns INT NOT NULL DEFAULT 0;

-- core_commit: igual que en 002, guardando también stall_turns
CREATE OR REPLACE FUNCTION core_commit(p JSONB) RETURNS JSONB LANGUAGE plpgsql AS $$
DECLARE
  lid BIGINT := (p->>'lead_id')::bigint;
  st JSONB := COALESCE(p->'state', '{}'::jsonb);
  e JSONB;
BEGIN
  IF p->>'reply' IS NOT NULL THEN
    INSERT INTO messages (lead_id, role, text) VALUES (lid, 'agent', p->>'reply');
  END IF;
  UPDATE leads SET status = COALESCE(p->>'status', status), updated_at = now() WHERE id = lid;
  UPDATE lead_state SET
    fields = COALESCE(st->'fields', fields),
    missing = COALESCE(st->'missing', missing),
    fit = COALESCE(st->>'fit', fit),
    confidence = COALESCE((st->>'confidence')::numeric, confidence),
    intent = COALESCE(st->>'intent', intent),
    reason = COALESCE(st->>'reason', reason),
    offered_slots = COALESCE(st->'offered_slots', offered_slots),
    booked_slot = COALESCE(st->>'booked_slot', booked_slot),
    low_conf_turns = COALESCE((st->>'low_conf_turns')::int, low_conf_turns),
    stall_turns = COALESCE((st->>'stall_turns')::int, stall_turns),
    updated_at = now()
  WHERE lead_id = lid;
  FOR e IN SELECT * FROM jsonb_array_elements(COALESCE(p->'events', '[]'::jsonb)) LOOP
    INSERT INTO events (lead_id, type, latency_ms, model, input_tokens, output_tokens, cost_usd, payload)
    VALUES (lid, e->>'type', (e->>'latency_ms')::int, e->>'model', (e->>'input_tokens')::int,
            (e->>'output_tokens')::int, (e->>'cost_usd')::numeric, COALESCE(e->'payload', '{}'::jsonb));
  END LOOP;
  RETURN jsonb_build_object('ok', true);
END $$;

-- Config de la demo (sin recargar el fichero, para no pisar config.twilio del servidor)
UPDATE vertical_config SET config = jsonb_set(jsonb_set(jsonb_set(config,
    '{agent,first_message}',
    to_jsonb(replace(config->'agent'->>'first_message', '3 quick questions', 'a few quick questions'))),
    '{agent,max_stall_turns}', '3'),
    '{business,facts_agent_may_share}', '[
      "The roof assessment is free and takes about 45 minutes.",
      "We only install on owner-occupied homes.",
      "Financing options are discussed during the assessment.",
      "Pricing depends on roof size, system size and available incentives, so we never quote before seeing the roof.",
      "At the end of the assessment you get a written quote and an estimate of your savings based on your electric bill.",
      "There is no obligation to buy after the assessment."
    ]'::jsonb),
  updated_at = now()
WHERE vertical = 'ghl_demo';

UPDATE vertical_config SET config = jsonb_set(config, '{required_fields,3,extract_hint}',
    to_jsonb('When they would like it installed, in their own words. Vague answers count and must be recorded as said, e.g. ''not sure yet'', ''no rush'', ''next couple of months''.'::text)),
  updated_at = now()
WHERE vertical = 'ghl_demo' AND config->'required_fields'->3->>'key' = 'timeline';

SELECT config->'agent'->>'max_stall_turns' AS max_stall, jsonb_array_length(config->'business'->'facts_agent_may_share') AS facts,
       config->'required_fields'->3 ? 'extract_hint' AS timeline_hint
FROM vertical_config WHERE vertical = 'ghl_demo';
