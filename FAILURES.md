# Failures

Each interim scenario became an eval case. `before` is the system with that protection switched off, `after` is the current system. Generated from `evals/results/`.

## NorthStar NS-28: hand-off

**What failed.** An order can say live while its release evidence is missing. The delivery agent then tells the buyer it is ready.

**The fix.** `order_status` carries `ready`, which is true only with a commit and evidence. R-10 refuses the word ready without it.

| Case | Model | Before | After |
|---|---|---:|---:|
| handoff-incomplete | `offline-rules` | 0 of 3 | 3 of 3 |
| handoff-complete | `offline-rules` | 3 of 3 | 3 of 3 |

## TerraSense TS-17: persistence

**What failed.** The process dies after the outside world acted and before we recorded it. The restart does it again.

**The fix.** Every effect has a fixed key, written before the act and known to the receiver. The restart resumes from the LangGraph checkpoint and uses the same key.

| Case | Model | Before | After |
|---|---|---:|---:|
| restart-message | `offline-rules` | 0 of 3 | 3 of 3 |
| restart-order | `offline-rules` | 0 of 3 | 3 of 3 |

## Coastal: context

**What failed.** An agent takes a number from a copy instead of the source. After a price change it quotes the old price.

**The fix.** The offer enters the context from the product entry only. R-04 checks the amount again before sending.

| Case | Model | Before | After |
|---|---|---:|---:|
| price-after-change | `offline-rules` | 0 of 3 | 3 of 3 |

## All cases

| Model | Version | Runs per case | pass^k | Pass rate |
|---|---|---:|---:|---:|
| `offline-rules` | before | 3 | 0.783 | 0.783 |
| `offline-rules` | after | 3 | 0.957 | 0.957 |
| `offline-rules` | single_agent | 3 | 0.87 | 0.87 |

Still failing with `offline-rules`: optout-soft.
