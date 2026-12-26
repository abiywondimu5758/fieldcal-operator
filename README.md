# FieldCal operator agent

A lead agent and four specialists that sell a software delivery harness to teams that build sensor products. They research a team, write to it, answer its questions, book a call with the owner and pass a signed pilot to delivery. The owner's rules are checked in code before any action runs.

Every prospect is simulated and every message stays in a local sandbox.

## Run it

```sh
make setup
make test                    # no key needed
make verify-evidence         # check the submitted run without rewriting it
make week                    # four simulated weeks with the offline stand-in
cp .env.example .env         # add your Gemini key
make all MODEL=gemini        # the real run, the evals and the documents
make serve                   # answer Sim Hours on the operator contract, by relay
```

For `make serve`, register an endpoint on Sim Hours with the contract operator@1.0.0 and the transport Relay, and put its key in `.env`. Each run keeps its own folder in `runs/market/`, with every call in `wire.jsonl`.

The archived four-week run uses offline rules. Token counts are estimates and provider cost is unmeasured. See [Validation and evidence](VALIDATION.md) for the evaluation method, business goal, concrete traces and limits. New runs from `make week` write to `runs/work` by default. Run `make all` in a scratch copy if you want to regenerate reports without replacing the submitted reports and top-level exports.

## Where to look

| Question | File |
|---|---|
| Who does what, and why is the work split? | [ARCHITECTURE.md](ARCHITECTURE.md) |
| What does each agent see? | [CONTEXT.md](CONTEXT.md) |
| What do we sell, and what backs each claim? | [OFFER.md](OFFER.md) |
| What are the owner's rules? | [RULES.md](RULES.md) |
| What happened in the four weeks? | [RESULTS.md](RESULTS.md), [traces/](traces), [memory/](memory) |
| What did the interim scenarios teach us? | [FAILURES.md](FAILURES.md) |
| What does it do alone? | [AUTONOMY.md](AUTONOMY.md) |
| What is not proven? | [CLAIMS.md](CLAIMS.md) |

## Credit

Built on [LangGraph](https://github.com/langchain-ai/langgraph) and its SQLite checkpointer, Pydantic, jsonschema, httpx and PyYAML, all used as libraries. The agent-as-a-record idea follows Appendix A of the TRP2 Week 3 brief. The first eight contacts come from my interim Sim Hours world. The code in this repository was written for it with AI assistance (Claude). The product's evidence is in my Week 2 repository, [verified-delivery-harness](https://github.com/abiywondimu5758/verified-delivery-harness).
