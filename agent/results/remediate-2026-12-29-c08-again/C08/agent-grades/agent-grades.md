| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C08 | inventory-service, resource_saturation | ✓ | api-gateway, 222.2 s | api-gateway, transient (0.85) | ✗ | 428.2 s | 54942 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 0 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 5 (2 outside any fault's window), 300131 tokens, 22 model calls; cited ids found in the evidence: 33 of 33

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 79df7058 | 16:20:17 | order-service, api-gateway | none (a false alarm) | diagnosed | order-service, transient (0.85) | 63344 |
| chaos-results | d330f805 | 16:28:17 | inventory-service | none (a false alarm) | diagnosed | inventory-service, resource_saturation (0.80) | 52888 |
| chaos-results | 0ff30e19 | 16:33:17 | api-gateway | C08 | diagnosed | api-gateway, transient (0.85) | 54942 |
| chaos-results | d2884d07 | 16:41:17 | api-gateway | C08 | diagnosed | inventory-service, transient (0.85) | 54860 |
| chaos-results | 0d33076b | 17:02:17 | api-gateway | C08 | escalated |  | 74097 |
