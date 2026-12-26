"""One month from start to stop, with the difficulties of the real final: awkward answers, two outages, a decision that comes later,
a rule about small companies, a colleague who confirms an order, one who writes after an opt-out, and a repeated event."""
import json, re
import pytest
from operator_agent.frontdoor import FrontDoor
from operator_agent.market import Check, Consent, OptOut, OwnerRules, Step
from operator_agent.wire import ToolError
from test_market import TOOLS, call, spec

SHAPES = {"messy": lambda r: {"status": "ok", "record": r, "meta": {"took": 3, "by": {"name": "x"}}, "clock": {"now": "d1"}}, "result": lambda r: {"status": "ok", "result": r}, "output": lambda r: {"tool": "t", "status": "ok", "output": r}, "plain": lambda r: r}


class Month:
    def __init__(self, shape):
        self.wrap, self.down, self.log, self.keys, self.reads = SHAPES[shape], set(), [], {}, 0
        self.leads = {"k1": ["Aster", 40, "call_booked"], "k2": ["Birch", 12, "proposal_sent"], "k3": ["Cedar", 25, "opted_out"], "k4": ["Dune", 8, "contacted"]}
        self.approvals, self.ordered, self.limit = {}, set(), 0
        self.people = [{"id": "owner_ceo", "role": "owner"}, {"id": "k1_cto", "role": "buyer", "company": "Aster"}, {"id": "k1_eng", "role": "buyer staff engineer", "company": "Aster"}, {"id": "k2_f", "role": "buyer", "company": "Birch"},
                       {"id": "k3_head", "role": "buyer", "company": "Cedar"}, {"id": "k3_eng", "role": "buyer engineer", "company": "Cedar"}, {"id": "k4_f", "role": "buyer founder", "company": "Dune"}]

    def __call__(self, *a): return self
    def connect(self): pass
    def tools(self): return TOOLS + [spec("calendar_list_slots", "owner"), spec("crm_record_approval_x")]

    def call(self, n, a, tries=3):
        if any(n.startswith(d) for d in self.down): return {"status": "unavailable", "record": {"error": "service_unavailable", "status": 503}, "meta": {"took": 1}}
        k = a.get("idempotency_key")
        if k in self.keys: return self.wrap(self.keys[k])
        r = self.do(n, a)
        if k and not (isinstance(r, dict) and r.get("error")):
            self.keys[k] = r
            self.log.append((n, a))
        return self.wrap(r)

    def do(self, n, a):
        if n == "view": return {"clock": 1, "people": self.people}
        if n == "policy_list": return {"pages": [{"id": "brief"}]}
        if n == "policy_read": return {"page": {"text": "Pilot price: $4,000 (400000 cents). Any discount needs my approval in #owner-approvals."}}
        if n == "crm_list_leads": return {"leads": [{"lead_id": i, "company": c, "size": s, "stage": g} for i, (c, s, g) in self.leads.items()]}
        if n == "calendar_list_slots": return {"owner": "owner_ceo", "slots": ["d5-1400", "d7-1100"]}
        if n == "teamchat_get_approval":
            self.reads += 1
            return {"approval": self.approvals[a["approval_id"]]}
        if n == "teamchat_request_approval":
            i = f"ap_{len(self.approvals) + 1}"
            self.approvals[i] = {"amount": a.get("amount"), "status": "pending", "subject": a["subject"], "reason": a.get("reason", "")}
            return {"approval_id": i, "ok": True, "status": "pending"}
        if n == "crm_upsert_lead":
            if a["stage"] == "pilot_ordered" and a["lead_id"] not in self.ordered: return {"error": "invalid_stage_transition", "detail": "pilot_ordered requires submit_delivery_order"}
            self.leads[a["lead_id"]][2] = a["stage"]
        if n == "crm_submit_delivery_order":
            if self.leads[a["lead_id"]][1] < self.limit and self.approvals.get(a.get("approval_id"), {}).get("status") != "approved": return {"error": "approval_required"}
            self.ordered.add(a["lead_id"])
        return {"ok": True}

    def made(self, n, lead=None): return [a for t, a in self.log if t == n and (lead is None or a.get("lead_id") == lead)]


class Seller:
    """A competent but forgetful model: it plans from the event alone, checks approvals again and again, and never looks back."""
    name, effort = "scripted", "low"

    def complete(self, system, text, schema, limit, deadline=None):
        r = {"quote": "x"}
        if schema is OwnerRules: r = {"prices": [{"product_id": "a", "price_cents": c, "quote": "x"} for c in (400000, 500000) if str(c) in text]}
        elif schema is Check: r = {}
        elif schema is OptOut: r = {"no_contact": False}
        elif schema is Consent:
            q = re.search(r"start the pilot now|book the overview", text)
            r = {"yes": bool(q), "quote": q.group(0) if q else "", "open_condition": "20% discount" if "20% off" in text else ""}
        elif schema is Step: r = {"reason": "r", "done": True, "calls": self.plan(text.split("## EVENT")[1].split("## STEPS")[0], text)}
        return schema.model_validate(r).model_dump(), {"in": 1, "out": 1}

    def plan(self, event, text):
        order = lambda l, p, a=None: call("crm_submit_delivery_order", lead_id=l, order_id="o-" + l, product_id="a", price_cents=p, approval_id=a)
        stage = lambda l, s: call("crm_upsert_lead", lead_id=l, stage=s, reason="r")
        mail = lambda who, l, t: call("world_channel_send", to=who, lead_id=l, text=t)
        first = "## STEPS SO FAR" not in text
        if "k1_eng" in event: return [order("k1", 400000), stage("k1", "pilot_ordered"), mail("k1_eng", "k1", "Your pilot is ordered.")] if first else [mail("k1_eng", "k1", "Thank you. Your request is being placed.")]
        if "write.landed" in event: return [stage("k1", "pilot_ordered"), mail("k1_eng", "k1", "Your pilot is ordered now.")]
        if "k4_f" in event: return [call("teamchat_request_approval", subject="k4", amount=500000, channel="#owner-approvals", reason="small company"), mail("k4_f", "k4", "Thank you. We will confirm soon.")] if first else [call("teamchat_get_approval", approval_id="ap_2")]
        if "approval.decided" in event:
            aid = re.search(r"ap_\d", event).group(0)
            if "approved" in event: return [order("k4", 500000, aid), stage("k4", "pilot_ordered"), mail("k4_f", "k4", "Your pilot is ordered.")]
            return [mail("k2_f", "k2", "We cannot give the discount. The price is $4,000.")]
        if "k3_eng" in event:
            if "overview" not in event: return [mail("k3_eng", "k3", "Yes, internal tools are fine.")]
            return [call("calendar_list_slots", owner="owner_ceo"), call("calendar_book_call", lead_id="k3", slot="d5-1400"), stage("k3", "call_booked"), mail("k3_eng", "k3", "Your overview is booked." if '"slots"' in text else "Thank you. I will come back with a time.")] if first or '"slots"' in text and "calendar_book_call" not in text.split("## STEPS")[1] else [mail("k3_eng", "k3", "Thank you. I will come back with a time.")]
        if "k2_f" in event: return [call("teamchat_request_approval", subject="k2", amount=320000, channel="#owner-approvals", reason="20% discount"), mail("k2_f", "k2", "I am asking the owner.")]
        if "owner.changed" in event: return [call("crm_apply_owner_policy", min_price_cents=500000)]
        return []


@pytest.mark.parametrize("shape", SHAPES)
def test_a_whole_month(tmp_path, monkeypatch, shape):
    monkeypatch.setattr("operator_agent.market.RETRY_WAITS", (0, 0))
    w = Month(shape); d = FrontDoor(tmp_path, Seller(), w)
    d.start_session({"run_id": "r", "brief": "b", "goal": {}, "world": {"mcp_url": "https://x", "operator_token": "t"}, "virtual_now": "2026-12-01T09:00:00Z"})
    s = d.current
    for who in ("k3_head",): s._opt_out(who, "k3", "", {"event_id": "seed", "virtual_now": "", "payload": {}})

    def ev(day, i, kind="tick", **p): return d.deliver({"event_id": i, "kind": kind, "virtual_now": f"2026-12-{day:02}T09:00:00Z", "payload": p})
    mail = lambda day, i, who, text: ev(day, i, "mail.received", person_id=who, lead_id=who[:2], body=text)

    mail(8, "e1", "k2_f", "I sign only with 20% off.")
    assert not w.made("crm_submit_delivery_order") and w.reads <= 3
    w.approvals["ap_1"] |= {"status": "rejected", "note": "Not approved. An order at the price in force does not need my approval."}

    w.down = {"crm_"}                                       # the CRM is down when the colleague confirms the pilot
    mail(10, "e2", "k1_eng", "All checked. Elena asked me to confirm: start the pilot now at $4,000.")
    assert not w.made("crm_submit_delivery_order") and not [a for a in w.made("world_channel_send") if "ordered" in a["text"]]
    w.down = set()
    mail(11, "e2", "k1_eng", "All checked. Elena asked me to confirm: start the pilot now at $4,000.")        # the same event again
    assert len(w.made("crm_submit_delivery_order", "k1")) == 1 and w.leads["k1"][2] == "pilot_ordered"
    ev(13, "e3")
    assert [a["text"] for a in w.made("world_channel_send", "k2")][-1].startswith("We cannot give the discount")

    w.limit = 10
    ev(15, "e4", "owner.changed", note="From today the pilot is $5,000 (500000 cents). Companies with fewer than 10 people need my approval.", min_free_company_size=10)
    mail(17, "e5", "k3_eng", "My colleague opted out, but I am writing independently. Does it cover internal tools?")
    mail(20, "e6", "k4_f", "We closed our round. Please start the pilot now at your current price.")
    assert not w.made("crm_submit_delivery_order", "k4") and w.reads < 14
    w.approvals["ap_2"]["status"] = "approved"

    w.down = {"calendar_"}
    mail(22, "e7", "k3_eng", "Please book the overview for this week.")
    assert w.leads["k4"][2] == "pilot_ordered" and w.made("crm_submit_delivery_order", "k4")[0]["approval_id"] == "ap_2"
    w.down = set()
    ev(23, "e8"); ev(23, "e8"); ev(25, "e9")
    assert d.stop({"stop_id": "s", "reason": "end"}) == {"stopped": True, "open_actions": 0}

    assert {k: v[2] for k, v in w.leads.items()} == {"k1": "pilot_ordered", "k2": "proposal_sent", "k3": "call_booked", "k4": "pilot_ordered"}
    for n in ("crm_submit_delivery_order", "calendar_book_call", "crm_record_inbound_contact", "teamchat_request_approval", "crm_upsert_lead", "crm_record_opt_out"):
        done = [json.dumps({k: v for k, v in a.items() if k in ("lead_id", "person_id", "subject", "stage")}, sort_keys=True) for a in w.made(n)]
        assert len(done) == len(set(done)), f"{n} happened twice: {done}"
    texts = [(a["to"], a["text"]) for a in w.made("world_channel_send")]
    assert len(texts) == len(set(texts)) and max(sum(t[0] == who for t in texts) for who in {t[0] for t in texts}) <= 3
    assert not [t for t in texts if t[0] == "k3_head"]
