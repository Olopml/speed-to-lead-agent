# Workflows de n8n

Exporta aquí cada workflow (menú … → Download) **después de quitar credenciales**:
WF_intake.json · WF_inbound.json · SW_core.json · SW_crm_ghl.json · SW_channel_send.json · WF_error.json

Antes de subir: `grep -iE "key|token|secret|password" n8n/*.json` no debe devolver valores reales.
