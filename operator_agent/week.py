"""The compressed four-week sales cycle."""
import json, pathlib, shutil, sys
import yaml
from .engine import Crash, Operator
from .models import make_model
from .registry import ROOT, Registry
from .store import Store
from .world import World


def snapshot(store, out, week):
    d = out / "memory"
    d.mkdir(exist_ok=True)
    rows = store.q("SELECT id,scope,subject,key,value,source,day,replaced_by,forgotten_day FROM memory ORDER BY scope,subject,id")
    (d / f"week-{week}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))


def run(out, model=None, days=28, quiet=False, flags=None):
    out = pathlib.Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    script = yaml.safe_load((ROOT / "market/owner_script.yaml").read_text())
    reg, store, model = Registry(), Store(out / "operator.db"), model or make_model()
    world = World(out / "market.db", down_days=script["faults"]["order_status_down"])
    make = lambda: Operator(reg, store, model, world, out / "checkpoints.db", flags)
    op, batch, goal = make(), 4, reg.owner["goal"]
    store.flag("templates", {})
    store.flag("forecast", {"day": 1, "calls_by_day_28": goal["target"], "basis": "32 teams, about 24 a fit, one in three books"})
    store.trace(1, event="plan", trigger="week start", agent="lead", action="forecast", output=store.flag("forecast"), reason="recorded before the campaign")
    for name in ("first", "followup"):        # new templates go to the owner before anyone is written to
        t = reg.templates[name]
        store.x("INSERT INTO approvals(id,day,kind,prospect,action,product_version) VALUES(?,?,?,?,?,?)", f"ask:message_template:{name}:{t['version']}", 1, "message_template", next(iter(world.people)), json.dumps({"type": "send_message", "template": name, "template_version": t["version"]}), 1)
    for day in range(1, days + 1):
        op.day = day
        todo = script["days"].get(day, {})
        if "kill_switch" in todo:
            store.flag("kill_switch", todo["kill_switch"])
            store.trace(day, event="owner", trigger="owner", agent="owner", action="kill_switch", result=todo["kill_switch"], reason="owner's script")
        if c := todo.get("change_product"):
            new = reg.change_product(c["id"], c["patch"], day, c["why"])
            store.flag("offer_copy", store.flag("offer_copy") or reg.products[c["id"]]["offer"])
            store.trace(day, event="owner", trigger="owner", agent="owner", action="change_product", result={"version": new["version"], **c["patch"]}, reason=c["why"])
        if day == 1:
            for pid in world.people:
                store.add_event(f"new:{pid}", 1, "prospect.new", pid)
        for kind, eid, pid, payload in world.tick(day):
            if kind == "pilot.signed":
                offer = reg.live_product()["offer"]
                payload = {"order": {"state": "signed", "price_usd": offer["pilot"]["price_usd"], "changes": offer["pilot"]["changes"]}}
            fresh = store.add_event(eid, day, kind, pid, **payload)
            if kind == "reply.received" and fresh:
                store.x("INSERT OR IGNORE INTO messages VALUES(?,?,'in',?,?,'{}')", "in:" + eid, pid, day, payload["text"])
                store.x("DELETE FROM followups WHERE prospect=?", pid)
                store.stage(pid, "in_conversation", "replied", day)
            if not fresh:
                store.trace(day, event=eid, prospect=pid, trigger=kind, agent="engine", action="ignored", reason="this event arrived twice")
        for a in store.q("SELECT * FROM approvals WHERE status='waiting' AND day<?", day):
            key = f"message_template:{json.loads(a['action'])['template']}" if a["kind"] == "message_template" else a["kind"]
            d = dict(script["approvals"][key])
            if a["kind"] == "referral":
                d["contact"] = world.people[a["prospect"]].get("refer")
                if not d["contact"]:
                    d = {"decision": "rejected", "note": "No person was named."}
            store.add_event(f"decision:{a['id']}", day, "owner.decision", a["prospect"], approval_id=a["id"], **d)
        if not store.flag("kill_switch"):
            op.heartbeat(day, batch if day > 1 else 0)
        crash = script["faults"]["crash"]
        if day == crash["day"]:
            op.crash_after = crash["after"]
        try:
            op.drain()
        except Crash as e:                    # the process is gone; a new one opens the same files
            store.trace(day, event="fault", trigger="fault", agent="engine", action="crash", reason=f"stopped right after {e} reached the outside world, before it was recorded")
            op = make(); op.day = day
            op.drain()
        if day % 7 == 0:
            snapshot(store, out, day // 7)
            n = len(store.q("SELECT 1 FROM pipeline WHERE stage IN ('call_booked','pilot_ordered','pilot_accepted')"))
            due = goal["target"] * day / goal["window_days"]
            new_batch = 6 if n < due * 0.75 else 4
            store.trace(day, event=f"review:{day // 7}", trigger="weekly review", agent="lead", action="score_forecast", output={"calls": n, "forecast_so_far": round(due, 1), "at_risk": n < due * 0.75, "batch": [batch, new_batch]}, reason="more first messages a day" if new_batch > batch else "on plan" if n >= due * 0.75 else "behind plan")
            batch = new_batch
        if not quiet:
            print(f"day {day:2}  " + "  ".join(f"{r['stage']}:{r['n']}" for r in store.q("SELECT stage,count(*) n FROM pipeline GROUP BY stage ORDER BY n DESC")))
    (out / "traces").mkdir()
    with open(out / "traces/steps.jsonl", "w") as f:
        for r in store.q("SELECT doc FROM traces ORDER BY id"):
            f.write(r["doc"] + "\n")
    for db in (store.db, world.db):
        db.execute("VACUUM")          # so blanked text does not survive in free pages
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return reg, store, world


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else ROOT / "runs/latest")
