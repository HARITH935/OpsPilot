| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 84.3 s | payment-service, config_error (0.90) | ✓ | 104.8 s | 65149 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 82.3 s |  | escalated | 488.6 s | 31523 |
| C03 | order-service, missing_index | ✓ | order-service, 60.4 s (joined an incident opened before the fault) |  | escalated | 608.7 s |  |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 104.8 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 1, escalated 2 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 3; incidents opened by an alarm before the fault: 1
- Every incident: 4 (0 outside any fault's window), 143360 tokens, 9 model calls; cited ids found in the evidence: 15 of 15

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 73d4df56 | 13:58:17 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 65149 |
| chaos-results | 396aab82 | 14:05:02 | payment-service | C01 | escalated | best guess: payment-service, config_error (0.69) | 46688 |
| chaos-results | 23318e6c | 14:18:47 | inventory-service, order-service, payment-service | C02 | escalated |  | 31523 |
| chaos-results | 40bdb2ca | 14:40:32 | inventory-service, order-service, api-gateway | C03 | escalated |  |  |
