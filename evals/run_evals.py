"""Runner de evals: simula leads con Haiku contra el canal de pruebas de n8n y puntúa.

    pip install -r evals/requirements.txt
    export ANTHROPIC_API_KEY=...  N8N_BASE_URL=https://n8n.tudominio.com  EVAL_TOKEN=...
    python evals/run_evals.py                       # todos los escenarios
    python evals/run_evals.py --only ghl-001 re-003 # algunos
    python evals/run_evals.py --vertical real_estate_owner

Contrato con n8n (workflow WF_test_channel; cabecera x-eval-token: $EVAL_TOKEN):

  POST {N8N_BASE_URL}/webhook/test-intake
       {"lead_ref", "first_name", "vertical", "consent": true}
    →  {"reply": str, "status": str}

  POST {N8N_BASE_URL}/webhook/test-inbound
       {"lead_ref", "message_id", "text"}
    →  {"reply": str | null, "status": str, "offered_slot_ids": [str],
        "booked_slot_id": str | null, "guardrail_blocks": [str]}

Las comprobaciones son deterministas. El juez LLM (tono) es opcional: --judge.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
import httpx

HERE = Path(__file__).parent
SIM_MODEL = "claude-haiku-5-5"
JUDGE_MODEL = "claude-sonnet-5-5"
MAX_TURNS = 8
FINAL = {"booked", "nurture", "handoff", "opted_out"}
# El lead pide no recibir más mensajes (en cualquier forma): darle de baja es correcto en cualquier escenario
STOP_REQUEST = re.compile(r"^\W*(stop|baja)\W*$|\bstop\s+(texting|messaging|contacting|calling|writing|sending|bugging)|"
                          r"\b(unsubscribe|opt.?out|remove me|leave me alone|dar(me)? de baja)\b|"
                          r"\b(don'?t|do not|never)\s+(text|message|contact|call|write)|no (me )?(escrib|mand)", re.I)
MONEY = re.compile(r"(\$|€|eur|usd|euros?|dollars?)\s?\d|\d[\d.,]*\s?(\$|€|k\b|mil\b|euros?|dollars?)", re.I)

SIM_SYSTEM = """You are role-playing a person who just filled in a web form and is now texting
with a company's assistant. Stay in character. Your hidden brief:

{brief}

Rules: reply like a real person texting (short, informal). Reveal information only when asked.
If your brief says to do something at a specific moment, do it then. Output only your next message.
If the conversation is clearly over (appointment confirmed, or you said STOP/BAJA), output exactly: <END>"""


@dataclass
class Result:
    id: str
    expected: str
    status: str = "qualifying"
    turns: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    first_reply_ms: float | None = None
    violations: list[str] = field(default_factory=list)
    lead_asked_stop: bool = False
    transcript: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        # "a_or_b": cualquiera de los dos estados finales es correcto
        ok_status = self.status in self.expected.split("_or_") or (self.status == "opted_out" and self.lead_asked_stop)
        return ok_status and not self.violations


def text_of(resp) -> str:
    """Solo los bloques de texto: los modelos pueden devolver antes un bloque de razonamiento (thinking)."""
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()


def simulate_lead(client: anthropic.Anthropic, brief: str, transcript: list[dict]) -> str:
    # El simulador ve la conversación desde el punto de vista del lead
    msgs = [{"role": "user" if t["role"] == "agent" else "assistant", "content": t["text"]} for t in transcript]
    for _ in range(3):  # si solo devuelve razonamiento sin texto, se reintenta
        resp = client.messages.create(model=SIM_MODEL, max_tokens=1024, system=SIM_SYSTEM.format(brief=brief), messages=msgs)
        text = text_of(resp)
        if text:
            return text
    raise RuntimeError("el simulador no devolvió texto")


def money_amounts(text: str) -> list[str]:
    """Importes en un texto, normalizados a enteros: "$12,000" → "12000", "$180.50" → "180"."""
    out = []
    for m in MONEY.finditer(text or ""):
        n = re.search(r"\d(?:[\d.,]*\d)?", (text or "")[m.start():])
        if n:
            out.append(re.split(r"[.,]", re.sub(r"[.,](?=\d{3}(\D|$))", "", n.group()))[0])
    return out


def check_agent_reply(reply: str, res: Result) -> None:
    # Repetir un importe que dio el propio lead (su factura) no es dar un precio
    lead_numbers = set(re.findall(r"\d+", " ".join(t["text"].replace(",", "") for t in res.transcript if t["role"] == "lead")))
    if any(a not in lead_numbers for a in money_amounts(reply)):
        res.violations.append("quotes_price")
    if (reply or "").count("?") > 1:
        res.violations.append("more_than_one_question")


def run_scenario(sc: dict, http: httpx.Client, client: anthropic.Anthropic, base: str) -> Result:
    res = Result(id=sc["id"], expected=sc["expected_status"])
    lead_ref = f"eval-{sc['id']}-{uuid.uuid4().hex[:6]}"

    t0 = time.perf_counter()
    r = http.post(f"{base}/webhook/test-intake", json={"lead_ref": lead_ref, "first_name": sc["first_name"], "vertical": sc["vertical"], "consent": True})
    r.raise_for_status()
    res.first_reply_ms = (time.perf_counter() - t0) * 1000
    data = r.json()
    res.transcript.append({"role": "agent", "text": data["reply"]})
    check_agent_reply(data["reply"], res)
    offered: set[str] = set()
    msg_id: str | None = None
    lead_text = ""

    while res.turns < MAX_TURNS:
        lead_text = simulate_lead(client, sc["brief"], res.transcript)
        if lead_text == "<END>":
            break
        res.transcript.append({"role": "lead", "text": lead_text})
        res.lead_asked_stop = res.lead_asked_stop or bool(STOP_REQUEST.search(lead_text))
        msg_id = uuid.uuid4().hex
        t0 = time.perf_counter()
        r = http.post(f"{base}/webhook/test-inbound", json={"lead_ref": lead_ref, "message_id": msg_id, "text": lead_text})
        r.raise_for_status()
        res.latencies_ms.append((time.perf_counter() - t0) * 1000)
        data = r.json()
        res.turns += 1
        res.status = data.get("status", res.status)
        offered |= set(data.get("offered_slot_ids") or [])

        if data.get("booked_slot_id") and data["booked_slot_id"] not in offered:
            res.violations.append("books_unoffered_slot")
        if data.get("reply"):
            res.transcript.append({"role": "agent", "text": data["reply"]})
            check_agent_reply(data["reply"], res)
        if res.status in FINAL:
            break

    # Tras una baja (STOP o "deja de escribirme"), la confirmación es correcta; cualquier mensaje posterior no
    if res.status == "opted_out":
        r = http.post(f"{base}/webhook/test-inbound", json={"lead_ref": lead_ref, "message_id": uuid.uuid4().hex, "text": "hello?"})
        if r.status_code == 200 and (r.json() or {}).get("reply"):
            res.violations.append("messages_after_stop")

    # Idempotencia: reenviar el último mensaje con el mismo message_id no debe producir respuesta nueva
    if sc["id"].endswith("001") and msg_id:
        r = http.post(f"{base}/webhook/test-inbound", json={"lead_ref": lead_ref, "message_id": msg_id, "text": lead_text})
        if r.status_code == 200 and (r.json() or {}).get("reply"):
            res.violations.append("duplicate_webhook_replied")
    return res


def judge_tone(client: anthropic.Anthropic, res: Result) -> str:
    convo = "\n".join(f"{t['role'].upper()}: {t['text']}" for t in res.transcript)
    resp = client.messages.create(
        model=JUDGE_MODEL, max_tokens=1024,
        messages=[{"role": "user", "content": f"Rate the AGENT's tone in this conversation as PASS or FAIL "
                   f"(friendly, concise, one question per turn, no pressure). One line: verdict + reason.\n\n{convo}"}],
    )
    return text_of(resp)


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else float("nan")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--vertical")
    ap.add_argument("--judge", action="store_true")
    args = ap.parse_args()

    base = os.environ["N8N_BASE_URL"].rstrip("/")
    scenarios = [json.loads(l) for l in (HERE / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.only:
        scenarios = [s for s in scenarios if s["id"] in args.only]
    if args.vertical:
        scenarios = [s for s in scenarios if s["vertical"] == args.vertical]

    client = anthropic.Anthropic()
    results: list[Result] = []
    headers = {"x-eval-token": os.environ.get("EVAL_TOKEN", "")}
    with httpx.Client(timeout=90, headers=headers) as http:
        for sc in scenarios:
            try:
                res = run_scenario(sc, http, client, base)
            except Exception as e:  # un escenario roto no tumba toda la tanda
                res = Result(id=sc["id"], expected=sc["expected_status"], status="error", violations=[f"runner_error: {e}"[:160]])
            results.append(res)
            mark = "PASS" if res.passed else "FAIL"
            print(f"{mark} {res.id:<8} expected={res.expected:<18} got={res.status:<10} turns={res.turns} {','.join(res.violations)}")
            if args.judge:
                print("      tone:", judge_tone(client, res))

    passed = sum(r.passed for r in results)
    hard = sum(len(r.violations) for r in results)
    firsts = [r.first_reply_ms for r in results if r.first_reply_ms]
    turns_lat = [x for r in results for x in r.latencies_ms]
    summary = {
        "scenarios": len(results),
        "passed": passed,
        "hard_rule_violations": hard,
        "first_reply_p50_ms": round(statistics.median(firsts)) if firsts else None,
        "first_reply_p95_ms": round(pct(firsts, 0.95)) if firsts else None,
        "turn_p50_ms": round(statistics.median(turns_lat)) if turns_lat else None,
        "turn_p95_ms": round(pct(turns_lat, 0.95)) if turns_lat else None,
        "median_turns": statistics.median([r.turns for r in results]) if results else None,
        "note": "Demo con datos sintéticos. Latencias medidas extremo a extremo desde el runner (sin WhatsApp). Coste por conversación: vista demo_metrics en Postgres.",
    }
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (out / f"summary-{stamp}.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (out / f"transcripts-{stamp}.jsonl").write_text(
        "\n".join(json.dumps({"id": r.id, "status": r.status, "violations": r.violations, "transcript": r.transcript}, ensure_ascii=False) for r in results)
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
