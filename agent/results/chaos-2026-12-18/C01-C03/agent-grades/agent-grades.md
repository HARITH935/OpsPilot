| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | inventory-service, 86.2 s | payment-service, config_error (0.95) | ✓ | 592.1 s | 235856 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 79.3 s | inventory-service, transient (0.85) | ✗ | 101.5 s | 42678 |
| C03 | order-service, missing_index | ✓ | inventory-service, 81.3 s | inventory-service, transient (0.80) | ✗ | 110.7 s | 68369 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 592.1 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 6 (1 outside any fault's window), 537105 tokens, 40 model calls; cited ids found in the evidence: 38 of 38

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | f356b0a1 | 09:14:17 | inventory-service, payment-service, order-service | C01 | diagnosed | payment-service, config_error (0.95) | 235856 |
| chaos-results | fe9ca007 | 09:34:47 | inventory-service | C02 | diagnosed | inventory-service, transient (0.85) | 42678 |
| chaos-results | 9ae540b3 | 09:40:02 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 42428 |
| chaos-results | 20d02ff0 | 09:46:17 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 42949 |
| chaos-results | a3b053bd | 09:58:32 | inventory-service, order-service, api-gateway | C03 | diagnosed | inventory-service, transient (0.80) | 68369 |
| chaos-results | 4e8f9942 | 10:04:17 | inventory-service, api-gateway | C03 | diagnosed | inventory-service, transient (0.80) | 104825 |
