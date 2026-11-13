"""Actualiza el código de los nodos Code de un workflow ya instalado en n8n, sin tocar nada más.

Mantiene id, credenciales y subworkflows elegidos en la interfaz; solo sustituye `jsCode` de los nodos
Code que se llamen igual en el workflow nuevo.

    python3 scripts/merge_code_nodes.py <export_de_n8n.json> <workflow_nuevo.json> <salida.json>
"""
import json
import sys

exported, new_path, out_path = sys.argv[1:4]
data = json.load(open(exported))
installed = data if isinstance(data, list) else [data]
new = json.load(open(new_path))

matches = [w for w in installed if w.get("name") == new["name"] and not w.get("isArchived")]
if len(matches) != 1:
    sys.exit(f"ERROR: hay {len(matches)} workflows llamados '{new['name']}' en n8n "
             f"({', '.join(w['id'] for w in matches)}). Deja solo uno (archiva o renombra los demás).")
wf = matches[0]

new_code = {n["name"]: n["parameters"].get("jsCode") for n in new["nodes"] if n["type"] == "n8n-nodes-base.code"}
updated, same = [], []
for n in wf["nodes"]:
    code = new_code.get(n["name"])
    if n["type"] == "n8n-nodes-base.code" and code is not None:
        (same if n["parameters"].get("jsCode") == code else updated).append(n["name"])
        n["parameters"]["jsCode"] = code
missing = sorted(set(new_code) - set(updated) - set(same))
if missing:
    sys.exit(f"ERROR: estos nodos no existen en el workflow instalado: {missing}. Hay que importarlo entero.")

json.dump(wf, open(out_path, "w"))
print(f"{wf['name']} ({wf['id']}): {len(updated)} nodos actualizados {updated}, {len(same)} sin cambios")
print(f"ID={wf['id']}")
