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
