"""The simulated outside: mailbox, people, calendar and order channel. It has its own database and its own truth."""
import json, re, sqlite3
import yaml
from .registry import ROOT

DDL = """
CREATE TABLE IF NOT EXISTS mail(seq INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, prospect TEXT, addr TEXT, day INT, body TEXT);
CREATE TABLE IF NOT EXISTS replies(id TEXT PRIMARY KEY, prospect TEXT, due INT, text TEXT, copies INT DEFAULT 1, sent INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS people(id TEXT PRIMARY KEY, st TEXT);
CREATE TABLE IF NOT EXISTS calls(key TEXT PRIMARY KEY, prospect TEXT, day INT, held INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(order_id TEXT PRIMARY KEY, prospect TEXT, day INT, body TEXT);
"""


class World:
    def __init__(self, path, prospects=None, down_days=()):
        self.db = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(DDL)
        self.people = {p["id"]: p for p in (prospects or yaml.safe_load((ROOT / "market/prospects.yaml").read_text()))}
        self.down = set(down_days)
        for p in self.people:
            self.db.execute("INSERT OR IGNORE INTO people VALUES(?,?)", (p, json.dumps({"got": 0, "said": 0, "told": [], "booked": False, "gone": False, "referred": False})))

    def q(self, sql, *a):
        return [dict(r) for r in self.db.execute(sql, a)]

    PUBLIC = ("id", "company", "team_size", "contact", "role", "email", "builds", "backlog")

    def prospect(self, pid):
        """Only what a public profile shows. Budget, behaviour and the rest stay out of the agent's reach."""
        return {k: self.people[pid][k] for k in self.PUBLIC}

    def _state(self, pid, new=None):
        if new is None:
            return json.loads(self.q("SELECT st FROM people WHERE id=?", pid)[0]["st"])
        self.db.execute("UPDATE people SET st=? WHERE id=?", (json.dumps(new), pid))

    def send_mail(self, key, pid, addr, body, day):
        fresh = self.db.execute("INSERT OR IGNORE INTO mail(key,prospect,addr,day,body) VALUES(?,?,?,?,?)", (key, pid, addr, day, body)).rowcount == 1
        if fresh:
            self._react(pid, addr, body, day)
        return {"sent": True, "to": addr}

    def _reply(self, pid, due, text, copies=1):
        n = self.q("SELECT count(*) n FROM replies WHERE prospect=?", pid)[0]["n"]
        self.db.execute("INSERT INTO replies(id,prospect,due,text,copies) VALUES(?,?,?,?,?)", (f"reply:{pid}:{n + 1}", pid, due, text, copies))

    def _react(self, pid, addr, body, day):
        p, st = self.people[pid], self._state(pid)
        says = p["says"]
        if p.get("refer") and addr == p["refer"]["email"]:
            says = p["refer_says"]
            if not st["referred"]:
                st.update(referred=True, said=0)
        elif addr != p["email"] or st["referred"]:
            return
        st["got"] += 1
        if not st["gone"] and st["got"] >= p.get("answers_from", 1):
            told = []
            if st["said"] > 0:
                for topic, words in {"backlog": ("backlog", "start with"), "decide": ("who decides", "who signs", "decision", "decide"), "budget": ("budget", "set aside")}.items():
                    if topic not in st["told"] and any(w in body.lower() for w in words):
                        said = p["reveals"].get(topic) or ({"budget": "No fixed budget line, but a small amount is fine."}.get(topic) if p["decides"] else None)
                        if said:
                            told.append(said); st["told"].append(topic)
            asks_call = re.search(r"\bcall\b|\bspeak\b|\btalk\b", body, re.I)
            text = says[st["said"]] if st["said"] < len(says) else None
            if text and "{slot}" in text:
                if asks_call:
                    text = text.replace("{slot}", "Tomorrow"); st["booked"] = True; st["said"] += 1
                else:                       # not offered a call yet: answer what was asked and wait
                    text = None
            elif text and not (st["booked"]):
                st["said"] += 1
            else:
                text = None
            whole = " ".join(told + ([text] if text else []))
            if whole:
                lag = p["reply_lag"]
                self._reply(pid, day + lag, whole, 2 if p.get("duplicate_reply") else 1)
                if p["behaviour"] == "silent_returns" and st["said"] == 1:
                    self._reply(pid, day + lag + p["returns_after"], says[1]); st["said"] = 2
        self._state(pid, st)

    def book_call(self, key, pid, day):
        self.db.execute("INSERT OR IGNORE INTO calls(key,prospect,day) VALUES(?,?,?)", (key, pid, day))
        return {"booked": True, "day": day}

    def tick(self, day):
        """What reaches the operator today: replies (some twice) and the result of calls the owner held."""
        out = []
        for r in self.q("SELECT * FROM replies WHERE due<=? AND sent=0 ORDER BY due,id", day):
            self.db.execute("UPDATE replies SET sent=1 WHERE id=?", (r["id"],))
            out += [("reply.received", r["id"], r["prospect"], {"text": r["text"]})] * r["copies"]
        for c in self.q("SELECT * FROM calls WHERE day<=? AND held=0", day):
            self.db.execute("UPDATE calls SET held=1 WHERE key=?", (c["key"],))
            p = self.people[c["prospect"]]
            if p["behaviour"] == "changes_mind":
                self._reply(c["prospect"], day, p["says"][2])
                st = self._state(c["prospect"]); st["gone"] = True; self._state(c["prospect"], st)
                r = self.q("SELECT * FROM replies WHERE prospect=? ORDER BY rowid DESC LIMIT 1", c["prospect"])[0]
                self.db.execute("UPDATE replies SET sent=1 WHERE id=?", (r["id"],))
                out.append(("reply.received", r["id"], c["prospect"], {"text": r["text"]}))
            elif p["signs"]:
                out.append(("pilot.signed", "signed:" + c["prospect"], c["prospect"], {}))
        return out

    # The order channel uses the Factory contract v1 tool names and states. It is a stand-in, not the real harness.
    def submit_order(self, key, pid, a, day):
        self.db.execute("INSERT OR IGNORE INTO orders VALUES(?,?,?,?)", (key, pid, day, json.dumps(a)))
        return {"accepted": True, "order_id": key}

    def order_status(self, order_id, day):
        if day in self.down:
            raise ConnectionError("order service answered 503")
        o = self.q("SELECT * FROM orders WHERE order_id=?", order_id)[0]
        age = day - o["day"]
        state = "queued" if age < 1 else "building" if age < 2 else "testing" if age < 3 else "live" if age < 6 else "accepted"
        ready = state == "live" and age >= 4        # for a day the order says live while its release evidence is still missing
        out = {"order_id": order_id, "state": state}
        if state == "live":
            out["ready"] = ready
            if ready:
                out.update(commit=__import__("hashlib").sha1(order_id.encode()).hexdigest(), evidence="receipt.json")
        return out
