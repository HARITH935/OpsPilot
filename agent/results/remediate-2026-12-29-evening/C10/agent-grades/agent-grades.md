| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 79.4 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 3.7 s | 247681 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 0 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 3 (0 outside any fault's window), 367605 tokens, 18 model calls; cited ids found in the evidence: 23 of 23

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 3aa82f78 | 12:12:47 | order-service, payment-service, api-gateway, inventory-service | C10 | diagnosed | order-service, transient (0.85) | 247681 |
| chaos-results | 863dc1d0 | 12:32:17 | inventory-service, api-gateway | C10 | resolved | api-gateway, config_error (0.85) | 66274 |
| chaos-results | 18f830c0 | 12:41:02 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 53650 |
