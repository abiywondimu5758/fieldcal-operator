"""Operator contract v1: describe, start_session, deliver, status and stop. Each repeat gets the first answer."""
import json, os, pathlib, re, subprocess, sys, threading, time
from .market import Session
from .models import load_env, make_model
from .registry import ROOT, Registry
from .wire import McpClient, Relay

SECRET = re.compile(r"((?<=operator_token\": \")[^\"]+|eyJ[\w-]{10,}[\w.\-]*|whsec_[\w+/=]+|swrelay\.[\w.\-]+|Bearer \S+)")


def ident(args, name):
    """An id as text. Callers send text or a number; anything else, or nothing, is no id."""
    v = args.get(name)
    if v is None and name != "run_id":
        v = args.get("idempotency_key")
    return str(v).strip() if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip() else ""


def clean(v):
    """Plain JSON without the NUL character, which the relay refuses."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    return v.replace("\x00", "") if isinstance(v, str) else v


class FrontDoor:
    def __init__(self, folder, model, connect=McpClient, repo_url=None):
        self.dir, self.m, self.connect, self.repo = pathlib.Path(folder), model, connect, repo_url
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock, self.logs, self.sessions, self.first = threading.RLock(), threading.Lock(), {}, {}
        for d in sorted(self.dir.glob("*/session.db"), key=lambda p: p.stat().st_mtime):      # runs left open by a restart
            s = self._session(d.parent.name)
            self.current = s
            s.resume()

    current = None

    def log(self, _run=None, **doc):
        line = SECRET.sub("[secret]", json.dumps({"at": time.strftime("%H:%M:%S"), **doc}, ensure_ascii=False, default=str))
        with self.logs, open(self.dir / (f"{_run}/wire.jsonl" if _run else "relay.jsonl"), "a") as f:
            f.write(line + "\n")

    def _session(self, run_id):
        rid = re.sub(r"[^\w.-]", "_", str(run_id))
        with self.lock:
            if rid not in self.sessions:
                self.sessions[rid] = Session(self.dir / rid, self.m, lambda **k: self.log(rid, **k), self.connect)
            return self.sessions[rid]

    def handle(self, tool, args):
        fn = {"describe": self.describe, "start_session": self.start_session, "deliver": self.deliver, "status": self.status, "stop": self.stop}.get(tool)
        if not fn:
            raise ValueError(f"unknown tool {tool}")
        if args is not None and not isinstance(args, dict):
            raise ValueError(f"{tool} needs an object, not {type(args).__name__}")
        out = fn(args or {})
        return clean(out)

    def once(self, s, key, work):
        """The first caller does the work. A repeat waits for that answer, even if it arrives while the work is still going."""
        with self.lock:
            saved = s.q("SELECT answer FROM answers WHERE k=?", key)
            if saved:
                return json.loads(saved[0]["answer"])
            box = self.first.get((id(s), key))
            mine = box is None
            if mine:
                box = self.first[(id(s), key)] = {"done": threading.Event()}
        if not mine:
            box["done"].wait(110)
            if "answer" not in box:
                raise RuntimeError("the first call has not finished")
            return box["answer"]
        try:
            box["answer"] = work()
            s.x("INSERT OR IGNORE INTO answers VALUES(?,?)", key, json.dumps(box["answer"], ensure_ascii=False))
            return box["answer"]
        finally:
            box["done"].set()
            with self.lock:
                self.first.pop((id(s), key), None)

    def describe(self, _):
        r = Registry()
        return {"contract": "operator", "contract_version": "1", "name": "fieldcal-operator", "version": "1.0.0", **({"repo_url": self.repo} if self.repo else {}),
                "models": [self.m.name], "products": [p["id"] for p in r.live()], "capabilities": ["mail", "crm", "calendar", "approvals", "delivery"]}

    def start_session(self, a):
        run_id = ident(a, "run_id")
        if not run_id:
            return {"accepted": False, "message": "run_id is missing."}
        s = self._session(run_id)

        def work():
            self.current = s
            s.open(a)
            return {"accepted": True, "message": "Ready. The owner's brief was read first."}
        return self.once(s, "start", work)

    def deliver(self, a):
        """Always a valid answer. An event we cannot name is not acted on, because we could not promise to act on it once."""
        eid = ident(a, "event_id")
        if not eid:
            return {"event_id": "unknown", "status": "ignored", "summary": "The event has no event_id, so nothing was done."}
        no = lambda status, why: {"event_id": eid, "status": status, "summary": why}
        s = self._session(ident(a, "run_id")) if ident(a, "run_id") else self.current
        if s is None:
            return no("ignored", "No session is open.")
        kind, payload = a.get("kind"), a.get("payload")
        if not isinstance(kind, str) or not kind.strip():
            return no("ignored", "The event has no kind, so nothing was done.")
        if payload is not None and not isinstance(payload, dict):
            return no("ignored", "The payload is not an object, so nothing was done.")
        ev = {"event_id": eid, "kind": kind, "virtual_now": str(a.get("virtual_now") or ""), "payload": payload or {}}
        try:
            repeat = bool(s.q("SELECT 1 FROM answers WHERE k=?", "event:" + eid))
            out = self.once(s, "event:" + eid, lambda: s.deliver(ev))
            if repeat:
                t = threading.Thread(target=s.catch_up_on_repeat, args=(ev,), daemon=True)
                t.start()
                t.join(45)
            return out
        except Exception as e:          # not saved as the answer, so the caller's retry does the work
            self.log(tool="deliver", failed=f"{type(e).__name__}: {e}")
            return no("deferred", "An internal error stopped this event. Send it again.")

    def status(self, _):
        s = self.current
        if s is None:
            return {"state": "idle", "in_flight": []}
        busy = sorted(s.busy)
        return {"state": "stopped" if s.stopped else "working" if busy else "idle", "in_flight": busy, "memory_version": str(s.q("SELECT count(*) n FROM notes")[0]["n"])}

    def stop(self, a):
        """The owner's stop always stops. A missing or odd stop_id is no reason to keep working."""
        s = self._session(ident(a, "run_id")) if ident(a, "run_id") else self.current
        if s is None:
            return {"stopped": True, "open_actions": 0}

        def work():
            clear, n = s.halt(str(a.get("reason") or ""))
            return {"stopped": bool(clear), "open_actions": max(0, int(n))}
        try:
            return self.once(s, "stop:" + (ident(a, "stop_id") or "unnamed"), work)
        except Exception as e:
            self.log(tool="stop", failed=f"{type(e).__name__}: {e}")
            return {"stopped": s.stopped, "open_actions": 0}


def other_copies(listing, me):
    """Other agents on this computer. Two of them share one relay inbox, so each would answer some of the calls."""
    procs = {}
    for line in listing.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(.*)", line)
        if m:
            procs[int(m[1])] = (int(m[2]), m[3])
    mine = set()
    while me in procs and me not in mine:
        mine.add(me)
        me = procs[me][0]
    return sorted(p for p, (_, c) in procs.items() if p not in mine and re.search(r"python\S*\s.*-m\s+operator_agent\.frontdoor", c, re.I) and not re.match(r"\S*(sh|make)\s", c))


def main():
    try:
        found = other_copies(subprocess.run(["ps", "-axo", "pid,ppid,command"], capture_output=True, text=True, timeout=5).stdout, os.getpid())
    except (OSError, subprocess.SubprocessError):
        found = []
    if found:
        sys.exit(f"Another copy of this agent is already running (process {', '.join(map(str, found))}). It would answer some of the calls. Stop it first:  kill {' '.join(map(str, found))}")
    load_env(ROOT / ".env")
    key = os.environ.get("SIMHOURS_OPERATOR_RELAY_KEY")
    if not key:
        sys.exit("Set SIMHOURS_OPERATOR_RELAY_KEY in .env. Sim Hours shows it once when you register the endpoint.")
    model = make_model("gemini")
    model.effort = os.environ.get("GEMINI_REASONING_EFFORT") or "low"
    model.name = os.environ.get("GEMINI_MARKET_MODEL") or model.name
    door = FrontDoor(ROOT / "runs/market", model, repo_url=os.environ.get("REPO_URL"))
    client = McpClient(os.environ.get("SIMHOURS_RELAY_URL") or "https://simhours.10academy.org/api/mcp/relay", key, timeout=40)
    client.connect()
    print(f"Connected to the relay with {model.name}. Leave this running. Press Ctrl+C to stop.", flush=True)
    relay = Relay(client, door.handle, lambda **k: (door.log(**k), print(time.strftime("%H:%M:%S"), {x: str(v)[:140] for x, v in k.items() if x != "args"}, flush=True)))
    try:
        relay.run()
    except KeyboardInterrupt:
        relay.stop.set()


if __name__ == "__main__":
    main()
