| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C03 | order-service, missing_index | ✓ | order-service, 68.2 s (joined an incident opened before the fault) | order-service, faulty_release (0.85) | ✗ | 245.1 s | 295482 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 1 (0 outside any fault's window), 295482 tokens, 12 model calls; cited ids found in the evidence: 5 of 5

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 52387d1e | 13:41:02 | order-service, api-gateway, payment-service, inventory-service | C03 | resolved | order-service, faulty_release (0.85) | 295482 |
