| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C02 | inventory-service, code_bug | ✓ | order-service, 422.2 s | inventory-service, resource_saturation (0.85) | ✗ | 1107.2 s | 248371 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 4 (2 outside any fault's window), 523158 tokens, 28 model calls; cited ids found in the evidence: 38 of 38

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | fd11c939 | 20:51:17 | order-service, payment-service, api-gateway | none (a false alarm) | diagnosed | order-service, transient (0.85) | 74312 |
| chaos-results | 4e27f398 | 20:58:17 | inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 52816 |
| chaos-results | 66df0f5c | 21:06:32 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 248371 |
| chaos-results | 51017203 | 21:22:47 | order-service, payment-service, api-gateway | C02 | escalated |  | 147659 |
