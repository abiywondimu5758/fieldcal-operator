# Context architecture

`operator_agent/context.py` builds every context from the agent's record. Each item is traced with its source and size, so `traces/steps.jsonl` shows exactly what an agent saw.

| Agent | Sees, in this order | Budget, tokens | Kept out | May write |
|---|---|---:|---|---|
| Lead | rules, the event, prospect card, product limits | 1,800 | offer, price, history, other prospects | nothing but its routing |
| Research | rules, public profile, fit signs, limits | 1,800 | price, messages, other prospects | prospect facts |
| Outreach | rules, prospect card, facts, last 3 messages | 1,800 | price, results, fit score, other prospects | nothing but the message |
| Conversation | rules, event, triage, prospect card, commitments, offer, claims, limits, facts, last 4 messages | 3,200 | other prospects, fit score, the owner's limits | prospect facts, commitments |
| Delivery | rules, order, prospect card, commitments | 1,500 | price talks, claims, other orders | nothing but the note |

Sizes are estimated at four characters a token. The provider's own counts are in the traces beside them.

## One source for each shared fact

| Fact | Lives in | Reaches agents by |
|---|---|---|
| Price, pilot, claims, limits | the product entry | `offer`, `claims`, `limits` |
| Owner's rules | `registry/owner.yaml` | `rules` |
| What a prospect told us | memory, prospect scope | `facts` |
| What we promised | memory, work scope | `commitments` |
| State of an order | `order_status` | `order` |

A number in a message is checked against its source again before it is sent.

## Memory

Three scopes: **prospect**, **work** and **business**. Each entry keeps its source, its day and the entry that replaced it. Nothing is overwritten.

A fact from a reply is saved only if the agent quotes the words, and code finds that quote in the reply.

When someone asks to be forgotten, the values, the stored messages and the event text are blanked. The opt-out stays, because without it we would write again. LangGraph's checkpoint file still holds the earlier text: see `CLAIMS.md`.

## When a context is too big

Items are dropped from the end, never the pinned ones. Older messages go first. **Commitments are pinned and stored apart from the messages**: the quoted price, the booked call, and each sentence we sent that makes a promise, word for word. Dropping history does not drop them. Code finds the promises by their words, such as "we will" or "by Friday", so a promise worded another way can be missed. If the pinned items alone pass the budget, the run stops with an error, because cutting a rule silently would be worse.

We do not summarize old messages with a model. The facts and commitments already hold what matters, and a summary could change a promise.

## The market week

This path has one agent and no fixed token budget. Each step gets the goal, the owner's current prices and rules, the leads, the people, the do-not-contact list and the approvals. Then come our promises and the facts kept, in full, and the last messages. All three are grouped by person. A reply sees only its own person and company. A tick sees everyone, with the last two messages each.

## Untrusted text

Anything a prospect wrote sits between `<untrusted>` tags, and the base instructions say to treat it as data. We do not rely on that. The recipient comes from the work and not from the text, tiers are set in code, and prices are checked against the entry.
