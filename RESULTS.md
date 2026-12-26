# Results

> **This run used the offline stand-in, which is a set of rules and not a language model.** It shows that the system works end to end. It says nothing about how well the agents write or judge. Run `make week MODEL=gemini` for the real result.

Model: `offline-rules`. Every figure comes from `latest/operator.db`, `latest/market.db` and `latest/traces/steps.jsonl`. The market is simulated and was written by us, so these figures do not predict real sales.

## Goal

**16 qualified calls booked against a target of 8** (17 calls booked in all). A call is qualified when the prospect told us both the need and who decides.

32 of 32 prospects ended in a state the market allows.

| End state | Prospects |
|---|---:|
| call booked | 11 |
| declined | 6 |
| pilot accepted | 5 |
| opted out | 3 |
| no answer | 3 |
| not a fit | 3 |
| contacted | 1 |

## Messages and approvals

144 messages sent. 0 sent twice. 4 actions refused by policy: R-03 × 4.

| Owner was asked about | Answer | Times |
|---|---|---:|
| bad draft | rejected | 2 |
| discount | rejected | 1 |
| discount | withdrawn | 1 |
| message template | approved | 2 |
| order pilot | approved | 5 |
| order pilot | waiting | 1 |
| referral | approved | 1 |

3 opt-outs. 0 messages sent to those people afterwards.

## Claims made to prospects

| Source | Times used | Evidence |
|---|---:|---|
| ABOUT | 30 | product entry |
| C1 | 31 | `conversations/interviews.jsonl` |
| C2 | 36 | `RELEASES.md` |
| C3 | 5 | `evidence/debrief.txt` |
| C4 | 1 | `evidence/debrief.txt` |
| C5 | 2 | `checks/README.md` |
| C6 | 2 | `scripts/verify_evidence.py` |
| C7 | 31 | `RESULTS.md` |
| N1 | 1 | product entry |
| N2 | 1 | product entry |
| N4 | 1 | product entry |
| PRICE | 7 | product entry |

## Restarts

1 forced crash. Day 6: stopped right after send_message reached the outside world, before it was recorded. Repeated messages after it: 0. Repeated orders: 0.

## Pilots

| Order | Ordered on day | State |
|---|---:|---|
| pilot-bluefin-lucia | 8 | accepted |
| pilot-northstar-leila | 11 | accepted |
| pilot-coastal-sana | 14 | accepted |
| pilot-terrasense-eli | 17 | accepted |
| pilot-rainline-priya | 21 | accepted |

## Cost

| Agent | Calls | Tokens in | Tokens out | Cost, US$ |
|---|---:|---:|---:|---:|
| conversation | 81 | 104419 | 4313 | not known |
| delivery | 24 | 14300 | 727 | not known |
| lead | 80 | 52034 | 1859 | not known |
| outreach | 43 | 24780 | 1090 | not known |
| research | 32 | 20475 | 970 | not known |
| **All** | 260 | 216008 | 8959 | not known |

Tokens by simulated day: 1: 21445, 2: 2203, 3: 8230, 4: 14352, 5: 18431, 6: 19534, 7: 20165, 8: 21284, 9: 27055, 10: 22518, 11: 13565, 12: 6568, 13: 573, 14: 3584, 15: 1295, 16: 1397, 17: 1356, 18: 1328, 19: 2006, 21: 2719, 22: 2691, 23: 2614, 24: 3444, 25: 2664, 26: 1363, 27: 1988, 28: 595.

Cost is not known because no price per token was set in `.env`. It is not zero.

## Forecast

Recorded on day 1: 8 calls by day 28.

| Day | Calls | Forecast so far | At risk | First messages a day |
|---:|---:|---:|---|---|
| 7 | 5 | 2.0 | no | 4 → 4 |
| 14 | 14 | 4.0 | no | 4 → 4 |
| 21 | 14 | 6.0 | no | 4 → 4 |
| 28 | 16 | 8.0 | no | 4 → 4 |
