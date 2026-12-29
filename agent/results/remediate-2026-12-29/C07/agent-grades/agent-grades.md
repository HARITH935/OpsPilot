| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✗ | api-gateway, 99.2 s (joined an incident opened before the fault) | inventory-service, code_bug (0.90) | ✗ | 240.2 s | 257096 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 1 (0 outside any fault's window), 257096 tokens, 10 model calls; cited ids found in the evidence: 4 of 4

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | edb8c704 | 03:08:47 | order-service, payment-service, api-gateway, inventory-service | C07 | diagnosed | inventory-service, code_bug (0.90) | 257096 |
