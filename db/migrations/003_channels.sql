-- 003: funciones para los canales (WhatsApp entrante, eventos sueltos). Idempotente.
-- docker compose -f infra/docker-compose.yml exec -T postgres psql -U n8n -d leads_app -v ON_ERROR_STOP=1 < db/migrations/003_channels.sql

-- Lead activo de un teléfono (el más reciente aún en conversación; si no, el más reciente de todos)
CREATE OR REPLACE FUNCTION find_lead_by_phone(p_phone TEXT) RETURNS JSONB LANGUAGE sql STABLE AS $$
  SELECT COALESCE(
    (SELECT to_jsonb(l) FROM leads l WHERE l.phone_e164 = p_phone AND l.channel = 'whatsapp'
       AND l.status IN ('new', 'qualifying') ORDER BY l.created_at DESC LIMIT 1),
    (SELECT to_jsonb(l) FROM leads l WHERE l.phone_e164 = p_phone AND l.channel = 'whatsapp'
       ORDER BY l.created_at DESC LIMIT 1),
    'null'::jsonb)
$$;

-- Registrar un evento suelto: p = { lead_id, type, latency_ms?, payload? }
CREATE OR REPLACE FUNCTION log_event(p JSONB) RETURNS JSONB LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO events (lead_id, type, latency_ms, payload)
  VALUES ((p->>'lead_id')::bigint, p->>'type', (p->>'latency_ms')::int, COALESCE(p->'payload', '{}'::jsonb));
  RETURN jsonb_build_object('ok', true);
END $$;
