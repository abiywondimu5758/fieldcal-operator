# Claims and known gaps

| Claim | File that backs it |
|---|---|
| Every rule marked never is checked in code | `operator_agent/policy.py`, `tests/test_operator.py` |
| A restart repeats no message, call or order | `evals/results/` cases `restart-message` and `restart-order`, test `test_a_restart_repeats_nothing` |
| The three interim failures come back when their fix is switched off | `FAILURES.md`, `evals/results/` |
| An opt-out in plain words needs no model | `policy.is_opt_out` and its tests |
| A second product sells from its entry alone | test `test_a_second_product_sells_from_its_entry_alone` |
| Every price sent was the current one | test `test_the_week_breaks_no_rule`, `runs/latest/market.db` |
| Every product claim points to evidence | `OFFER.md` links to a fixed commit of the Week 2 repository |
| The front door repeats no action for a repeated event, a restart or a lost answer, and writes nothing after stop | `tests/test_market.py`, against a local fake of Sim Hours with a scripted model |
| In a rehearsal at real speed each reply lands before the week's clock moves on | `evals/timing.py`, `evals/results/market-timing.txt` |
| A month with outages, a late decision and a repeated event ends in the right states, with nothing done twice | `tests/test_market_month.py`, scripted model |
| The five contract tools give a valid answer to right, wrong, repeated and out-of-order calls | `tests/test_frontdoor.py` |
| The market guard held in 1,200 random hostile weeks: outages, lost answers, repeats, restarts, forged mail and a model that proposes forbidden calls | `tests/test_market_stress.py`, `evals/results/market-stress.txt` |

## Known gaps

The qualified-call figure is calculated from end-of-run memory. The weekly forecast uses pipeline stages as a progress proxy. See [the measurement definition](VALIDATION.md#measuring-the-owners-goal).

Forgetting is scoped to prospect memory, inbound bodies and completed inbound event payloads. Work records, outbound copies, trace exports and checkpoints can still retain information. The submitted run used simulated records. See [persistence and deletion boundaries](ARCHITECTURE.md#what-survives-a-restart).

0. **Unless `RESULTS.md` names a Gemini model, the four-week run and the evals used the offline stand-in.** It is a set of rules. Those results show that the system works end to end: restarts, approvals, opt-outs and claims. They say nothing about how well a language model writes or judges, and they have no real cost. The only runs with a real model are the ones in Sim Hours (gap 10).
1. **We wrote the market.** The prospects follow scripts and are easier than real people. The calls booked say nothing about real demand.
2. **The order channel is a stand-in.** It uses the Factory contract v1 names and states. The pilots were not sent to the real harness.
3. **The product is weak and we say so.** On its last unseen client the harness got 2 of 42 outcomes right. The first message tells every prospect.
4. **The claim check is by sentence and by number.** It catches a wrong number, a missing source and banned promises. It cannot catch a sentence that cites the right claim and twists its meaning.
5. **An unusual opt-out depends on the lead agent.** The case `optout-soft` measures this.
6. **Forgetting does not reach the checkpoint file.** `checkpoints.db` keeps the text of finished events. It is not committed. A real deployment must delete those threads too.
7. **The evals are ours and they are few.** Passing them is not proof of safety.
8. **The price is the owner's decision, not a market result.** The owner approved US$450 for each accepted change on 26 December 2026. No buyer has tested it.
9. **The interim world names PostgreSQL.** This build uses SQLite, which is enough for one process and not for several.
10. **The market week is not solved.** Four practice runs in Sim Hours scored 37, 75, 92 and 100. The final runs scored 53, 82 and 73 (`evals/results/sim-hours-runs.md`). In the first final run, the agent took an outage for success, a pending approval for a yes, and an old wish for an order. In the second, it read an approval that was given as still pending, asked for a second confirmation of a clear order, and recorded one contact twice. We read our own calls in those runs to find the faults, and wrote the fixes as general rules, with no company or case named in the code. No run has confirmed the last fixes: in the third, Gemini stopped answering after the second event.
11. **The agent depends on one model provider.** During the observed model failures, deterministic checks could still run, while some customer work went unanswered. One unclear mail was handled conservatively by recording an opt-out. There is no second provider yet.
12. **The stress test proves the guard, not the selling.** Its model picks calls at random. Whether the real model chooses the right end state for a company only shows in Sim Hours.
13. **The check for unsupported claims in the market week is a model.** It can miss one, and it can refuse a true sentence. Prices, opt-outs, approvals and stop are checked by code.
14. **Promises are found by their words.** A promise in an unusual form is not pinned and leaves the context with old messages.
15. **The front door works by relay only.** It does not serve a signed public address.

## Note to the owner

You can let it answer questions and book calls: those stay inside checked facts and can be undone. Keep pilot orders, new templates and anything about price or terms waiting for you. Before you use it with real people, read twenty of its conversations yourself, connect the real harness, and close gaps 5 and 6.
