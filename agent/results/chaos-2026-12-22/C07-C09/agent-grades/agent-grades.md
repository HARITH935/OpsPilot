| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✗ | payment-service, 23.2 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 70.3 s | 285509 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 65.2 s (joined an incident opened before the fault) | best guess: inventory-service, transient (0.69) | escalated | 366.2 s | 73496 |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 2; the agent's incident held the alert in 2; diagnosed 1, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 0 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 4 (2 outside any fault's window), 501252 tokens, 22 model calls; cited ids found in the evidence: 37 of 37

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 57356ce3 | 13:49:02 | payment-service, order-service, inventory-service | C07 | diagnosed | order-service, transient (0.85) | 285509 |
| chaos-results | 98e287f7 | 14:10:02 | order-service, inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 110362 |
| chaos-results | 2f1cb27f | 14:22:47 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 31885 |
| chaos-results | c9e264c9 | 14:32:32 | inventory-service, api-gateway | C09 | escalated | best guess: inventory-service, transient (0.69) | 73496 |
