| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 70.1 s (joined an incident opened before the fault) | payment-service, config_error (0.90) | ✓ | 107.5 s | 64141 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 58.2 s | inventory-service, resource_saturation (0.85) | ✗ | 711.7 s | 266818 |
| C03 | order-service, missing_index | ✓ | order-service, 71.2 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 163.7 s | 81164 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 107.5 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 3 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 6 (1 outside any fault's window), 616154 tokens, 32 model calls; cited ids found in the evidence: 52 of 52

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 7224b2a9 | 09:03:32 | api-gateway, order-service | none (a false alarm) | diagnosed | order-service, transient (0.80) | 61907 |
| chaos-results | 708c0c02 | 09:09:02 | inventory-service, payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 64141 |
| chaos-results | 894c3abb | 09:17:02 | inventory-service, payment-service, api-gateway | C01 | diagnosed | payment-service, config_error (0.85) | 64033 |
| chaos-results | 1e6bce35 | 09:31:47 | inventory-service, api-gateway, order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 266818 |
| chaos-results | 27a4b080 | 09:53:47 | inventory-service, order-service, api-gateway | C03 | diagnosed | order-service, transient (0.85) | 81164 |
| chaos-results | a544b6a9 | 10:03:17 | api-gateway, order-service, inventory-service | C03 | diagnosed | order-service, transient (0.85) | 78091 |
