| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 84.2 s | payment-service, faulty_release (0.90) | ✗ | 90.2 s | 22200 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 66.1 s | inventory-service, transient (0.85) | ✗ | 83.9 s | 19124 |
| C03 | order-service, missing_index | ✓ | order-service, 74.1 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 556.7 s | 53393 |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 1
- Every incident: 5 (0 outside any fault's window), 159452 tokens, 13 model calls; cited ids found in the evidence: 47 of 47

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0026).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | f7dedc2d | 13:42:32 | payment-service | C01 | diagnosed | payment-service, faulty_release (0.90) | 22200 |
| chaos-results | d008d1e8 | 13:48:32 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 22167 |
| chaos-results | 6cda5f64 | 14:02:47 | inventory-service | C02 | diagnosed | inventory-service, transient (0.85) | 19124 |
| chaos-results | d25a87dc | 14:08:02 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 42568 |
| chaos-results | 51161e68 | 14:23:17 | inventory-service, order-service, api-gateway | C03 | diagnosed | inventory-service, transient (0.85) | 53393 |
