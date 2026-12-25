| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C03 | order-service, missing_index | ✓ | order-service, 65.2 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 237.2 s | 166140 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 4 (1 outside any fault's window), 457902 tokens, 24 model calls; cited ids found in the evidence: 35 of 35

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 3a215c64 | 20:51:32 | api-gateway, order-service, payment-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 172099 |
| chaos-results | 2cb114e6 | 21:00:02 | inventory-service, order-service, api-gateway, payment-service | C03 | diagnosed | order-service, transient (0.85) | 166140 |
| chaos-results | 932ed980 | 21:25:47 | payment-service | C03 | diagnosed | order-service, transient (0.80) | 52785 |
| chaos-results | dc43d641 | 21:32:47 | order-service, api-gateway | C03 | diagnosed | order-service, faulty_release (0.85) | 66878 |
