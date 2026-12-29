| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C09 | redis, dependency_down | ✓ | api-gateway, 68.2 s (joined an incident opened before the fault) | inventory-service, dependency_down (0.90) | ✗ | 118.7 s | 62264 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 0 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 3 (2 outside any fault's window), 239204 tokens, 16 model calls; cited ids found in the evidence: 29 of 29

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 7cfdbf25 | 03:09:02 | order-service, payment-service, api-gateway | none (a false alarm) | diagnosed | order-service, transient (0.85) | 75730 |
| chaos-results | 06294b13 | 03:17:32 | inventory-service, api-gateway | C09 | resolved | inventory-service, dependency_down (0.90) | 62264 |
| chaos-results | e117cbd4 | 03:26:47 | order-service | none (a false alarm) | escalated | best guess: order-service, network_latency (0.20) | 101210 |
