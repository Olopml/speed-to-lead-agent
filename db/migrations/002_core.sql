-- 002: columnas y funciones para SW_intake y SW_core (idempotente: se puede ejecutar varias veces)
-- En el servidor:  docker compose -f infra/docker-compose.yml exec -T postgres psql -U n8n -d leads_app -v ON_ERROR_STOP=1 < db/migrations/002_core.sql

ALTER TABLE leads ADD COLUMN IF NOT EXISTS crm_opportunity_id TEXT;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS first_name TEXT;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS external_ref TEXT;
-- Un mismo contacto del CRM puede volver a entrar como lead nuevo: el índice no puede ser único
DROP INDEX IF EXISTS leads_crm_contact_uq;
CREATE INDEX IF NOT EXISTS leads_crm_contact_idx ON leads (vertical, crm_contact_id);
CREATE UNIQUE INDEX IF NOT EXISTS leads_external_ref_uq ON leads (external_ref) WHERE external_ref IS NOT NULL;

ALTER TABLE lead_state ADD COLUMN IF NOT EXISTS offered_slots JSONB NOT NULL DEFAULT '[]';
ALTER TABLE lead_state ADD COLUMN IF NOT EXISTS booked_slot TEXT;
ALTER TABLE lead_state ADD COLUMN IF NOT EXISTS low_conf_turns INT NOT NULL DEFAULT 0;

-- ---------------------------------------------------------------------------------------------
-- intake_begin: crea el lead (o devuelve el existente si external_ref ya existe)
-- p = { vertical, first_name, email, phone, source, channel, external_ref, consent }
CREATE OR REPLACE FUNCTION intake_begin(p JSONB) RETURNS JSONB LANGUAGE plpgsql AS $$
DECLARE
  l leads%ROWTYPE;
  cfg JSONB;
BEGIN
  SELECT config INTO cfg FROM vertical_config WHERE vertical = p->>'vertical';
  IF cfg IS NULL THEN
    RAISE EXCEPTION 'vertical_config "%" no existe: carga las configs con db/load_configs.sh', p->>'vertical';
  END IF;

  IF p->>'external_ref' IS NOT NULL THEN
    SELECT * INTO l FROM leads WHERE external_ref = p->>'external_ref';
    IF FOUND THEN
      RETURN jsonb_build_object('existing', true, 'lead', to_jsonb(l), 'config', cfg);
    END IF;
  END IF;

  INSERT INTO leads (vertical, channel, source, consent_ts, first_name, email, phone_e164, external_ref, status)
  VALUES (p->>'vertical', COALESCE(p->>'channel', 'whatsapp'), p->>'source',
          CASE WHEN COALESCE((p->>'consent')::boolean, false) THEN now() END,
          p->>'first_name', p->>'email', p->>'phone', p->>'external_ref', 'new')
  RETURNING * INTO l;

  INSERT INTO lead_state (lead_id, fields, missing)
  VALUES (l.id, '{}'::jsonb,
          COALESCE((SELECT jsonb_agg(f->>'key') FROM jsonb_array_elements(cfg->'required_fields') f), '[]'::jsonb));

  RETURN jsonb_build_object('existing', false, 'lead', to_jsonb(l), 'config', cfg);
END $$;

-- intake_commit: guarda ids del CRM, el primer mensaje y la latencia de primera respuesta
-- p = { lead_id, crm_contact_id, crm_opportunity_id, reply, latency_ms }
CREATE OR REPLACE FUNCTION intake_commit(p JSONB) RETURNS JSONB LANGUAGE plpgsql AS $$
BEGIN
  UPDATE leads SET crm_contact_id = COALESCE(p->>'crm_contact_id', crm_contact_id),
                   crm_opportunity_id = COALESCE(p->>'crm_opportunity_id', crm_opportunity_id),
                   status = 'qualifying', updated_at = now()
  WHERE id = (p->>'lead_id')::bigint;
  IF p->>'reply' IS NOT NULL THEN
    INSERT INTO messages (lead_id, role, text) VALUES ((p->>'lead_id')::bigint, 'agent', p->>'reply');
  END IF;
  INSERT INTO events (lead_id, type, latency_ms, payload)
  VALUES ((p->>'lead_id')::bigint, 'first_reply', (p->>'latency_ms')::int, COALESCE(p->'payload', '{}'::jsonb));
  RETURN jsonb_build_object('ok', true);
END $$;

-- ---------------------------------------------------------------------------------------------
-- core_begin: idempotencia + guarda el mensaje del lead + devuelve todo el contexto del turno
-- p = { lead_id | external_ref, message_id, text }
CREATE OR REPLACE FUNCTION core_begin(p JSONB) RETURNS JSONB LANGUAGE plpgsql AS $$
DECLARE
  l leads%ROWTYPE;
  inserted INT;
BEGIN
  IF p->>'lead_id' IS NOT NULL THEN
    SELECT * INTO l FROM leads WHERE id = (p->>'lead_id')::bigint;
  ELSE
    SELECT * INTO l FROM leads WHERE external_ref = p->>'external_ref';
  END IF;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('error', 'lead_not_found');
  END IF;

  INSERT INTO processed_events (idempotency_key) VALUES ('msg:' || (p->>'message_id'))
  ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS inserted = ROW_COUNT;
  IF inserted = 0 THEN
    RETURN jsonb_build_object('duplicate', true, 'lead', to_jsonb(l));
  END IF;

  INSERT INTO messages (lead_id, role, text, provider_msg_id) VALUES (l.id, 'lead', p->>'text', p->>'message_id');
  UPDATE leads SET turns = turns + 1, updated_at = now() WHERE id = l.id RETURNING * INTO l;

  RETURN jsonb_build_object(
    'duplicate', false,
    'lead', to_jsonb(l),
    'config', (SELECT config FROM vertical_config WHERE vertical = l.vertical),
    'state', (SELECT to_jsonb(s) FROM lead_state s WHERE s.lead_id = l.id),
    'messages', COALESCE((SELECT jsonb_agg(jsonb_build_object('role', m.role, 'text', m.text) ORDER BY m.ts, m.id)
                          FROM (SELECT * FROM messages WHERE lead_id = l.id ORDER BY ts DESC, id DESC LIMIT 20) m), '[]'::jsonb)
  );
END $$;

-- core_commit: guarda respuesta, estado, estado extraído y eventos del turno
-- p = { lead_id, reply, status, state: {fields, missing, fit, confidence, intent, reason, offered_slots, booked_slot, low_conf_turns}, events: [...] }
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
    updated_at = now()
  WHERE lead_id = lid;
  FOR e IN SELECT * FROM jsonb_array_elements(COALESCE(p->'events', '[]'::jsonb)) LOOP
    INSERT INTO events (lead_id, type, latency_ms, model, input_tokens, output_tokens, cost_usd, payload)
    VALUES (lid, e->>'type', (e->>'latency_ms')::int, e->>'model', (e->>'input_tokens')::int,
            (e->>'output_tokens')::int, (e->>'cost_usd')::numeric, COALESCE(e->'payload', '{}'::jsonb));
  END LOOP;
  RETURN jsonb_build_object('ok', true);
END $$;
