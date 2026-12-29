| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C08 | inventory-service, resource_saturation | ✓ | inventory-service, 74.3 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ |  | 287478 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 0 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 2 (0 outside any fault's window), 362259 tokens, 18 model calls; cited ids found in the evidence: 13 of 13

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | ac83304a | 12:26:17 | api-gateway, order-service, payment-service, inventory-service | C08 | diagnosed | order-service, transient (0.85) | 287478 |
| chaos-results | e074f327 | 13:07:47 | api-gateway | C08 | diagnosed | api-gateway, resource_saturation (0.85) | 74781 |
