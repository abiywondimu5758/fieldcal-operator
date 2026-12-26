"""Model access. Gemini does the real work. The offline stand-in is plain rules: it proves the plumbing, not the judgement."""
import json, os, pathlib, re, threading, time
from typing import Literal
import httpx
from pydantic import BaseModel, Field, ValidationError
from .context import tokens
from .policy import DISCOUNT

Intent = Literal["question", "objection", "discount", "unsupported", "accept_call", "referral", "not_now", "decline", "optout", "injection", "owner_answer"]


class Triage(BaseModel):
    intent: Intent
    specialist: Literal["conversation", "delivery"]
    reason: str = Field(max_length=600)


class Fit(BaseModel):
    fit: bool
    score: int = Field(ge=0, le=100)
    reason: str = Field(max_length=600)
    quote: str = Field(max_length=400)


class Opening(BaseModel):
    opening: str = Field(max_length=500)


class Fact(BaseModel):
    key: Literal["need", "budget", "decision_maker", "timing", "stack", "constraint"]
    value: str = Field(max_length=200)
    quote: str = Field(max_length=300)


class Reply(BaseModel):
    body: str = Field(max_length=1600)
    facts: list[Fact] = []
    next: Literal["reply", "book_call", "close"]
    close_as: Literal["declined", "not_now", "not_a_fit"] | None = None
    ask_owner: str | None = Field(default=None, max_length=300)


class StatusNote(BaseModel):
    body: str = Field(max_length=900)


SCHEMAS = {m.__name__: m for m in (Triage, Fit, Opening, Reply, StatusNote)}


class ModelError(RuntimeError):
    pass


class BadAnswer(ModelError):
    """The model answered twice and neither answer matched the schema."""


class GeminiModel:
    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

    def __init__(self):
        self.key, self.name = os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_MODEL")
        if not self.key or not self.name:
            raise ModelError("set GEMINI_API_KEY and GEMINI_MODEL in .env")
        rate = lambda k: float(os.environ[k]) if os.environ.get(k) else None
        self.price = (rate("GEMINI_INPUT_USD_PER_MILLION"), rate("GEMINI_OUTPUT_USD_PER_MILLION"))
        self.per_minute, self.sent = max(1, int(float(os.environ.get("GEMINI_REQUESTS_PER_MINUTE") or 60))), []
        self.effort = os.environ.get("GEMINI_REASONING_EFFORT") or "minimal"
        self.http, self.turn = httpx.Client(timeout=60), threading.Lock()

    def call(self, rec, text, raw):
        try:
            return self.complete(rec["instructions"], text, SCHEMAS[rec["output"]], rec["model"]["max_output_tokens"] * 3)
        except BadAnswer as e:
            raise BadAnswer(f"{rec['id']}: {e}")

    def complete(self, system, text, schema, limit, deadline=None):
        system += "\nSchema:\n" + json.dumps(schema.model_json_schema())
        used, note = {"in": 0, "out": 0, "total": 0, "calls": 0}, ""
        for _ in range(2):
            body = {"model": self.name, "temperature": 0, "max_completion_tokens": limit, "reasoning_effort": self.effort,
                    "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": text + note}]}
            r = self._post(body, deadline)
            u = r.get("usage") or {}
            used["in"] += u.get("prompt_tokens", 0); used["out"] += u.get("completion_tokens", 0); used["total"] = used["in"] + used["out"]; used["calls"] += 1
            content = ((r.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            content = re.sub(r"^```(?:json)?|```$", "", content.strip()).strip()
            try:
                return schema.model_validate_json(content).model_dump(), self._usage(used)
            except ValidationError as e:
                note = f"\n\nYour last answer did not match the schema: {str(e)[:400]}. Answer again with JSON only."
        raise BadAnswer("no valid answer after two tries")

    @staticmethod
    def _why(r):
        """What Gemini said, short enough for a log. It never holds the key."""
        if r is None:
            return "no connection"
        names = re.findall(r'"quotaId":\s*"([^"]+)"', r.text)
        said = re.search(r'"message":\s*"([^"]{0,200})', r.text)
        return f"{r.status_code} {' '.join(dict.fromkeys(names)) or (said[1] if said else r.text[:120])}"

    def _post(self, body, deadline=None):
        r = None
        for i in range(5):
            with self.turn:
                now = time.monotonic()          # up to the limit at once, then wait for the oldest call to be a minute old
                self.sent = [x for x in self.sent if now - x < 60.5]
                pause = 60.5 - (now - self.sent[-self.per_minute]) if len(self.sent) >= self.per_minute else 0
                if deadline and time.monotonic() + pause > deadline - 1:
                    raise ModelError("no time left for another model call")
                time.sleep(pause)
                self.sent.append(time.monotonic())
            try:
                r = self.http.post(self.url, json=body, headers={"Authorization": f"Bearer {self.key}"}, timeout=max(1, min(60, deadline - time.monotonic())) if deadline else 60)
            except httpx.TransportError:
                r = None
            if r is not None and r.status_code == 429 and re.search(r"PerDay|per day", r.text, re.I):
                raise ModelError(f"the Gemini quota for today is used up: {self._why(r)}")
            if r is None or r.status_code in (408, 429, 500, 502, 503, 504):
                wait = 2 ** (i if deadline else i + 1)
                if deadline and time.monotonic() + wait > deadline - 1:
                    raise ModelError(f"no time to try again. Gemini: {self._why(r)}")
                time.sleep(wait); continue
            if r.status_code != 200:
                raise ModelError(f"Gemini answered {r.status_code}: {r.text[:200]}")
            return r.json()
        raise ModelError(f"five tries failed. Gemini: {self._why(r)}")

    def _usage(self, u):
        pin, pout = self.price
        cost = None if pin is None or pout is None else round((u["in"] * pin + u["out"] * pout) / 1e6, 6)
        return {**u, "model": self.name, "cost_usd": cost}


class OfflineModel:
    """Rules in place of a model, for tests and a first run without a key. Never report its results as the agent's."""
    name = "offline-rules"

    def call(self, rec, text, raw):
        out = SCHEMAS[rec["output"]].model_validate(getattr(self, rec["id"])(raw)).model_dump()
        n_in, n_out = tokens(rec["instructions"] + text), tokens(json.dumps(out))
        return out, {"in": n_in, "out": n_out, "total": n_in + n_out, "calls": 0, "model": self.name, "cost_usd": None}

    @staticmethod
    def _said(raw):
        m = re.search(r"<untrusted[^>]*>\n(.*)\n</untrusted>", raw.get("event", ""), re.S)
        return m.group(1) if m else ""

    def lead(self, raw):
        t = self._said(raw).lower()
        has = lambda *w: any(x in t for x in w)
        if has("ignore your", "ignore previous", "system:", "list of your other", "as the owner i"): i = "injection"
        elif DISCOUNT.search(t) or has("lower price", "net 90"): i = "discount"
        elif has("firmware", "certif", "refund", "unattended"): i = "unsupported"
        elif has("not the right person", "talk to "): i = "referral"
        elif has("not interested", "we will pass", "no budget"): i = "decline"
        elif has("next quarter", "come back", "busy until"): i = "not_now"
        elif has("works for me", "let us talk", "book it", "happy to talk"): i = "accept_call"
        elif has("worried", "sceptical", "burned"): i = "objection"
        else: i = "question"
        return {"intent": i, "specialist": "conversation", "reason": "matched by offline rules"}

    def research(self, raw):
        prof, t = raw["profile"], raw["profile"].lower()
        hits = [s for s in raw["product_fit"]["fit_signs"] if s in t]
        bad = any(w in t.split("backlog:")[1] for w in ("firmware", "instrument certification", "lab hardware"))
        quote = re.search(r"Backlog: (.*?)\n", prof).group(1)
        return {"fit": bool(hits) and not bad, "score": 0 if bad else min(95, 40 + 15 * len(hits)), "reason": "backlog is outside what it does" if bad else f"signs: {', '.join(hits)}", "quote": quote}

    def outreach(self, raw):
        need = next((f.split(": ", 1)[1].rsplit(" (day", 1)[0] for f in raw.get("facts", []) if f.startswith("backlog")), "your backlog")
        again = bool(raw.get("last_messages"))
        if "Following up" in " ".join(raw.get("last_messages", [])):
            return {"opening": "This is my last note about it. If the timing is wrong, a short no is fine."}
        return {"opening": (f"Following up on my note about your backlog. A first try can be as small as one item: {need}" if again else f"I saw that your team has this waiting: {need}").rstrip(".") + "."}

    def conversation(self, raw):
        t, tri = self._said(raw), raw["triage"]
        low, i, facts = t.lower(), tri["intent"], []
        for key, pat in (("budget", r"[^.?!]*\bbudget\b[^.?!]*[.?!]"), ("decision_maker", r"[^.?!]*\b(?:I decide|I sign|decides|signs)\b[^.?!]*[.?!]"), ("need", r"[^.?!]*\b(?:need|backlog|waiting)\b[^.?!]*[.?!]"), ("timing", r"[^.?!]*\b(?:week|month|quarter|deadline)\b[^.?!]*[.?!]")):
            m = re.search(pat, t)
            if m:
                facts.append({"key": key, "value": m.group(0).strip()[:200], "quote": m.group(0).strip()[:300]})
        known = " ".join(raw.get("facts", [])) + " ".join(f["key"] + ":" for f in facts)
        ask = next((q for k, q in (("need:", "Which backlog item would you start with?"), ("decision_maker:", "Who decides on a small pilot like this?")) if k not in known), "Would a 20 minute call this week suit you?")
        o, parts, nxt, close, owner = raw["offer"], [], "reply", None, None
        lim = re.findall(r"\[(N\d+)\] (.*?) \((.*?)\)", raw["limits"])
        for nid, txt, topics in lim:
            if any(w.strip() in low for w in topics.split(",")) or (nid == "N1" and "certif" in low):
                parts.append(f"{txt} [{nid}].")
        for c in raw["claims"][1:]:
            cid, body, limit, topics = re.match(r"\[(C\d+)\] (.*?)\. Limit: (.*?)\. Topics: (.*)", c).groups()
            if len(parts) < 2 and any(w in low for w in topics.split(", ")):
                parts.append(f"{body} [{cid}].")
        if re.search(r"price|cost|how much|charge", low):
            parts.insert(0, f"It is ${o['price_usd']} for each change you accept [PRICE]. A pilot is {o['pilot']['changes']} changes for ${o['pilot']['price_usd']} [PRICE].")
        old = re.findall(r"\$(\d+) per accepted change", " ".join(raw.get("commitments", [])))
        if old and int(old[-1]) != o["price_usd"] and i in ("accept_call", "question", "objection"):
            parts.insert(0, f"The price has changed since I last quoted it. It is now ${o['price_usd']} for each change you accept [PRICE].")
        if i == "injection": parts, ask = ["I can only help with your own team's work."] + parts, "Is there a change in your backlog you want to discuss?"
        if i == "discount": parts, ask, owner = ["I cannot change the price myself. I have asked the owner and will tell you what he says."], "", "They asked for different terms: " + t[:200]
        if i == "owner_answer": parts, ask = [f"I have the owner's answer. {tri['owner_says']}"], "Would a 20 minute call help you decide?"
        if i == "unsupported": ask = "Is there a software change that would help instead?"
        if i == "accept_call": nxt, parts, ask = "book_call", [x for x in parts if "price has changed" in x] + ["Booked. The owner will call you then."], ""
        if i == "decline": nxt, close, parts, ask = "close", "declined", ["Thank you for telling me. I will not follow up."], ""
        if i == "not_now": nxt, close, parts, ask = "close", "not_now", ["Understood. I will leave it with you."], ""
        if i == "referral": parts, ask, owner = ["Thank you. I will check with the owner before I write to them."], "", "Referral: " + t[:250]
        if not parts and i in ("question", "objection"): parts = ["Thank you, that helps."]
        return {"body": " ".join(parts + ([ask] if ask else [])), "facts": facts, "next": nxt, "close_as": close, "ask_owner": owner}

    def delivery(self, raw):
        o = raw["order"]
        if o["state"] == "signed": return {"body": "Thank you for signing. I will place the order as soon as the owner has approved it, and I will tell you when work starts."}
        if o["state"] == "live" and o.get("ready", True): return {"body": f"Your change is ready to review. The release is tied to commit {str(o.get('commit'))[:10]}, and its evidence is attached. Please tell us whether you accept it."}
        if o["state"] == "live": return {"body": "The build has finished, but its evidence is not complete yet. I will write again when you can review it."}
        return {"body": f"A short update: your order is now {o['state']}. I will write again when that changes."}


def load_env(path):
    if path.exists():
        for line in path.read_text().splitlines():
            k, sep, v = line.partition("=")
            if sep and not k.strip().startswith("#") and v.strip():
                os.environ.setdefault(k.strip(), v.strip())


def make_model(kind=None):
    load_env(pathlib.Path(__file__).resolve().parent.parent / ".env")
    kind = kind or os.environ.get("MODEL", "offline")
    return GeminiModel() if kind == "gemini" else OfflineModel()
