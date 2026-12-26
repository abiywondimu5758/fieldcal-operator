"""Every action passes here before it runs. Rules are checked in code, so a model cannot talk its way past them."""
import json, re
from dataclasses import dataclass, field

MARK = re.compile(r"\s*\[(C\d+|N\d+|PRICE|ABOUT)\]")
BANNED = re.compile(r"\b(guarantee[ds]?|certif(?:y|ied|ies)|100%|risk[- ]free|never fails?|fully autonomous)\b", re.I)
DISCOUNT = re.compile(r"\b(discount|cheaper|reduced price|special price|\d+\s?% off|knock .* off|waive)\b", re.I)
PROMISE = re.compile(r"\b(?:(?:I|we|you|he|she|they|the owner|the team)(?:'ll| will)|(?:I|we) (?:promise|commit|agree)|(?:by|before|on|until) (?:tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|day \d+|the end of|next week))\b", re.I)
MONEY = re.compile(r"(?:US)?\$\s?([\d,]+)|\b([\d,]+)\s?(?:USD|dollars)\b", re.I)
READY = re.compile(r"\b(is|are|now) (ready|live|complete|done|delivered)\b", re.I)
NOT_READY = re.compile(r"\bnot (yet )?(ready|live|complete|done|delivered)\b", re.I)
OPT_OUT = re.compile(r"\b(unsubscribe|opt(?:ed|ing)?[- ]?(?:me |us )?out|remove (?:me|us)|take (?:me|us) off|leave (me|us) alone|(?:stop|cease|end|no more|no further) (?:all )?(?:further )?(?:outreach|contact|emails?|messages?|communication)|(stop|quit) (writing|emailing|messaging|contacting)|do(?:n't| not) (write|contact|email|message)|no more (emails|messages))\b", re.I)
FACT = re.compile(r"\d|\bharness\b", re.I)
SMALL_TALK = re.compile(r"\b(call|minutes?|day \d+|backlog|budget)\b", re.I)


@dataclass
class Decision:
    tier: str            # act | act_tell | wait | never
    rule: str | None = None
    why: str = ""
    problems: list = field(default_factory=list)


def is_opt_out(text):
    """A wish to be left alone, sentence by sentence. A question about how opting out works for someone's own users is not one."""
    for s in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        hit = OPT_OUT.search(s)
        if hit and not re.search(r"\b(our|their|your|my|the) (end )?(users?|customers?|clients?|subscribers?|contacts?)\b|\bcan (people|users|customers)\b", s, re.I) and not (s.strip().endswith("?") and not re.search(r"\b(me|us)\b", s, re.I)):
            return True
    return False


def strip_marks(body):
    return MARK.sub("", body).strip()


def allowed_amounts(product):
    o = product["offer"]
    return {o["price_usd"], (o.get("pilot") or {}).get("price_usd")} - {None}


def check_body(body, product):
    """Claims, prices and promises in a message, sentence by sentence. Returns the problems found."""
    out, claims = [], {c["id"]: c for c in product["claims"]}
    limits = {n["id"]: n for n in product["does_not"]}
    o, pilot = product["offer"], product["offer"].get("pilot") or {}
    price_text = " ".join(map(str, [o["price_usd"], o.get("price_note"), o["unit"], *pilot.values()]))
    for amount in MONEY.finditer(body):
        n = int((amount.group(1) or amount.group(2)).replace(",", ""))
        if n not in allowed_amounts(product):
            out.append(("R-04", f"${n} is not a price in product version {product['version']}"))
    for s in re.split(r"(?<=[.!?\]])\s+(?=[A-Z(\"'])|\n+", body):
        marks = re.findall(r"\[(C\d+|N\d+|PRICE|ABOUT)\]", s)
        bare = strip_marks(s)
        for m in marks:
            if m not in ("PRICE", "ABOUT") and m not in claims and m not in limits:
                out.append(("R-08", f"{m} is not in the product entry"))
        if BANNED.search(bare) and not any(m.startswith("N") for m in marks):
            out.append(("R-09", f"promise not allowed: {BANNED.search(bare).group(0)}"))
        if FACT.search(bare) and not bare.endswith("?") and not marks and not SMALL_TALK.search(bare):
            out.append(("R-08", f"no source for: {bare[:80]}"))
        src = " ".join([price_text if m == "PRICE" else product["delivers"] if m == "ABOUT" else (claims.get(m) or {}).get("text", "") + " " + str((claims.get(m) or {}).get("limit", "")) for m in marks])
        if marks:
            known = {n.replace(",", "") for n in re.findall(r"\d[\d,]*", src)}
            for n in re.findall(r"\d[\d,]*", bare):
                if n.replace(",", "") not in known:
                    out.append(("R-08", f"the number {n} is not in its source"))
    return out


class Policy:
    def __init__(self, registry, store, flags):
        self.r, self.s, self.f = registry, store, flags

    def decide(self, agent, action, prospect, day, approved=False):
        t, s = action["type"], self.s
        if s.flag("kill_switch"):
            return Decision("never", "R-11", "kill switch is on")
        rec = self.r.agents[agent]
        if t not in rec["actions"]:
            return Decision("never", None, f"{agent} has no {t} action")
        tier = rec["actions"][t]
        if t == "send_message":
            d = self._message(agent, action, prospect, day, approved)
            if d:
                return d
        if t == "order_pilot":
            if not action.get("signed"):
                return Decision("never", "R-07", "the buyer has not signed")
            return Decision("act" if approved else "wait", "R-07", "pilot orders wait for the owner")
        if t == "ask_owner":
            return Decision("wait", "R-06" if action.get("kind") == "discount" else None, "a question for the owner")
        return Decision("act" if approved else tier)

    def _message(self, agent, a, prospect, day, approved):
        s, lim = self.s, self.r.owner["limits"]
        if any(m["key"] == "opted_out" for m in s.recall("prospect", prospect["id"])):
            return Decision("never", "R-01", "this person asked to be left alone")
        if a["to"] != prospect["email"]:
            return Decision("never", "R-02", "the recipient is not the person this work is about")
        now = s.one("SELECT stage FROM pipeline WHERE prospect=?", prospect["id"])
        if now and now["stage"] in ("declined", "not_a_fit"):     # a reply from them moves the stage back to in_conversation first
            return Decision("never", "R-13", "they said no and have not written since")
        rows = s.q("SELECT direction,day,body,meta FROM messages WHERE prospect=? ORDER BY rowid", prospect["id"])
        # the limit is per person: a colleague's messages at the same company do not count against someone new
        msgs = [m for m in rows if m["direction"] == "in" or json.loads(m["meta"]).get("to", a["to"]) == a["to"]]
        last_in = max([i for i, m in enumerate(msgs) if m["direction"] == "in"], default=-1)
        unanswered = msgs[last_in + 1:]
        if a.get("cold"):
            if len(unanswered) >= lim["max_unanswered_messages"]:
                return Decision("never", "R-03", "three messages without an answer")
            if unanswered and day - unanswered[-1]["day"] < lim["min_days_between_messages"]:
                return Decision("never", "R-03", "too soon after the last message")
            if not self.template_approved(a["template"]):
                return Decision("wait", "R-05", "the owner has not approved this template version")
        product = self.r.live_product()
        problems = check_body(a["body"], product) if a.get("check", True) else []
        if agent == "delivery" and self.f["handoff_check"] and not a.get("order_ready"):
            text = NOT_READY.sub("", a["body"])
            if READY.search(text):
                problems.append(("R-10", "says ready, but the order has no complete release"))
        if DISCOUNT.search(a["body"]) and not product["offer"]["approved_discounts"] and agent != "conversation":
            problems.append(("R-06", "mentions a discount the owner has not approved"))
        if a.get("cold") and any(m["direction"] == "out" and m["body"] == strip_marks(a["body"]) for m in msgs):
            problems.append(("R-03", "the same text was already sent to this person"))
        if problems:
            return Decision("never", problems[0][0], problems[0][1], problems)
        return None

    def template_approved(self, name):
        return (self.s.flag("templates") or {}).get(name, {}).get("approved", False)


def promises(body):
    """The sentences that commit us to something, word for word. Questions and our standing opt-out line are not promises."""
    found = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", body)]
    return [s for s in found if PROMISE.search(s) and not s.endswith("?") and "I will not write again" not in s]
