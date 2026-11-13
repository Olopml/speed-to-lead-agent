#!/bin/bash
# Despliega en el n8n del servidor el código nuevo de un workflow (solo los nodos Code) y lo publica.
# Uso (desde la carpeta del proyecto):  scripts/deploy_code.sh n8n/SW_core.json
set -euo pipefail
NEW="$1"
DC="docker compose -f infra/docker-compose.yml"
TMP=$(mktemp -d)

$DC exec -T n8n n8n export:workflow --all --output=/tmp/n8n_export.json >/dev/null
$DC exec -T n8n cat /tmp/n8n_export.json > "$TMP/export.json"
cp "$TMP/export.json" "backup-n8n-$(date +%Y%m%d-%H%M%S).json"   # copia de seguridad por si hay que volver atrás

OUT=$(python3 scripts/merge_code_nodes.py "$TMP/export.json" "$NEW" "$TMP/merged.json")
echo "$OUT" | grep -v '^ID='
ID=$(echo "$OUT" | sed -n 's/^ID=//p')

$DC cp "$TMP/merged.json" n8n:/tmp/merged.json
$DC exec -T n8n n8n import:workflow --input=/tmp/merged.json 2>&1 | grep -iv "deprecat" | tail -1
$DC exec -T n8n n8n publish:workflow --id="$ID" 2>&1 | grep -iv "deprecat" | tail -1
$DC restart n8n >/dev/null 2>&1
echo "Publicado $ID. n8n reiniciado (tarda ~20 s en volver)."
