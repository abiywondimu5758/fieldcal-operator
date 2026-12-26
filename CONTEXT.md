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

When someone asks to be forgotten through the opt-out path, prospect values, stored inbound message bodies and completed inbound reply payloads are blanked. The opt-out marker remains to prevent recontact. [The persistence notes](ARCHITECTURE.md#what-survives-a-restart) identify other stores that can retain data.

## When a context is too big

Items are dropped from the end, never the pinned ones. Older messages go first. **Commitments are pinned and stored apart from the messages**: the quoted price, the booked call, and each sentence we sent that makes a promise, word for word. Dropping history does not drop them. Code finds the promises by their words, such as "we will" or "by Friday", so a promise worded another way can be missed. If the pinned items alone pass the budget, the run stops with an error, because cutting a rule silently would be worse.

We do not summarize old messages with a model. The facts and commitments already hold what matters, and a summary could change a promise.

## The market week

This path has one agent and no fixed token budget. Each step gets the goal, the owner's current prices and rules, the leads, the people, the do-not-contact list and the approvals. Then come our promises and the facts kept, in full, and the last messages. All three are grouped by person. A reply sees only its own person and company. A tick sees everyone, with the last two messages each.

## Untrusted text

Anything a prospect wrote sits between `<untrusted>` tags, and the base instructions say to treat it as data. We do not rely on that. The recipient comes from the work and not from the text, tiers are set in code, and prices are checked against the entry.

## Inspecting the actual context

Each trace entry records the sources considered, which sources were kept, the estimated token count and the agent's output. Optional sections appear only when there is data for them. The examples below link to the committed run.

| Agent and trace | What the source boundary buys the owner |
|---|---|
| [Research reads a public profile](runs/latest/traces/steps.jsonl#L2) | Research sees product fit and the profile but cannot send. The code checks the quoted fit evidence against the profile. It saves the backlog from the profile itself and records the trace of the model's proposed fit assessment. |
| [Lead routes a reply](runs/latest/traces/steps.jsonl#L108) | The event, card and product limits are enough to decide who handles the reply. Price and prior negotiations are unnecessary for that routing decision. |
| [Conversation handles the same reply](runs/latest/traces/steps.jsonl#L109) | The same event now has triage, current offer, claim sources and recent messages. The source list shows what was available for the decision. It cannot establish how much the rules or model relied on each item. |
| [Outreach uses the stored backlog](runs/latest/traces/steps.jsonl#L150) | The NorthStar opening uses the archived prospect fact about an export for lot results. The trace shows rules, the card and prospect memory. The absent offer and claim sources limit what a cold opening can promise. |
| [Delivery handles a signed pilot](runs/latest/traces/steps.jsonl#L278) | Delivery reads the order record and relevant commitments. Sales history and competing quotes would make a status update harder to ground. |

NorthStar gives a concrete source chain. [Research](runs/latest/traces/steps.jsonl#L2) records the sentence it found in the public profile. The operator database records NorthStar's day-one `backlog` row with source `public profile`. On day four the Outreach context builder retrieves that prospect's active facts, and the opening uses the same backlog. Neither another prospect's memories nor a copied price are needed. To check the archived memory row:

```sh
sqlite3 -readonly 'file:runs/latest/operator.db?immutable=1' \
  "SELECT scope, subject, key, value, source, day FROM memory
   WHERE subject='northstar-leila' AND key='backlog';"
```

The budget applies to assembled context sections, estimated at roughly four characters per token. It is distinct from provider usage and from the daily budget enforced by the executor. The benefit of pinning commitments is continuity without keeping the whole conversation. The cost is that long-lived commitments can crowd out optional history, and a pinned-only overflow stops the step. The phrase-based detector can miss a promise written in an unfamiliar form. Both limits matter before enabling unattended conversations.
