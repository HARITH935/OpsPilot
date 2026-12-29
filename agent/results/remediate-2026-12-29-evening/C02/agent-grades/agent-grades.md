| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C02 | inventory-service, code_bug | ✓ | api-gateway, 292.2 s | inventory-service, transient (0.80) | ✗ | 466.1 s | 74308 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 4 (2 outside any fault's window), 458734 tokens, 24 model calls; cited ids found in the evidence: 48 of 48

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | c5308b78 | 12:10:47 | order-service, payment-service, api-gateway | none (a false alarm) | diagnosed | order-service, transient (0.80) | 74694 |
| chaos-results | 45d968b2 | 12:16:32 | payment-service, inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 62963 |
| chaos-results | 298eef97 | 12:24:02 | api-gateway, payment-service, order-service | C02 | diagnosed | inventory-service, transient (0.80) | 74308 |
| chaos-results | 052e6219 | 12:30:47 | order-service, payment-service, inventory-service, api-gateway | C02 | resolved | inventory-service, resource_saturation (0.85) | 246769 |
