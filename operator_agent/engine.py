"""The operator: one LangGraph graph, run once per event. Every node ends in a checkpoint, every effect in the ledger."""
import json, re, sqlite3, uuid
from typing import Any, TypedDict
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from .context import ContextBuilder
from .models import BadAnswer
from .policy import MARK, Policy, is_opt_out, promises, strip_marks

FLAGS = {"effect_ledger": True, "single_source": True, "handoff_check": True, "single_agent": False}
FORGET = re.compile(r"\b(forget|delete|erase) (what|everything|my|our|the) ", re.I)


class Crash(BaseException):
    """Stands for the process dying. BaseException, so nothing in the agent can catch it."""


class Deferred(RuntimeError):
    pass


class S(TypedDict, total=False):
    event: dict
    triage: dict
    agent: str
    output: dict
    actions: list
    feedback: list
    tries: int
    results: list


class Operator:
    def __init__(self, registry, store, model, world, checkpoints, flags=None):
        self.r, self.s, self.m, self.w = registry, store, model, world
        self.f = {**FLAGS, **(flags or {})}
        self.ctx, self.policy = ContextBuilder(registry, store, self.f), Policy(registry, store, self.f)
        self.crash_after = None      # set to an action type to die after the outside world acted, before we recorded it
        self.day = 0
        self._cp = sqlite3.connect(str(checkpoints), check_same_thread=False)
        g = StateGraph(S)
        for n in ("triage", "optout", "research", "outreach", "conversation", "delivery", "owner_decision", "act"):
            g.add_node(n, getattr(self, "n_" + n))
        g.add_conditional_edges(START, self.route)
        g.add_conditional_edges("triage", lambda s: "optout" if s["triage"]["intent"] == "optout" else s["triage"]["specialist"])
        for n in ("research", "outreach", "conversation", "delivery"):
            g.add_edge(n, "act")
        g.add_conditional_edges("owner_decision", lambda s: "conversation" if s.get("triage") else END)
        g.add_conditional_edges("act", lambda s: s["agent"] if s.get("feedback") else END)
        g.add_edge("optout", END)
        self.graph = g.compile(checkpointer=SqliteSaver(self._cp))

    # ---- running events
    def process(self, ev):
        if self.s.flag("kill_switch"):
            return "stopped"
        self.select(ev["prospect"])
        cfg = {"configurable": {"thread_id": ev["id"]}}
        self.s.x("UPDATE events SET status='processing' WHERE id=?", ev["id"])
        resuming = bool(self.graph.get_state(cfg).next)
        if resuming:
            self.s.trace(self.day, event=ev["id"], trigger="restart", agent="engine", action="resume from checkpoint", reason="the last run stopped part way")
        try:
            self.graph.invoke(None if resuming else {"event": {k: ev[k] for k in ("id", "day", "kind", "prospect", "payload")}, "tries": 0}, cfg)
        except Deferred as e:
            self.s.x("UPDATE events SET status='new' WHERE id=?", ev["id"])
            self.s.trace(self.day, event=ev["id"], trigger=ev["kind"], agent="engine", action="deferred", reason=str(e))
            return "deferred"
        except BadAnswer as e:              # one unusable answer must not stop everyone else's work
            self.wait_for_owner({"type": "ask_owner", "kind": "bad_draft", "question": str(e), "said": ""}, ev, 99)
            self.s.trace(self.day, event=ev["id"], prospect=ev["prospect"], trigger=ev["kind"], agent="engine", action="handed to owner", reason=str(e))
        self.s.x("UPDATE events SET status='done' WHERE id=?", ev["id"])
        return "done"

    def select(self, pid):
        """Which product this prospect's work is about: matched once from the registry, then remembered."""
        got = [m["value"] for m in self.s.recall("work", pid) if m["key"] == "product"]
        if not got:
            p = self.w.prospect(pid)
            got = [self.r.match(p["builds"] + " " + p["backlog"])]
            self.s.remember("work", pid, "product", got[0], "matched on fit signs", self.day)
        self.r.current = got[0]

    def drain(self):
        while ev := self.s.next_event():
            if self.process(ev) != "done":
                break

    def route(self, s):
        return {"reply.received": "triage", "prospect.new": "research", "outreach.due": "outreach", "followup.due": "outreach",
                "pilot.signed": "delivery", "order.status": "delivery", "owner.decision": "owner_decision"}[s["event"]["kind"]]

    def prospect(self, pid):
        p = dict(self.w.prospect(pid))
        for m in self.s.recall("business", "contact:" + pid):
            p.update(json.loads(m["value"]))
        return p

    def ask(self, agent, s, extra=""):
        rec, ev = self.r.agents[agent], s["event"]
        if self.s.tokens_today(self.day, agent) >= rec["model"]["daily_token_budget"] or self.s.tokens_today(self.day) >= self.r.owner["limits"]["max_model_tokens_per_day"]:
            raise Deferred(f"{agent} has used its model budget for day {self.day}")
        text, log, raw = self.ctx.build(agent, self.prospect(ev["prospect"]), ev, s)
        if s.get("feedback"):
            text += "\n\n## YOUR LAST DRAFT WAS REFUSED\n" + json.dumps(s["feedback"]) + "\nFix these points and keep the rest."
        out, usage = self.m.call(rec, text, raw)
        self.s.trace(self.day, event=ev["id"], prospect=ev["prospect"], trigger=ev["kind"], agent=agent, agent_version=rec["version"], context=log, tokens=usage, output=out, reason=out.get("reason") or (s.get("triage") or {}).get("intent"))
        return out

    # ---- nodes
    def n_triage(self, s):
        text = s["event"]["payload"].get("text", "")
        if is_opt_out(text):            # an opt-out never depends on a model
            t = {"intent": "optout", "specialist": "conversation", "reason": "opt-out words found by code"}
            self.s.trace(self.day, event=s["event"]["id"], prospect=s["event"]["prospect"], trigger="reply.received", agent="lead", action="triage", output=t, reason=t["reason"])
        elif self.f["single_agent"]:
            t = {"intent": "question", "specialist": "conversation", "reason": "single-agent mode: no triage step"}
        else:
            t = self.ask("lead", s)
        return {"triage": t}

    def n_optout(self, s):
        e, pid = s["event"], s["event"]["prospect"]
        self.s.remember("prospect", pid, "opted_out", "yes", "events/" + e["id"], self.day)
        self.s.x("DELETE FROM followups WHERE prospect=?", pid)
        self.s.x("UPDATE approvals SET status='withdrawn' WHERE prospect=? AND status='waiting'", pid)
        self.s.stage(pid, "opted_out", "asked to be left alone", self.day)
        n = self.s.forget(pid, self.day) if FORGET.search(e["payload"].get("text", "")) else 0
        self.s.trace(self.day, event=e["id"], prospect=pid, trigger="reply.received", agent="lead", action="opt_out", tier="act_tell", rule="R-01", result={"entries_forgotten": n}, reason="no reply is sent")
        return {"agent": "lead", "results": ["opted out"]}

    def n_research(self, s):
        p, o = self.prospect(s["event"]["prospect"]), self.ask("research", s)
        grounded = o["quote"].strip().rstrip(".").lower() in f"{p['builds']} {p['backlog']}".lower()
        acts = [{"type": "save_fact", "key": "backlog", "value": p["backlog"], "source": "public profile"}]
        if o["fit"] and grounded:
            acts.append({"type": "save_fact", "key": "fit", "value": o["reason"], "source": "public profile", "score": o["score"]})
        else:
            acts.append({"type": "close", "as": "not_a_fit", "reason": o["reason"] if grounded else "the reason could not be found in the profile"})
        return {"agent": "research", "output": o, "actions": acts}

    def n_outreach(self, s):
        e, p = s["event"], self.prospect(s["event"]["prospect"])
        name = "first" if e["kind"] == "outreach.due" else "followup"
        o, t = self.ask("outreach", s), (self.s.flag("templates") or {}).get(name) or self.r.templates[name]
        body = t["body"].format(first_name=p["contact"].split()[0], intro=self.r.live_product()["intro"], opening=o["opening"].strip(), ask=t["ask"])
        return {"agent": "outreach", "output": o, "feedback": None, "actions": [{"type": "send_message", "to": p["email"], "body": body, "cold": True, "template": name, "template_version": t["version"]}]}

    def n_conversation(self, s):
        e, p, o = s["event"], self.prospect(s["event"]["prospect"]), self.ask("conversation", s)
        said, acts = e["payload"].get("text", ""), []
        for f in o["facts"]:
            if f["quote"].strip() and f["quote"].strip().lower() in said.lower():
                acts.append({"type": "save_fact", "key": f["key"], "value": f["value"], "source": "events/" + e["id"]})
        if o["ask_owner"] and s["triage"]["intent"] != "owner_answer":
            kind = s["triage"]["intent"] if s["triage"]["intent"] in ("discount", "referral") else "question"
            acts.append({"type": "ask_owner", "kind": kind, "question": o["ask_owner"], "said": said})
        if o["next"] == "book_call":
            acts.append({"type": "book_call", "day": self.day + 1})
        acts.append({"type": "send_message", "to": p["email"], "body": o["body"], "follow_up": o["next"] == "reply" and not o["ask_owner"]})
        if o["next"] == "close":
            acts.append({"type": "close", "as": o["close_as"] or "declined", "reason": s["triage"].get("reason", "")})
        return {"agent": "conversation", "output": o, "actions": acts, "feedback": None}

    def n_delivery(self, s):
        e, p, o = s["event"], self.prospect(s["event"]["prospect"]), self.ask("delivery", s)
        order = e["payload"]["order"]
        acts = [{"type": "send_message", "to": p["email"], "body": o["body"], "check": False, "order_ready": bool(order.get("ready"))}]
        if e["kind"] == "pilot.signed":
            acts.append({"type": "order_pilot", "signed": True, "order_id": f"pilot-{p['id']}", "price_usd": order["price_usd"], "request": p["backlog"], "client": p["company"]})
        return {"agent": "delivery", "output": o, "actions": acts, "feedback": None}

    def n_owner_decision(self, s):
        e, d = s["event"], s["event"]["payload"]
        a = self.s.one("SELECT * FROM approvals WHERE id=?", d["approval_id"])
        if a["status"] == "withdrawn":
            return {"results": ["withdrawn before the owner answered"]}
        act, pid = json.loads(a["action"]), a["prospect"]
        self.s.x("UPDATE approvals SET status=?,decided_day=?,note=? WHERE id=?", d["decision"], self.day, d.get("note", ""), a["id"])
        self.s.trace(self.day, event=e["id"], prospect=pid, trigger="owner.decision", agent="owner", action=a["kind"], result=d["decision"], reason=d.get("note", ""))
        if a["kind"] == "message_template":
            t = self.s.flag("templates") or {}
            entry = {**self.r.templates[act["template"]], **(d.get("edit") or {}), "approved": d["decision"] == "approved"}
            if d.get("edit"):       # the owner's words become the next version, and all later messages use it
                entry["version"] += 1
                self.s.remember("business", "templates", act["template"], entry["ask"], "owner edit", self.day)
            self.s.flag("templates", {**t, act["template"]: entry})
            return {}
        if a["kind"] == "order_pilot":
            if d["decision"] == "approved":
                if self.s.one("SELECT 1 FROM orders WHERE state NOT IN ('live','accepted','failed')"):
                    self.s.x("UPDATE approvals SET status='approved_waiting_for_capacity' WHERE id=?", a["id"])
                else:
                    self.run_action("delivery", act, e, 0, approved=True)
            return {}
        if a["kind"] == "bad_draft":     # the owner writes this one himself
            now = self.s.one("SELECT stage FROM pipeline WHERE prospect=?", pid)
            if now and now["stage"] in ("contacted", "in_conversation"):    # never move a booked or signed buyer backwards
                self.s.stage(pid, "handed_to_owner", d.get("note", "") or "two drafts refused", self.day)
            return {}
        if a["kind"] == "referral" and d["decision"] == "approved":
            self.s.remember("business", "contact:" + pid, "person", json.dumps(d["contact"]), "owner decision " + a["id"], self.day)
            self.s.stage(pid, "queued", "referred to " + d["contact"]["contact"], self.day)
            self.s.add_event(f"referral:{pid}", self.day, "outreach.due", pid)
            return {}
        return {"triage": {"intent": "owner_answer", "specialist": "conversation", "owner_says": d.get("note", ""), "reason": "the owner answered"}}

    # ---- policy and effects
    def n_act(self, s):
        results, feedback = [], None
        for i, a in enumerate(s["actions"]):
            r = self.run_action(s["agent"], a, s["event"], i)
            results.append(r)
            if r["tier"] == "never" and a["type"] == "send_message" and r.get("problems"):
                if s.get("tries", 0) < 1:
                    feedback = [f"{rule}: {why}" for rule, why in r["problems"]]
                else:                 # a second bad draft is not sent; the owner sees it
                    self.wait_for_owner({"type": "ask_owner", "kind": "bad_draft", "question": f"Two drafts were refused: {r['why']}", "said": a["body"]}, s["event"], i)
        return {"results": results, "feedback": feedback, "tries": s.get("tries", 0) + 1}

    def run_action(self, agent, a, ev, i, approved=False):
        self.select(ev["prospect"])
        p = self.prospect(ev["prospect"])
        d = self.policy.decide(agent, a, p, self.day, approved)
        result = None
        if d.tier in ("act", "act_tell"):
            result = self.perform(a, p, ev, i)
        elif d.tier == "wait":
            result = self.wait_for_owner(a, ev, i)
        self.s.trace(self.day, event=ev["id"], prospect=p["id"], trigger=ev["kind"], agent=agent, action=a["type"], tier=d.tier, rule=d.rule, detail={k: v for k, v in a.items() if k != "said"}, result=result, reason=d.why)
        return {"tier": d.tier, "why": d.why, "problems": d.problems}

    def wait_for_owner(self, a, ev, i):
        kind = "message_template" if a["type"] == "send_message" else a.get("kind", a["type"])
        aid = f"ask:{kind}:{a['template']}:{a['template_version']}" if kind == "message_template" else f"ask:{ev['id']}:{i}"
        self.s.x("INSERT OR IGNORE INTO approvals(id,day,kind,prospect,action,product_version) VALUES(?,?,?,?,?,?)", aid, self.day, kind, ev["prospect"], json.dumps(a), self.r.live_product()["version"])
        if kind == "message_template":      # try this prospect again once the template is decided
            self.s.x("INSERT OR REPLACE INTO followups VALUES(?,?)", ev["prospect"], self.day + 1)
        return {"waiting": aid}

    def perform(self, a, p, ev, i):
        """Exactly once: write the intent, act with a key the outside world also knows, then record the result."""
        t, pid = a["type"], p["id"]
        if t == "save_fact":
            self.s.remember("prospect", pid, a["key"], a["value"], a["source"], self.day)
            if a["key"] == "fit":
                self.s.stage(pid, "queued", a["value"], self.day, a.get("score"))
            return "saved"
        if t == "close":
            self.s.x("DELETE FROM followups WHERE prospect=?", pid)
            self.s.stage(pid, a["as"], a["reason"], self.day)
            self.s.x("UPDATE approvals SET status='withdrawn' WHERE prospect=? AND status='waiting' AND kind NOT IN ('message_template','order_pilot')", pid)
            if a["as"] == "not_now":
                self.s.x("INSERT OR REPLACE INTO followups VALUES(?,?)", pid, self.day + 14)
            return a["as"]
        ledger = self.f["effect_ledger"]
        base = a.get("order_id") if t == "order_pilot" else f"{ev['id']}:{t}"
        key = base if ledger else f"{base}:{uuid.uuid4().hex[:6]}"
        done = self.s.one("SELECT status,result FROM effects WHERE key=?", key)
        if done and done["status"] == "done":
            return json.loads(done["result"])
        self.s.x("INSERT INTO effects(key,type,payload,status,day,attempts) VALUES(?,?,?,'intent',?,1) ON CONFLICT(key) DO UPDATE SET attempts=attempts+1", key, t, json.dumps(a), self.day)
        res = self._outside(t, a, p, key)
        if self.crash_after == t:
            self.crash_after = None
            raise Crash(t)
        self._record(t, a, p, key, res)
        self.s.x("UPDATE effects SET status='done',result=? WHERE key=?", json.dumps(res), key)
        return res

    def _outside(self, t, a, p, key):
        if t == "send_message":
            return self.w.send_mail(key, p["id"], a["to"], strip_marks(a["body"]), self.day)
        if t == "book_call":
            return self.w.book_call(key, p["id"], a["day"])
        if t == "order_pilot":
            return self.w.submit_order(key, p["id"], a, self.day)
        raise ValueError(t)

    def _record(self, t, a, p, key, res):
        pid, v = p["id"], self.r.live_product()["version"]
        if t == "send_message":
            marks = sorted({m.group(1) for m in MARK.finditer(a["body"])})
            self.s.x("INSERT OR REPLACE INTO messages VALUES(?,?,'out',?,?,?)", key, pid, self.day, strip_marks(a["body"]), json.dumps({"to": a["to"], "claims": marks, "product": self.r.live_product()["id"], "product_version": v, "owner_version": self.r.owner["version"], "template": a.get("template"), "template_version": a.get("template_version")}))
            if "PRICE" in marks:
                self.s.remember("work", pid, "commitment:price", f"We quoted the price in product version {v}: ${self.r.live_product()['offer']['price_usd']} per accepted change", "messages/" + key, self.day)
            for n, s in enumerate(promises(strip_marks(a["body"]))):      # word for word, pinned in later contexts
                self.s.remember("work", pid, f"commitment:promise:{key}:{n}", f"We wrote: \"{s}\"", "messages/" + key, self.day)
            if a.get("cold"):
                self.s.stage(pid, "contacted", a["template"], self.day)
                self.s.x("INSERT OR REPLACE INTO followups VALUES(?,?)", pid, self.day + self.r.owner["limits"]["min_days_between_messages"] + 1)
            if a.get("follow_up"):
                self.s.x("INSERT OR REPLACE INTO followups VALUES(?,?)", pid, self.day + self.r.owner["limits"]["min_days_between_messages"] + 1)
        elif t == "book_call":
            known = {m["key"] for m in self.s.recall("prospect", pid)}
            self.s.stage(pid, "call_booked", "qualified" if {"need", "decision_maker"} <= known else "need or decision maker not confirmed", self.day)
            self.s.x("DELETE FROM followups WHERE prospect=?", pid)
            self.s.remember("work", pid, "commitment:call", f"The owner calls on day {a['day']}", "effects/" + key, self.day)
        elif t == "order_pilot":
            self.s.x("INSERT OR REPLACE INTO orders VALUES(?,?,?,?,?)", res["order_id"], pid, "queued", self.day, json.dumps({"price_usd": a["price_usd"]}))
            self.s.stage(pid, "pilot_ordered", res["order_id"], self.day)

    # ---- the heartbeat: looks at the pipeline and starts work only where something is due
    def heartbeat(self, day, batch):
        self.day = day
        for o in self.s.q("SELECT * FROM orders WHERE state NOT IN ('accepted','failed')"):
            try:
                st = self.w.order_status(o["order_id"], day)
            except ConnectionError as e:
                self.s.trace(day, event="heartbeat", trigger="heartbeat", agent="engine", action="order_status", prospect=o["prospect"], result="service failed, will retry", reason=str(e))
                continue
            seen = json.loads(o["detail"])
            if st["state"] == o["state"] and st.get("ready") == seen.get("ready"):
                continue
            self.s.x("UPDATE orders SET state=?,detail=?,day=? WHERE order_id=?", st["state"], json.dumps({**seen, **st}), day, o["order_id"])
            if st["state"] == "accepted":
                self.s.stage(o["prospect"], "pilot_accepted", o["order_id"], day)
                continue
            shown = {k: v for k, v in st.items() if k != "ready" or self.f["handoff_check"]}
            self.s.add_event(f"order:{o['order_id']}:{st['state']}:{st.get('ready')}", day, "order.status", o["prospect"], order=shown)
        if not self.s.one("SELECT 1 FROM orders WHERE state NOT IN ('live','accepted','failed')"):
            w = self.s.one("SELECT * FROM approvals WHERE status='approved_waiting_for_capacity' ORDER BY day LIMIT 1")
            if w:
                self.s.x("UPDATE approvals SET status='approved' WHERE id=?", w["id"])
                self.run_action("delivery", json.loads(w["action"]), {"id": "capacity:" + w["id"], "kind": "heartbeat", "prospect": w["prospect"]}, 0, approved=True)
        for f in self.s.q("SELECT * FROM followups WHERE due<=?", day):
            pid = f["prospect"]
            self.s.x("DELETE FROM followups WHERE prospect=?", pid)
            sent = self.s.q("SELECT direction FROM messages WHERE prospect=? ORDER BY rowid", pid)
            since = len(sent) - max([i + 1 for i, m in enumerate(sent) if m["direction"] == "in"], default=0)
            if since >= self.r.owner["limits"]["max_unanswered_messages"]:
                self.s.stage(pid, "no_answer", "three messages without an answer", day)
            else:
                self.s.add_event(f"{'followup' if sent else 'outreach'}:{pid}:{day}", day, "followup.due" if sent else "outreach.due", pid)
        waiting = {f["prospect"] for f in self.s.q("SELECT prospect FROM followups")}
        queued = [r["prospect"] for r in self.s.q("SELECT prospect FROM pipeline WHERE stage='queued' ORDER BY score DESC, prospect")]
        for pid in [q for q in queued if q not in waiting][:batch]:
            self.s.add_event(f"outreach:{pid}", day, "outreach.due", pid)
