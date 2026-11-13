#!/bin/bash
# Carga (o actualiza) las configs de vertical en leads_app. Ejecutar desde la raíz del repo:
#   bash db/load_configs.sh
set -euo pipefail
cd "$(dirname "$0")/.."
for f in config/*.json; do
  v=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['vertical'])" "$f")
  docker compose -f infra/docker-compose.yml exec -T postgres \
    psql -U "${POSTGRES_USER:-n8n}" -d leads_app -v ON_ERROR_STOP=1 \
    -v v="$v" -v cfg="$(cat "$f")" <<'SQL'
INSERT INTO vertical_config (vertical, config) VALUES (:'v', :'cfg'::jsonb)
ON CONFLICT (vertical) DO UPDATE SET config = EXCLUDED.config, updated_at = now();
SQL
  echo "cargada: $v"
done
