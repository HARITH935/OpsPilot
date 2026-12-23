| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C02 | inventory-service, code_bug | ✓ | order-service, 445.2 s | inventory-service, code_bug (0.90) | ✓ | 1017.1 s | 352115 |

- **The agent: 1 of 1 correct** (target ≥ 8: missed); median 1017.1 s from the fault to a correct conclusion
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 2 (1 outside any fault's window), 415658 tokens, 20 model calls; cited ids found in the evidence: 8 of 8

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 70fe52a1 | 12:43:02 | payment-service | none (a false alarm) | escalated |  | 63543 |
| chaos-results | 42783632 | 12:58:47 | order-service, inventory-service, api-gateway | C02 | escalated | inventory-service, code_bug (0.90) | 352115 |
