# Architecture

## The agents

| Agent | Does | Can | Cannot |
|---|---|---|---|
| Lead | Reads a reply, names what it means, picks the specialist. Its weekly forecast check is plain code. | Route | Write to anyone |
| Research | Decides whether a team fits a live product, with a quote from the profile | Save facts, close | Send |
| Outreach | Writes the opening of a first message or follow-up | Send, inside a template the owner approved | Mention a price or a result |
| Conversation | Answers questions, asks for need and decision maker, books the call | Send, save facts, book, close, ask the owner | Change terms |
| Delivery | Orders a signed pilot and tells the customer its state | Send status, order after approval | Say ready without evidence |

Each agent is a record in `registry/agents/` that inherits from `base.yaml`. One executor runs them all: `operator_agent/engine.py`.

## How work moves

An event enters the inbox: a reply, a due follow-up, an owner decision, an order change. Its id is unique, so a repeated event does nothing. The event runs through one LangGraph graph:

`event → lead (replies only) → specialist → policy → effect`

A plain opt-out is found by code before any model is called. Known events skip the lead, because their specialist never varies and a model call would add cost and one more way to be wrong.

A message the policy refuses goes back to the agent once with the reason. If the second draft is refused too, the owner writes it.

## The market week

Sim Hours runs the market week through its own contract and its own tools, so it has its own path:

`relay → front door → one lead agent → guard → the world's tools`

- `wire.py` is the MCP client and the relay loop. `frontdoor.py` answers describe, start_session, deliver, status and stop. A repeat gets the first answer, also after a restart.
- `market.py` finds the world's tools by listing them. Before the first event it reads the owner's pages, asks the owner's people about limits, and writes down the rules. A price counts only if its number stands in words the owner wrote.
- A mail is worked on for its own sender and company only. Everyone else waits for their own event or the next tick.
- The model proposes calls. The guard is code and can only say no: to someone who opted out, to a price that is not current, to an order at any price but the listed one without a live approval for that lead, or to any order without one where the owner asks for it, to an address found in a mail. A second model call checks each message for claims no source supports.
- Work that takes longer than 52 seconds is answered `accepted` and goes on, for 105 seconds at most. After 120 the week's clock moves and the work counts for the wrong day. A question to a person costs about 20 of those seconds, so each of the owner's people gets one question for their role, and a buyer gets one when they first write. An opt-out, a decision or an owner change counts at once, even while another event is being handled.
- A write that meets an outage is kept and repeated with the same key before the next event, after every check has run again. An event the model could not finish is tried again too.
- Before a reply counts as finished, code compares what the person asked for in plain words, such as a call or a pilot, with what was really booked or ordered, and reminds the agent once.
- An order or a booking needs the customer's own words in a mail. A model finds them, and code checks that they are really there. Answers to our questions do not count.
- In one step, actions run before messages. If an action fails, the message that would announce it is not sent.
- An owner change voids earlier approvals and removes old prices until the new words have been read.

This path uses **one** agent, not the five above. An event must be answered within 60 seconds, and each extra agent adds a model call.

## Why several agents

- **Outreach and conversation are apart** so that the agent writing a cold message never holds the price or the results. It cannot misquote what it has not seen.
- **Research is apart** because it reads public text nobody has checked. It has no way to send anything.
- **The lead is one short call** that keeps routing words such as "ignore your rules" out of the agent that writes. Its value is measured by `make split`, which runs the evals with and without it. The result is in `evals/results/`.
- **Delivery is apart** because its only source is the order. It has no claims to repeat.

One agent does the whole reply. Splitting drafting from fact-finding would give two agents the same context and a chance to disagree.

## Persistence

State is one SQLite file per run. LangGraph saves a checkpoint after each step, with the event id as the thread.

Every message, call and order has a fixed key made from its event. The key is written as an intent, sent with the action, and marked done afterwards. If the process dies between the action and the record, the restart resumes at the checkpoint without asking the model again and repeats the action with the same key. The receiver already knows that key and ignores it. This holds only for receivers that honour a key, as Factory contract v1 does with `order_id`.

## Policy tiers

Act, act and tell the owner, wait, never. An agent's record sets the normal tier for each action. `policy.py` can only make it stricter. The model's output names an action and never its tier.

## Changing the business

| Change | What you edit |
|---|---|
| A new product | Add `registry/products/<id>.yaml`. It needs a price and a claim with evidence before it can be live. |
| A price | The owner's change makes a new version. Every agent reads that one entry, and an older quote is shown to the agent so that its next reply says the price changed. |
| An owner rule | Add it to `registry/owner.yaml`. Agents in its scope see it at once. A rule that must hold in code also needs a check in `policy.py`. |
| An agent | Add a record. A new kind of work also needs a node in the graph. |

A test completes the second product's entry in a copy of the registry and sells it with no change to the code.
