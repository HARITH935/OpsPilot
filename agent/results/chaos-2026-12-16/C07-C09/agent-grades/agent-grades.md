| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✓ | order-service, 127.2 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 130.1 s | 62012 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 64.1 s (joined an incident opened before the fault) | redis, transient (0.85) | ✗ | 94.7 s | 53582 |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 2; the agent's incident held the alert in 2; diagnosed 2, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 5 (1 outside any fault's window), 214218 tokens, 15 model calls; cited ids found in the evidence: 27 of 27

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0026).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | a61cefed | 13:37:32 | payment-service, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.85) | 62012 |
| chaos-results | 58574c42 | 13:48:32 | payment-service, order-service | C07 | diagnosed | payment-service, transient (0.85) | 58317 |
| chaos-results | 4fb3d121 | 14:04:47 | inventory-service | none (a false alarm) | diagnosed | inventory-service, code_bug (0.85) | 21110 |
| chaos-results | 090fda92 | 14:22:47 | inventory-service, api-gateway | C09 | diagnosed | redis, transient (0.85) | 53582 |
| chaos-results | 1e42f60e | 14:34:47 | order-service | C09 | diagnosed | order-service, transient (0.90) | 19197 |
