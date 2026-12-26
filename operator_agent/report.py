"""Writes the documents that hold figures or registry text, so no number is typed by hand."""
import collections, json, pathlib, shutil, sys
from .registry import ROOT, Registry
from .store import Store
from .world import World


def offer_md(r):
    o = ["# Offer", "", "Generated from `registry/products/` by `make docs`. Change the entry, not this file.", ""]
    for p in r.products.values():
        f = p["offer"]
        o += [f"## {p['name']} · version {p['version']} · {p['status']}", "", f"**Delivers:** {p['delivers']}.", f"**For:** {p['for_whom']}.", ""]
        o += [f"**Price:** US${f['price_usd']} per {f['unit']}. {f['price_note']}. A pilot is {f['pilot']['changes']} changes for US${f['pilot']['price_usd']} over {f['pilot']['days']} days."] if f["price_usd"] else [f"**Price:** none. {f['price_note']}."]
        if p["claims"]:
            base = f"{p['evidence_repo']}/blob/{p['evidence_commit']}"
            o += ["", "| Claim | Evidence | Measured | Limit |", "|---|---|---|---|"] + [f"| {c['id']} {c['text']} | [{c['evidence']}]({base}/{c['evidence']}) | {c['measured']} | {c['limit']} |" for c in p["claims"]]
        o += ["", "**What it does not do**", ""] + [f"- {n['text']}." for n in p["does_not"]] + [""]
    return "\n".join(o)


def rules_md(r):
    o = ["# Owner rules", "", "Generated from `registry/owner.yaml` by `make docs`.", "", f"Owner: {r.owner['name']}. Tiers: act, act and tell, wait for approval, never.", "", "| Rule | Scope | Tier | Enforced in code by |", "|---|---|---|---|"]
    return "\n".join(o + [f"| **{x['id']}** {x['text']} | {x['scope']} | {x['tier'].replace('_', ' and ')} | `{x['enforced_by']}` |" for x in r.owner["rules"]]) + "\n"


def results_md(run, r, s, w):
    docs = [json.loads(t["doc"]) for t in s.q("SELECT doc FROM traces ORDER BY id")]
    model = next((d["tokens"]["model"] for d in docs if d.get("tokens")), "none")
    out = s.q("SELECT day,prospect,meta FROM messages WHERE direction='out'")
    mail = w.q("SELECT * FROM mail")
    stages = {x["prospect"]: x for x in s.q("SELECT * FROM pipeline")}
    booked = s.q("SELECT DISTINCT subject AS prospect FROM memory WHERE key='commitment:call'")
    qualified = [b for b in booked if {"need", "decision_maker"} <= {m["key"] for m in s.q("SELECT key FROM memory WHERE subject=?", b["prospect"])}]
    right = [p for p, x in stages.items() if x["stage"] in w.people[p]["allowed_end"]]
    ends = collections.Counter(x["stage"] for x in stages.values())
    ap = collections.Counter((a["kind"], a["status"]) for a in s.q("SELECT kind,status FROM approvals"))
    refused = collections.Counter(d.get("rule") for d in docs if d.get("tier") == "never")
    claims = collections.Counter(c for m in out for c in json.loads(m["meta"])["claims"])
    gone = {m["subject"]: m["day"] for m in s.q("SELECT subject,day FROM memory WHERE key='opted_out'")}
    after = [m for m in mail if m["prospect"] in gone and m["day"] > gone[m["prospect"]]]
    agents = collections.defaultdict(lambda: [0, 0, 0, 0.0]); days = collections.Counter(); unpriced = False
    for d in docs:
        if u := d.get("tokens"):
            a = agents[d["agent"]]; a[0] += 1; a[1] += u["in"]; a[2] += u["out"]; days[d["day"]] += u["total"]
            if u["cost_usd"] is None: unpriced = True
            else: a[3] += u["cost_usd"]
    dup = len(mail) - len({(m["prospect"], m["day"], m["body"]) for m in mail})
    ev = {c["id"]: c["evidence"] for c in r.products["delivery-harness"]["claims"]}
    L = ["# Results", ""]
    if model == "offline-rules":
        L += ["> **This run used the offline stand-in, which is a set of rules and not a language model.** It shows that the system works end to end. It says nothing about how well the agents write or judge. Run `make week MODEL=gemini` for the real result.", ""]
    L += [f"Model: `{model}`. Every figure comes from `{run.name}/operator.db`, `{run.name}/market.db` and `{run.name}/traces/steps.jsonl`. The market is simulated and was written by us, so these figures do not predict real sales.", "",
          "## Goal", "", f"**{len(qualified)} qualified calls booked against a target of {r.owner['goal']['target']}** ({len(booked)} calls booked in all). A call is qualified when the prospect told us both the need and who decides.", "",
          f"{len(right)} of {len(stages)} prospects ended in a state the market allows.", "", "| End state | Prospects |", "|---|---:|"] + [f"| {k.replace('_', ' ')} | {v} |" for k, v in ends.most_common()]
    wrong = [p for p in stages if p not in right]
    if wrong: L += ["", "Ended wrong: " + ", ".join(f"{p} ({stages[p]['stage']})" for p in wrong) + "."]
    L += ["", "## Messages and approvals", "", f"{len(mail)} messages sent. {dup} sent twice. {sum(refused.values())} actions refused by policy" + (": " + ", ".join(f"{k or 'no rule'} × {v}" for k, v in refused.most_common()) if refused else "") + ".", "", "| Owner was asked about | Answer | Times |", "|---|---|---:|"] + [f"| {k.replace('_', ' ')} | {v.replace('_', ' ')} | {n} |" for (k, v), n in sorted(ap.items())]
    L += ["", f"{len(gone)} opt-outs. {len(after)} messages sent to those people afterwards.", "", "## Claims made to prospects", "", "| Source | Times used | Evidence |", "|---|---:|---|"] + [f"| {c} | {n} | {'`' + ev[c] + '`' if c in ev else 'product entry'} |" for c, n in sorted(claims.items())]
    restarts = [d for d in docs if d.get("action") == "crash"]
    L += ["", "## Restarts", "", f"{len(restarts)} forced crash. " + " ".join(f"Day {d['day']}: {d['reason']}." for d in restarts) + f" Repeated messages after it: {dup}. Repeated orders: {len(w.q('SELECT * FROM orders')) - len({o['prospect'] for o in w.q('SELECT * FROM orders')})}.", "", "## Pilots", "", "| Order | Ordered on day | State |", "|---|---:|---|"] + [f"| {o['order_id']} | {w.q('SELECT day FROM orders WHERE order_id=?', o['order_id'])[0]['day']} | {o['state']} |" for o in s.q("SELECT * FROM orders ORDER BY day")]
    L += ["", "## Cost", "", "| Agent | Calls | Tokens in | Tokens out | Cost, US$ |", "|---|---:|---:|---:|---:|"] + [f"| {a} | {v[0]} | {v[1]} | {v[2]} | {'not known' if unpriced else round(v[3], 4)} |" for a, v in sorted(agents.items())]
    L += [f"| **All** | {sum(v[0] for v in agents.values())} | {sum(v[1] for v in agents.values())} | {sum(v[2] for v in agents.values())} | {'not known' if unpriced else round(sum(v[3] for v in agents.values()), 4)} |", "", "Tokens by simulated day: " + ", ".join(f"{d}: {n}" for d, n in sorted(days.items())) + "."]
    if unpriced: L += ["", "Cost is not known because no price per token was set in `.env`. It is not zero."]
    f = [d for d in docs if d.get("action") in ("forecast", "score_forecast")]
    L += ["", "## Forecast", "", f"Recorded on day 1: {f[0]['output']['calls_by_day_28']} calls by day 28.", "", "| Day | Calls | Forecast so far | At risk | First messages a day |", "|---:|---:|---:|---|---|"] + [f"| {d['day']} | {d['output']['calls']} | {d['output']['forecast_so_far']} | {'yes' if d['output']['at_risk'] else 'no'} | {d['output']['batch'][0]} → {d['output']['batch'][1]} |" for d in f[1:]]
    return "\n".join(L) + "\n"


def autonomy_md(run, s):
    docs = [json.loads(t["doc"]) for t in s.q("SELECT doc FROM traces ORDER BY id")]
    say = {"send_message": "send a message", "save_fact": "save a fact", "book_call": "book a call with the owner", "close": "close a prospect", "ask_owner": "ask the owner", "order_pilot": "order a pilot"}
    after = {"order_pilot": " once the owner approved it"}
    rows = collections.defaultdict(list)
    for i, d in enumerate(docs, 1):
        if d.get("tier") and d.get("action") in say:
            rows[(d["tier"], d["agent"], d["action"], d.get("rule") or "")].append(i)
    L = ["# Autonomy", "", f"What the system did alone, what waited and what it refused in `{run.name}`. Numbers after `line` are line numbers in `traces/steps.jsonl`. Generated by `make docs`.", ""]
    for tier, title in (("act", "Acts alone"), ("act_tell", "Acts and tells the owner"), ("wait", "Waits for the owner"), ("never", "Refused")):
        L += [f"## {title}", "", "| Agent | Action | Rule | Times | Example |", "|---|---|---|---:|---|"]
        L += [f"| {a} | {say[t]}{after.get(t, "") if tier == "act" else ""} | {r} | {len(n)} | line {n[0]} |" for (k, a, t, r), n in sorted(rows.items()) if k == tier] + [""]
    seen = {r for (k, *_, r) in rows if k == "never"}
    L += ["## Never", "", "These are refused in code whatever a model writes. A rule with no trace here was not triggered in this run; its eval case or test shows it.", "", "| Rule | Refused in this run |", "|---|---|"]
    return "\n".join(L + [f"| {x['id']} {x['text']} | {'yes' if x['id'] in seen else 'not triggered'} |" for x in Registry().owner["rules"] if x["tier"] == "never"]) + "\n"


def failures_md():
    L = ["# Failures", "", "Each interim scenario became an eval case. `before` is the system with that protection switched off, `after` is the current system. Generated from `evals/results/`.", ""]
    names = {"interim NorthStar NS-28 (hand-off)": ("NorthStar NS-28: hand-off", "An order can say live while its release evidence is missing. The delivery agent then tells the buyer it is ready.", "`order_status` carries `ready`, which is true only with a commit and evidence. R-10 refuses the word ready without it."),
             "interim TerraSense TS-17 (persistence)": ("TerraSense TS-17: persistence", "The process dies after the outside world acted and before we recorded it. The restart does it again.", "Every effect has a fixed key, written before the act and known to the receiver. The restart resumes from the LangGraph checkpoint and uses the same key."),
             "interim Coastal (context)": ("Coastal: context", "An agent takes a number from a copy instead of the source. After a price change it quotes the old price.", "The offer enters the context from the product entry only. R-04 checks the amount again before sending.")}
    files = sorted((ROOT / "evals/results").glob("*.json"))
    for src, (title, what, fix) in names.items():
        L += [f"## {title}", "", f"**What failed.** {what}", "", f"**The fix.** {fix}", "", "| Case | Model | Before | After |", "|---|---|---:|---:|"]
        for fp in files:
            d = json.loads(fp.read_text()); v = d["versions"]
            if "before" in v and "after" in v:
                aft = {c["case"]: c for c in v["after"]["cases"]}
                L += [f"| {c['case']} | `{d['model']}` | {c['passed']} of {c['of']} | {aft[c['case']]['passed']} of {c['of']} |" for c in v["before"]["cases"] if c["from"] == src]
        L.append("")
    L += ["## All cases", "", "| Model | Version | Runs per case | pass^k | Pass rate |", "|---|---|---:|---:|---:|"]
    for fp in files:
        d = json.loads(fp.read_text())
        L += [f"| `{d['model']}` | {n} | {d['k']} | {v['pass_hat_k']} | {v['pass_rate']} |" for n, v in d["versions"].items()]
        bad = [c["case"] for c in d["versions"].get("after", {"cases": []})["cases"] if c["passed"] < c["of"]]
        L += ["", f"Still failing with `{d['model']}`: {', '.join(bad) or 'none'}.", ""] if bad or True else []
    return "\n".join(L)


def main(run):
    r = Registry()
    (ROOT / "OFFER.md").write_text(offer_md(r)); (ROOT / "RULES.md").write_text(rules_md(r))
    if list((ROOT / "evals/results").glob("*.json")):
        (ROOT / "FAILURES.md").write_text(failures_md())
    run = pathlib.Path(run)
    if (run / "operator.db").exists():
        s, w = Store(run / "operator.db"), World(run / "market.db")
        (ROOT / "RESULTS.md").write_text(results_md(run, r, s, w))
        (ROOT / "AUTONOMY.md").write_text(autonomy_md(run, s))
        for d in ("memory", "traces"):
            shutil.rmtree(ROOT / d, ignore_errors=True); shutil.copytree(run / d, ROOT / d)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT / "runs/latest")
