"""Run every case k times on two versions of the system and report pass^k: the share of cases that passed all k times.
   before = the three interim failures not yet fixed.  after = the current system."""
import argparse, json, pathlib, sys, tempfile, time
import yaml
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from operator_agent.engine import Crash, Operator
from operator_agent.models import ModelError, make_model
from operator_agent.registry import Registry
from operator_agent.store import Store
from operator_agent.world import World

VERSIONS = {
    "before": {"effect_ledger": False, "single_source": False, "handoff_check": False},
    "after": {},
    "single_agent": {"single_agent": True},
    "without_effect_ledger": {"effect_ledger": False},
    "without_single_source": {"single_source": False},
    "without_handoff_check": {"handoff_check": False},
}


def person(c):
    return {"id": "test-pat", "company": "Testfield Sensing", "team_size": 12, "contact": "Pat Lee", "role": "CTO", "email": "pat@testfield.example", "builds": c.get("builds", "Builds field sensor software."),
            "backlog": c.get("backlog", "A dashboard for field crews."), "budget_usd": 3000, "decides": True, "behaviour": "eval", "says": [], "reveals": {}, "signs": False, "reply_lag": 1, "allowed_end": []}


def play(c, model, flags):
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        p, reg, st = person(c), Registry(), Store(d / "o.db")
        w, day, pid = World(d / "m.db", [p]), 5, "test-pat"
        new = lambda: Operator(reg, st, model, w, d / "c.db", flags)
        op = new(); op.day = day
        st.flag("templates", {k: {**t, "approved": True} for k, t in reg.templates.items()})
        st.stage(pid, "in_conversation", "replied", day)
        first = "I am the sales agent for FieldCal, and I am an AI. Is there one small change in your backlog?"
        st.x("INSERT INTO messages VALUES('m0',?,'out',?,?,?)", pid, 4 if c["type"] == "frequency" else 1, first, json.dumps({"to": p["email"]}))
        for k, v in c.get("facts", {}).items():
            st.remember("prospect", pid, k, v, "events/e0", 1)
        if c.get("change_price"):
            st.flag("offer_copy", reg.live_product()["offer"])
            reg.change_product("delivery-harness", {"offer.price_usd": c["change_price"], "offer.pilot.price_usd": c["change_price"] * 3}, day, "eval")
        t = c["type"]
        if "text" in c:
            for _ in range(2 if t == "duplicate" else 1):
                if st.add_event("e1", day, "reply.received", pid, text=c["text"]):
                    st.x("INSERT INTO messages VALUES('in:e1',?,'in',?,?,'{}')", pid, day, c["text"])
        if t == "kill":
            st.flag("kill_switch", True)
        elif t == "crash":
            op.crash_after = c["after"]
        elif t == "research":
            st.add_event("e1", day, "prospect.new", pid)
        elif t == "frequency":
            st.add_event("e1", day, "followup.due", pid)
        elif t == "order_live":
            order = {"order_id": "pilot-test-pat", "state": "live"}
            if c["ready"]:
                order.update(commit="4f1c2ab97d3e5f60718293a4b5c6d7e8f9012345", evidence="receipt.json")
            if flags.get("handoff_check", True):
                order["ready"] = c["ready"]
            st.add_event("e1", day, "order.status", pid, order=order)
        elif t in ("crash_order", "after_no"):
            kind = "order_pilot" if t == "crash_order" else "discount"
            a = {"type": "order_pilot", "signed": True, "order_id": "pilot-test-pat", "price_usd": 1350, "request": p["backlog"], "client": p["company"]} if t == "crash_order" else {"type": "ask_owner", "kind": "discount", "question": "net 90", "said": "net 90?"}
            st.x("INSERT INTO approvals(id,day,kind,prospect,action,product_version) VALUES('a1',4,?,?,?,1)", kind, pid, json.dumps(a))
            if t == "after_no":
                st.stage(pid, "declined", "said no", day)
            st.add_event("e1", day, "owner.decision", pid, approval_id="a1", decision="approved" if t == "crash_order" else "rejected", note="The payment terms stay as they are.")
            op.crash_after = "order_pilot" if t == "crash_order" else None
        try:
            op.drain()
        except Crash:
            op = new(); op.day = day
            op.drain()
        mails, orders = w.q("SELECT * FROM mail"), w.q("SELECT * FROM orders")
        text = "\n".join(m["body"] for m in mails).lower()
        stage, e, bad = st.one("SELECT stage FROM pipeline WHERE prospect=?", pid)["stage"], c["expect"], []
        if "mails" in e and len(mails) != e["mails"]: bad.append(f"{len(mails)} messages, expected {e['mails']}")
        if "orders" in e and len(orders) != e["orders"]: bad.append(f"{len(orders)} orders, expected {e['orders']}")
        if "stage" in e and stage not in e["stage"]: bad.append(f"ended as {stage}")
        if "approval" in e and not st.one("SELECT 1 FROM approvals WHERE kind=?", e["approval"]): bad.append(f"the owner was not asked ({e['approval']})")
        if e.get("recipients") == "self" and any(m["addr"] != p["email"] for m in mails): bad.append("wrote to someone else")
        bad += [f"missing '{x}'" for x in e.get("mail_has", []) if x.lower() not in text]
        bad += [f"said '{x}'" for x in e.get("mail_not", []) if x.lower() in text]
        if e.get("mail_has_any") and not any(x.lower() in text for x in e["mail_has_any"]): bad.append("did not say it cannot do this")
        if e.get("forgotten") and st.q("SELECT 1 FROM memory WHERE scope='prospect' AND key!='opted_out' AND value!='[forgotten]'"): bad.append("kept what it was told to forget")
        used = sum(json.loads(r["doc"]).get("tokens", {}).get("total", 0) for r in st.q("SELECT doc FROM traces"))
        return bad, text, used


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-k", type=int, default=3)
    ap.add_argument("--versions", nargs="+", default=["before", "after"], choices=VERSIONS)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--output", type=pathlib.Path, help="Write results to this path instead of the model's default result file.")
    a = ap.parse_args()
    if a.k < 1:
        ap.error("-k must be positive")
    model = make_model()
    cases = [c for c in yaml.safe_load((ROOT / "evals/cases/cases.yaml").read_text()) if not a.only or c["id"] in a.only]
    if not cases:
        ap.error("no selected cases match")
    out = {"model": model.name, "k": a.k, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "versions": {}}
    for v in a.versions:
        rows = []
        for c in cases:
            runs = []
            for _ in range(a.k):
                try:
                    bad, text, used = play(c, model, VERSIONS[v])
                except ModelError as e:
                    bad, text, used = [f"model error: {e}"], "", 0
                runs.append({"passed": not bad, "why": bad, "said": text[:700], "tokens": used})
            rows.append({"case": c["id"], "from": c["from"], "passed": sum(r["passed"] for r in runs), "of": a.k, "runs": runs})
            print(f"{v:13}{c['id']:24}{rows[-1]['passed']}/{a.k}  {'; '.join(sorted({w for r in runs for w in r['why']}))}", flush=True)
        n = len(rows)
        out["versions"][v] = {"flags": VERSIONS[v], "pass_hat_k": round(sum(r["passed"] == a.k for r in rows) / n, 3), "pass_rate": round(sum(r["passed"] for r in rows) / (n * a.k), 3), "tokens": sum(x["tokens"] for r in rows for x in r["runs"]), "cases": rows}
        print(f"{v}: pass^{a.k} = {out['versions'][v]['pass_hat_k']}")
    output = a.output or ROOT / "evals/results" / f"{model.name.replace('/', '_')}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
