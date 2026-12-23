| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✗ | payment-service, 8.6 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 80.5 s | 458242 |
| C08 | inventory-service, resource_saturation | ✓ | inventory-service, 66.4 s | inventory-service, dependency_down (0.85) | ✗ | 284 s | 167071 |
| C09 | redis, dependency_down | ✓ | api-gateway, 50.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 78.1 s | 162918 |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 4 (1 outside any fault's window), 958060 tokens, 47 model calls; cited ids found in the evidence: 26 of 26

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 0e90b736 | 11:18:02 | api-gateway, order-service, payment-service | none (a false alarm) | diagnosed | payment-service, transient (0.85) | 169829 |
| chaos-results | bf5b8ddd | 11:23:47 | inventory-service, payment-service, order-service, api-gateway | C07 | diagnosed | inventory-service, code_bug (0.85) | 458242 |
| chaos-results | 70055067 | 11:45:02 | inventory-service, payment-service | C08 | diagnosed | inventory-service, dependency_down (0.85) | 167071 |
| chaos-results | b53def6d | 12:02:02 | inventory-service, api-gateway | C09 | diagnosed | inventory-service, transient (0.85) | 162918 |
