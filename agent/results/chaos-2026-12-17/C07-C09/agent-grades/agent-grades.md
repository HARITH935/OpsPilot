| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✓ | inventory-service, 67.1 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 102.8 s | 196681 |
| C08 | inventory-service, resource_saturation | ✓ | inventory-service, 72.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ |  | 45703 |
| C09 | redis, dependency_down | ✓ | api-gateway, 60.1 s (joined an incident opened before the fault) | redis, dependency_down (0.85) | ✓ | 68.4 s | 107864 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 68.4 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 3 of 3; incidents opened by an alarm before the fault: 3
- Every incident: 3 (0 outside any fault's window), 350248 tokens, 24 model calls; cited ids found in the evidence: 11 of 11

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 00df3548 | 10:48:02 | payment-service, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.85) | 196681 |
| chaos-results | 0fb2fdc3 | 11:15:47 | inventory-service | C08 | diagnosed | inventory-service, transient (0.85) | 45703 |
| chaos-results | dfd95faf | 11:36:32 | inventory-service, api-gateway | C09 | diagnosed | redis, dependency_down (0.85) | 107864 |
