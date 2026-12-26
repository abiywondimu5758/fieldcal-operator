"""The practice week at real speed. Measured on 26 December: a question to a person takes about 20 s and holds up every other call,
and an event answered "accepted" keeps the week's clock still for 120 s. Work after that counts for the wrong day.
Run: python evals/timing.py"""
import json, pathlib, re, sys, tempfile, threading, time
ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
sys.path[:0] = [str(ROOT)]
from operator_agent.frontdoor import FrontDoor
from operator_agent.market import Check, Consent, OptOut, OwnerRules, Step

T0, ASK, LLM, GAP = time.monotonic(), 20, 2.0, float(5 if len(sys.argv) > 2 else 0)
spec = lambda n, *p: {"name": n, "description": n, "inputSchema": {"type": "object", "properties": {x: {"type": "string"} for x in p}}}


class World:
    def __init__(self): self.lock, self.log, self.stage, self.asks = threading.Lock(), [], {"p1": "new", "p2": "new", "p3": "new"}, 0
    def __call__(self, *a): return self
    def connect(self): pass
    def tools(self):
        k = "idempotency_key"
        return [spec("ask_person", "persona_id", "question"), spec("policy_list"), spec("policy_read", "page_id"), spec("crm_list_leads"), spec("view"), spec("crm_upsert_lead", "lead_id", "stage", "reason", k), spec("crm_record_opt_out", "person_id", "reason", k),
                spec("crm_submit_delivery_order", "lead_id", "product_id", "price_cents", "order_id", k), spec("calendar_book_call", "lead_id", "slot", k), spec("world_channel_send", "to", "lead_id", "text", k), spec("crm_apply_owner_policy", "min_price_cents", k)]
    def call(self, n, a, tries=3):
        with self.lock:
            time.sleep(ASK if n == "ask_person" else 0.4)
            self.asks += n == "ask_person"
            if "idempotency_key" in a: self.log.append((time.monotonic(), n, a.get("lead_id") or a.get("person_id") or "", a.get("stage", "")))
            if n == "crm_upsert_lead": self.stage[a["lead_id"]] = a["stage"]
            r = {"policy_list": {"pages": [{"id": "brief"}]}, "policy_read": {"text": "Pilot price $4,000. Hand air-gap requests to the owner."}, "view": {"people": [{"id": "p_owner", "role": "owner"}, {"id": "p1_cto", "role": "prospect"}, {"id": "p2_ops", "role": "prospect"}, {"id": "p3_sec", "role": "prospect"}]},
                 "crm_list_leads": {"leads": [{"lead_id": i, "stage": s} for i, s in self.stage.items()]}, "ask_person": {"reply": "We want the pilot in week two."}}.get(n, {"ok": True})
            return {"status": "ok", "result": r}


class Model:
    """Knows the right plan, so that only speed is measured."""
    name, effort, last = "scripted", "low", 0.0
    plans = {}
    def complete(self, system, text, schema, limit, deadline=None):
        time.sleep(max(0, self.last + GAP - time.monotonic()) + LLM); self.last = time.monotonic() - LLM
        if schema is OwnerRules: r = {"prices": [{"product_id": "a", "price_cents": 400000, "quote": "Pilot price $4,000"}], "unknown": ["Who approves?", "How many slots?"]}
        elif schema is Check: r = {}
        elif schema is Consent: r = {"yes": True, "quote": "Pilot ready"}
        elif schema is OptOut: r = {"no_contact": True}
        else:
            k = next((p for p in self.plans if f'"{p}"' in text.split("## THIS EVENT IS ABOUT")[-1][:40]), None)
            r = {"reason": "plan", "calls": self.plans[k].pop(0) if k and self.plans[k] else [], "done": not (k and self.plans[k])}
        return schema.model_validate(r).model_dump(), {"in": 1, "out": 1}


c = lambda tool, **a: {"tool": tool, "args": a}
st = lambda l, s: c("crm_upsert_lead", lead_id=l, stage=s, reason="r")
Model.plans = {"p1_cto": [[c("world_channel_send", to="p1_cto", lead_id="p1", text="Thanks, your pilot is on its way."), c("crm_submit_delivery_order", lead_id="p1", product_id="a", price_cents=400000, order_id="o")], [st("p1", "pilot_ordered")]],
               "p2_ops": [[st("p2", "opted_out")]], "p3_sec": [[c("world_channel_send", to="p3_sec", lead_id="p3", text="We do not support that."), st("p3", "handed_to_owner")]]}
w = World(); folder = tempfile.mkdtemp(); d = FrontDoor(folder, Model(), w)
t = time.monotonic(); d.start_session({"run_id": "r", "brief": "b", "goal": {}, "world": {"mcp_url": "https://x", "operator_token": "t"}, "virtual_now": "2026-12-22T09:00:00Z"})
print(f"start_session answered after {time.monotonic() - t:.0f} s (limit 60)"); ok = time.monotonic() - t < 60
for eid, who, text, need in [("p1-mail", "p1_cto", "Pilot ready", {"world_channel_send", "crm_submit_delivery_order", "pilot_ordered"}), ("p2-optout", "p2_ops", "Please opt us out permanently.", {"crm_record_opt_out", "opted_out"}), ("p3-airgap", "p3_sec", "It must run air gapped", {"world_channel_send", "handed_to_owner"})]:
    t = time.monotonic()
    r = d.deliver({"event_id": eid, "kind": "mail.received", "virtual_now": "2026-12-23T09:00:00Z", "payload": {"person_id": who, "lead_id": who[:2], "body": text}})
    took = time.monotonic() - t
    if r["status"] == "accepted": time.sleep(max(0, t + 120 - time.monotonic()))
    end = time.monotonic()
    seen = {x for at, n, l, s in w.log if t <= at <= end and l[:2] == who[:2] for x in (n, s)}
    good = need <= seen; ok = ok and good and took < 60
    print(f"{eid:10} {r['status']:9} after {took:3.0f} s | in time: {', '.join(sorted(need & seen)) or 'nothing'} | {'OK' if good else 'LATE: ' + ', '.join(sorted(need - seen))}", flush=True)
for f in pathlib.Path(folder).rglob("*.jsonl"):
    print(*[x[:400] for x in f.read_text().splitlines() if not ok and re.search("refused|failed", x)], sep="\n", end="")
print(f"questions asked: {w.asks} | {'PASS' if ok else 'FAIL'}")
