"""Context assembly. Each agent's record names its sources, budget and what is kept out. Nothing else gets in."""
import json


def tokens(text):
    return (len(text) + 3) // 4


class ContextBuilder:
    def __init__(self, registry, store, flags):
        self.r, self.s, self.f = registry, store, flags

    def build(self, agent, prospect, event, state):
        rec = self.r.agents[agent]
        budget, parts, log, raw = rec["context"]["budget_tokens"], [], [], {}
        for item in rec["context"]["items"]:
            data, origin = getattr(self, "_" + item["source"])(agent, prospect, event, state, item)
            if data in (None, [], {}, ""):
                continue
            text = f"## {item['source'].upper()}\n" + (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))
            parts.append((item, text))
            raw[item["source"]] = data
            log.append({"source": item["source"], "from": origin, "tokens": tokens(text), "pinned": item["pinned"], "kept": True})
        used = sum(l["tokens"] for l in log)
        # Drop unpinned items from the end first. A pinned item is never cut: if the pins alone are too big, the design is wrong.
        for i in range(len(parts) - 1, -1, -1):
            if used <= budget:
                break
            if not parts[i][0]["pinned"]:
                used -= log[i]["tokens"]
                log[i]["kept"] = False
        if used > budget:
            raise RuntimeError(f"{agent}: pinned context is {used} tokens, over its {budget} budget")
        text = "\n\n".join(p[1] for p, l in zip(parts, log) if l["kept"])
        return text, log, {k: v for k, v in raw.items() if any(l["source"] == k and l["kept"] for l in log)}

    # one function per source; each returns (data, where it came from)
    def _rules(self, agent, *_):
        return [f"{r['id']} {r['text']}" for r in self.r.rules_for(agent)], f"registry/owner.yaml v{self.r.owner['version']}"

    def _event(self, a, p, e, st, i):
        body = e["payload"].get("text", "")
        return f"{e['kind']} on day {e['day']}\n<untrusted from=\"{p['contact']}\">\n{body}\n</untrusted>", f"events/{e['id']}"

    def _prospect_card(self, a, p, *_):
        return {k: p[k] for k in ("company", "contact", "role", "team_size", "builds")}, "pipeline record"

    def _profile(self, a, p, *_):
        return f"<untrusted from=\"public profile\">\n{p['company']}, {p['team_size']} people. {p['builds']} Backlog: {p['backlog']}\n</untrusted>", "public profile"

    def _facts(self, a, p, *_):
        return [f"{m['key']}: {m['value']} (day {m['day']})" for m in self.s.recall("prospect", p["id"])], "memory/prospect"

    def _commitments(self, a, p, *_):
        return [f"{m['value']} (day {m['day']})" for m in self.s.recall("work", p["id"]) if m["key"].startswith("commitment")], "memory/work"

    def _last_messages(self, a, p, e, st, item):
        n = item.get("limit", 4)
        rows = self.s.q("SELECT direction,day,body,meta FROM messages WHERE prospect=? AND id!=? ORDER BY rowid DESC", p["id"], "in:" + e["id"])
        # a new contact at the same company has not read what we wrote to the old one
        start = next((i for i, m in enumerate(rows) if m["direction"] == "out" and json.loads(m["meta"]).get("to", p["email"]) != p["email"]), len(rows))
        rows = rows[:start][:n]
        return [("us" if m["direction"] == "out" else "them") + f" day {m['day']}: {m['body'][:600]}" for m in reversed(rows)], "messages"

    def _triage(self, a, p, e, st, i):
        return st.get("triage"), "lead agent"

    def _product_fit(self, *_):
        p = self.r.live_product()
        return {k: p[k] for k in ("name", "delivers", "for_whom", "fit_signs")}, f"registry/{p['id']} v{p['version']}"

    def _offer(self, *_):
        p = self.r.live_product()
        offer = p["offer"] if self.f["single_source"] else (self.s.flag("offer_copy") or p["offer"])
        return {"marker": "[PRICE]", **offer}, f"registry/{p['id']} v{p['version']}" if self.f["single_source"] else "cached copy"

    def _claims(self, *_):
        p = self.r.live_product()
        return [f"[ABOUT] {p['delivers']}"] + [f"[{c['id']}] {c['text']}. Limit: {c['limit']}. Topics: {', '.join(c['topics'])}" for c in p["claims"]], f"registry/{p['id']} v{p['version']}"

    def _limits(self, *_):
        p = self.r.live_product()
        return "DOES NOT: " + "; ".join(f"[{n['id']}] {n['text']} ({', '.join(n['topics'])})" for n in p["does_not"]), f"registry/{p['id']} v{p['version']}"

    def _order(self, a, p, e, st, i):
        return e["payload"].get("order"), "order_status"
