-- Esquema de la demo speed-to-lead (base de datos: leads_app)
-- Pensado para que n8n lo use con nodos Postgres y para que el runner de evals lo lea.

CREATE TABLE IF NOT EXISTS vertical_config (
    vertical      TEXT PRIMARY KEY,               -- 'ghl_demo', 'real_estate_owner', ...
    config        JSONB NOT NULL,                 -- ver config/*.json
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS leads (
    id              BIGSERIAL PRIMARY KEY,
    crm_contact_id  TEXT,                          -- id del contacto en GHL / HubSpot
    phone_e164      TEXT,                          -- +34600000000
    channel         TEXT NOT NULL CHECK (channel IN ('whatsapp', 'test')),
    source          TEXT,                          -- 'ghl_form', 'landing_valoracion', 'eval'
    vertical        TEXT NOT NULL REFERENCES vertical_config(vertical),
    consent_ts      TIMESTAMPTZ,                   -- momento del consentimiento (RGPD)
    status          TEXT NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'qualifying', 'booked', 'nurture', 'handoff', 'opted_out')),
    turns           INT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS leads_crm_contact_idx ON leads (vertical, crm_contact_id);
CREATE INDEX IF NOT EXISTS leads_phone_idx ON leads (phone_e164);

CREATE TABLE IF NOT EXISTS messages (
    id               BIGSERIAL PRIMARY KEY,
    lead_id          BIGINT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('lead', 'agent', 'system')),
    text             TEXT NOT NULL,
    provider_msg_id  TEXT UNIQUE,                  -- id de Twilio / del canal de pruebas: evita duplicados
    ts               TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_lead_idx ON messages (lead_id, ts);

-- Estado extraído por el extractor (Haiku) en cada turno
CREATE TABLE IF NOT EXISTS lead_state (
    lead_id     BIGINT PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
    fields      JSONB NOT NULL DEFAULT '{}',       -- campos ya conocidos
    missing     JSONB NOT NULL DEFAULT '[]',       -- campos requeridos que faltan
    fit         TEXT,                              -- 'qualified' | 'not_qualified' | 'unknown'
    confidence  NUMERIC(3,2),
    intent      TEXT,                              -- 'book' | 'question' | 'angry' | 'human' | 'stop'
    reason      TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Telemetría: una fila por paso (latencia, modelo, tokens, coste)
CREATE TABLE IF NOT EXISTS events (
    id          BIGSERIAL PRIMARY KEY,
    lead_id     BIGINT REFERENCES leads(id) ON DELETE CASCADE,
    type        TEXT NOT NULL,                     -- 'first_reply', 'agent_turn', 'extract', 'booking', 'handoff', 'error', 'guardrail_block'
    latency_ms  INT,
    model       TEXT,
    input_tokens   INT,
    output_tokens  INT,
    cost_usd    NUMERIC(10,6),
    payload     JSONB NOT NULL DEFAULT '{}',
    ts          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_lead_idx ON events (lead_id, ts);
CREATE INDEX IF NOT EXISTS events_type_idx ON events (type, ts);

-- Idempotencia: cada webhook entrante registra su clave antes de procesarse.
-- INSERT ... ON CONFLICT DO NOTHING RETURNING key → si no devuelve fila, es un duplicado: parar.
CREATE TABLE IF NOT EXISTS processed_events (
    idempotency_key  TEXT PRIMARY KEY,
    received_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Vista para el README y el Loom: métricas de la demo
CREATE OR REPLACE VIEW demo_metrics AS
SELECT
    percentile_cont(0.5)  WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE type = 'first_reply') AS first_reply_p50_ms,
    percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE type = 'first_reply') AS first_reply_p95_ms,
    percentile_cont(0.5)  WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE type = 'agent_turn')  AS turn_p50_ms,
    percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE type = 'agent_turn')  AS turn_p95_ms,
    sum(cost_usd) / NULLIF(count(DISTINCT lead_id), 0) AS cost_per_conversation_usd,
    count(*) FILTER (WHERE type = 'guardrail_block') AS guardrail_blocks
FROM events;
