| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✓ | order-service, 106.2 s (joined an incident opened before the fault) | inventory-service, code_bug (0.90) | ✗ | 124.7 s | 217911 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 66.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 84.2 s | 223986 |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 2; the agent's incident held the alert in 2; diagnosed 2, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 4 (2 outside any fault's window), 529275 tokens, 34 model calls; cited ids found in the evidence: 25 of 25

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 2697141a | 09:08:32 | payment-service, api-gateway, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.90) | 217911 |
| chaos-results | 3e3d2083 | 09:39:32 | inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 45616 |
| chaos-results | d1cff611 | 09:56:47 | order-service, inventory-service, api-gateway | C09 | diagnosed | inventory-service, transient (0.85) | 223986 |
| chaos-results | 6f701bcc | 10:11:02 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 41762 |
