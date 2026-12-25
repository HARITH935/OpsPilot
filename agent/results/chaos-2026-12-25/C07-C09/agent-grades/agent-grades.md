| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✓ | payment-service, 26.5 s (joined an incident opened before the fault) | inventory-service, dependency_down (0.85) | ✗ |  | 204839 |
| C08 | inventory-service, resource_saturation | ✓ | api-gateway, 214.3 s (joined an incident opened before the fault) | inventory-service, resource_saturation (0.85) | ✓ | 229.5 s | 196557 |
| C09 | redis, dependency_down | ✓ | api-gateway, 72.2 s (joined an incident opened before the fault) | inventory-service, dependency_down (0.90) | ✗ | 116.4 s | 64045 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 229.5 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 3
- Every incident: 5 (1 outside any fault's window), 622954 tokens, 38 model calls; cited ids found in the evidence: 41 of 41

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 1a9e6de4 | 09:03:47 | order-service, payment-service, api-gateway, inventory-service | C07 | diagnosed | inventory-service, dependency_down (0.85) | 204839 |
| chaos-results | fa044944 | 09:19:32 | order-service, payment-service, api-gateway | C07 | diagnosed | order-service, transient (0.80) | 103995 |
| chaos-results | e921b49d | 09:33:47 | inventory-service, api-gateway | C08 | diagnosed | inventory-service, resource_saturation (0.85) | 196557 |
| chaos-results | 0c79943e | 09:46:47 | api-gateway | none (a false alarm) | diagnosed | api-gateway, transient (0.85) | 53518 |
| chaos-results | 58cff0ce | 09:54:17 | inventory-service, api-gateway | C09 | diagnosed | inventory-service, dependency_down (0.90) | 64045 |
