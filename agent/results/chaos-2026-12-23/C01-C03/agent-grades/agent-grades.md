| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 72.4 s | payment-service, config_error (0.90) | ✓ | 97.2 s | 64500 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 70.2 s | inventory-service, resource_saturation (0.85) | ✗ | 364.9 s | 321017 |
| C03 | order-service, missing_index | ✓ | order-service, 72.2 s (joined an incident opened before the fault) | best guess: inventory-service, transient (0.35) | escalated | 95.2 s | 262314 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 97.2 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 1
- Every incident: 6 (0 outside any fault's window), 1241951 tokens, 53 model calls; cited ids found in the evidence: 46 of 46

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 1d0d43d2 | 11:27:02 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 64500 |
| chaos-results | cdb7eb01 | 11:33:17 | payment-service, order-service | C01 | diagnosed | payment-service, config_error (0.85) | 159178 |
| chaos-results | d42f274e | 11:47:32 | inventory-service, order-service, api-gateway, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 321017 |
| chaos-results | 5858f3f6 | 11:57:17 | order-service, payment-service | C02 | diagnosed | payment-service, config_error (0.85) | 164054 |
| chaos-results | 6e0afb54 | 12:10:17 | inventory-service, order-service | C03 | escalated | best guess: inventory-service, transient (0.35) | 262314 |
| chaos-results | daf20d85 | 12:17:47 | order-service, api-gateway | C03 | diagnosed | order-service, resource_saturation (0.85) | 270888 |
