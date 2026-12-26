# Offer

Generated from `registry/products/` by `make docs`. Change the entry, not this file.

## Verified delivery harness · version 1 · live

**Delivers:** Small, tracked software changes built from a written request and handed over with their evidence.
**For:** Small software teams that build sensor, monitoring and field-data products.

**Price:** US$450 per accepted change. You pay only for changes your team accepts. A pilot is 3 changes for US$1350 over 10 days.

| Claim | Evidence | Measured | Limit |
|---|---|---|---|
| C1 It asks the client's own people about the requirements before it builds | [conversations/interviews.jsonl](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/conversations/interviews.jsonl) | 2026-12-19 | 13 saved interviews from one simulated client |
| C2 Each release is tied to an order and an exact commit | [RELEASES.md](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/RELEASES.md) | 2026-12-19 | two releases for one simulated client |
| C3 In a simulated shift it handled 312 of 312 deliveries exactly once | [evidence/debrief.txt](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/evidence/debrief.txt) | 2026-12-19 | simulated traffic with little authority used |
| C4 In the same shift 306 of 312 deliveries were answered in time | [evidence/debrief.txt](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/evidence/debrief.txt) | 2026-12-19 | three timeouts and three tool errors |
| C5 A separate check runs before each release | [checks/README.md](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/checks/README.md) | 2026-12-19 | that check passed work that was wrong |
| C6 The evidence for a run can be checked offline with one script | [scripts/verify_evidence.py](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/scripts/verify_evidence.py) | 2026-12-24 | it checks consistency and cannot vouch for the source |
| C7 On its last unseen client only 2 of 42 outcomes were correct, so a person reviews every pilot change | [RESULTS.md](https://github.com/abiywondimu5758/verified-delivery-harness/blob/487c45bf3757f822481103269416c60955a2e739/RESULTS.md) | 2026-12-19 | one graded simulation |

**What it does not do**

- It does not certify instruments or data.
- It does not run unattended in a customer's production system.
- It has not been tested on firmware or embedded code.
- It has not shown that it can complete payment or refund work.

## FieldCal Drift Watch · version 1 · draft

**Delivers:** A weekly review pack that lists sensors whose readings have drifted.
**For:** Teams that run networks of field sensors.

**Price:** none. No price until there is evidence.

**What it does not do**

- It is a draft and cannot be bought yet.
