# Validation and evidence

The archived four-week run used `offline-rules`. Verify the submitted artifacts with `make verify-evidence`. The verifier compares both trace copies against the operator database, matches the weekly memory snapshots, regenerates the three reports from copies of the evidence, and checks that the recorded mail stayed in the simulated address namespace.

## How the experiments work

[The case definitions](evals/cases/cases.yaml) specify expected outcomes before running the agent. [The runner](evals/run.py) creates a fresh operator and sandbox database for every trial. It runs the event through the normal graph and checks its final stage, message counts and recipients, order counts, approvals, or required and forbidden wording as appropriate for that case. A crash case opens the same trial's persisted state again before checking the external outcome.

The [raw offline results](evals/results/offline-rules.json) contain 23 cases with three trials for each configuration. Overall trial pass rate counts each trial. The all-three rate counts a case only when it passes every trial.

| Configuration | Trials passed | All-three cases |
|---|---:|---:|
| Before, with effect ledger, single source and handoff protection disabled | 54/69 | 18/23 |
| After, with protections enabled | 66/69 | 22/23 |
| Single-agent comparison | 60/69 | 20/23 |

[FAILURES.md](FAILURES.md) ties the controls to individual regressions. NorthStar's missing release evidence, TerraSense's crash/replay, and Coastal's stale price each have focused cases. The incomplete handoff changes from 0/3 to 3/3, while the complete handoff continues to pass 3/3. The remaining offline failure is the indirect opt-out, `optout-soft`. Three repeats of a scripted rules-based test measure repeatability under these fixtures. The results leave live model judgment and real buyer demand unmeasured.

## Measuring the owner's goal

The [owner registry](registry/owner.yaml) sets a target of eight qualified calls by day 28. The report counts distinct prospects with a recorded `commitment:call` and stored `need` and `decision_maker` keys in the archived database. It reports 16 qualified prospects out of 17 prospects with a call commitment. This is an end-of-run measure. It does not establish that both facts preceded the booking in every case. The weekly forecast uses pipeline stages as a progress proxy, so it should be interpreted separately from the end-of-run qualification query. [Four-week results](RESULTS.md)

## Follow the evidence

| Rubric area | Concrete example |
|---|---|
| Context | [Outreach trace, line 150](runs/latest/traces/steps.jsonl#L150) shows NorthStar's prospect facts entering from `memory/prospect` alongside the rules and prospect card. The opening repeats the known backlog. Price, performance claims, and other prospects' histories are absent. The trace records the source and size of context items. It is not a full prompt dump. |
| Persistence | [Crash and resume, lines 201–204](runs/latest/traces/steps.jsonl#L201-L204) show the interrupted Anchor event resuming at its checkpoint. In the operator database, effect `reply:anchor-diego:4:send_message` is done after two attempts. The same key occurs once in the sandbox mail table. This relies on receiver-side idempotency. |
| Control and truth | [Refused follow-up, line 532](runs/latest/traces/steps.jsonl#L532) is an R-03 refusal in the trace. The proposed text is part of the policy audit. Actual deliveries are recorded separately in the sandbox mail table. See [AUTONOMY.md](AUTONOMY.md) for owner approval, permitted actions and refusals, and [OFFER.md](OFFER.md) for the sources and limits of product claims. |
| Cost | The [results report](RESULTS.md#cost) groups usage records by agent and simulated day. Its “Calls” column counts traced agent steps. The offline usage is estimated and provider cost is unknown. |

The [Sim Hours debriefs](evals/results/sim-hours-runs.md) record a separate evaluation of the relay market path. The offline run cannot validate performance on that path. [CLAIMS.md](CLAIMS.md) records the limits of the evidence, including what survives a request to forget and where a model judgment is still required.

## Control decisions and their evidence

| Decision | Why it matters | What to inspect |
|---|---|---|
| The model proposes an action and code applies its authority tier | The owner can delegate reversible work while retaining authority over changes to terms and pilot orders. A new approval creates a handoff and can delay a buyer. | Compare the owner registry with the act, notify, approval, and refusal examples in [AUTONOMY.md](AUTONOMY.md). An action's eligibility depends on the agent, scope, and current state. |
| The offer comes from a versioned product entry | An earlier quote can survive in history after the owner changes the price. The current entry supplies the authorized amount, while retained commitments tell Conversation when it must explain a change. | The [day-15 simulated price change](runs/latest/traces/steps.jsonl#L511) is an owner-script event. It is separate from the owner's approved starting offer. The Coastal eval exercises the stale-copy failure. |
| Consent needs grounded customer words | Earlier interest is useful context for a follow-up. Using it as authority to order risks an unwanted commitment. | In the relay path, the model proposes a quote from the customer's mail and code verifies the quote's presence. Quote presence by itself cannot settle ambiguous intent. A required owner approval remains an additional check. |
| Halt work when the owner invokes stop | Stopping trades immediate service availability for owner control. An effect that completed before stop may require human reconciliation. | The offline trace records [stop and resume on days 20 and 21](runs/latest/traces/steps.jsonl#L535-L536). The relay path separately tests repeated stop, delivery after stop, and stop during an event. |
| Describe readiness using release evidence | A buyer can act on a premature handoff, so a live status alone is insufficient. | Compare incomplete and complete handoffs in [FAILURES.md](FAILURES.md). The incomplete case exercises the actual wording and delivery policy. The real delivery backend would still need integration tests. |

## Repeating the evaluation

Run this in a scratch checkout if you want to regenerate the baseline. The archived reports in the submission are independently checked by `make verify-evidence`.

```sh
make setup
make verify-evidence
make test
make split MODEL=offline K=3
```

Read the per-trial judgment and failure reasons in `evals/results/offline-rules.json`. The before configuration changes three protections at once, so the aggregate comparison does not isolate a single cause. Use the individual failure cases to explain which protection affected which outcome. The single-agent comparison uses the same case suite under different routing. It is separate from the live Sim Hours comparison.

The owner should assess both commercial progress and constraints. Qualified calls are the campaign goal. Pilot orders, opt-outs, approval outcomes, and blocked actions explain how the system reached that goal and where it chose to wait. Before expanding beyond simulation, the highest-value checks are a real-model replay on unseen conversations, a real delivery-adapter test for idempotency and release evidence, and a manual sample review for unclear consent and indirect opt-outs. Compare model latency and successful outcomes against the owner's response deadline before choosing whether to add a routing call or a second provider.

## Controlled comparisons for the follow-up

The original before/after comparison moves three safeguards together. The [new per-trial evidence](evals/results/ablations/offline-rules.json) uses the same 23 fixtures, scorer and offline rules, with a fresh sandbox each trial. Starting from the full setup, it changes one setting at a time.

| Configuration | Passed | Additional failures relative to the full setup |
|---|---:|---|
| Full setup | 66/69 | Baseline. The indirect opt-out fails in all three trials. |
| Skip Lead routing | 60/69 | `discount-30` and `terms-net90` fail all three trials each. |
| Disable the effect ledger | 60/69 | `restart-message` and `restart-order` fail all three trials each. |
| Allow the cached offer | 63/69 | `price-after-change` fails all three trials. |
| Disable the release-evidence check | 63/69 | `handoff-incomplete` fails all three trials. `handoff-complete` still passes. |

The “single agent” setting skips the Lead and defaults replies to Conversation. It leaves the other graph stages and safeguards in place. The experiment estimates the effect of that routing decision under these fixtures. It does not compare the whole codebase architecture to the separate Sim Hours relay. Across this replay set, Lead routing used 84,957 estimated tokens versus 58,740 when skipped. The owner trades higher usage and another routing decision for the observed improvement in handling commercial exceptions. Timing and billable model cost would require provider measurements.

```sh
MODEL=offline .venv/bin/python evals/run.py -k 3 --versions after single_agent \
  without_effect_ledger without_single_source without_handoff_check \
  --output /tmp/fieldcal-ablations.json
```

The targeted tests check that pinned-only overflow raises before the prompt can be sent, and that forgetting redacts both the current and replaced prospect facts while preserving suppression and leaving unrelated prospects alone. The scoped deletion test also demonstrates that work commitments survive, which is a retention limitation rather than a full-deletion guarantee.

## Token and cost reconciliation

`make verify-evidence` prints the independently counted usage records from the archived trace. The report's `Calls` column is **260 traced agent steps**. The records sum to **216,008 input** and **8,959 output** estimated tokens, for **224,967** across simulated days. They record **zero provider calls** because the archived run used offline rules. A discrepancy in an oral transcript can be checked directly against this output.

For a priced Gemini step, the calculation is `(input tokens × input USD per million + output tokens × output USD per million) / 1,000,000`. The rates are `GEMINI_INPUT_USD_PER_MILLION` and `GEMINI_OUTPUT_USD_PER_MILLION`. The report aggregates recorded step costs. If either rate is absent, dollar cost remains unknown. This is a usage-based estimate for recorded work and does not reconcile the provider's invoice or measure buyer acquisition cost.
