#!/bin/bash
# Se ejecuta solo en el primer arranque del contenedor de Postgres.
# Crea la base "leads_app" (separada de la interna de n8n) y carga el esquema.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname n8n <<-SQL
  CREATE DATABASE leads_app;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname leads_app \
  -f /docker-entrypoint-initdb.d/schema.sql.tpl
