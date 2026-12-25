| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 78.5 s (joined an incident opened before the fault) | api-gateway, config_error (0.90) | ✓ | 115.8 s | 290436 |
| C11 | order-service, transient | ✓ | api-gateway, 65.3 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 226.8 s | 159102 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 68.3 s | payment-service, external_dependency (0.85) | ✓ | 270.9 s | 62248 |

- **The agent: 2 of 3 correct** (target ≥ 8: missed); median 193.35 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 5 (0 outside any fault's window), 632740 tokens, 32 model calls; cited ids found in the evidence: 34 of 34

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | d8c52cc8 | 09:04:02 | order-service, payment-service, api-gateway, inventory-service | C10 | diagnosed | api-gateway, config_error (0.90) | 290436 |
| chaos-results | faaf9048 | 09:19:17 | api-gateway | C10 | diagnosed | api-gateway, transient (0.85) | 55415 |
| chaos-results | dbfb0dde | 09:31:02 | inventory-service, api-gateway | C11 | diagnosed | inventory-service, transient (0.85) | 159102 |
| chaos-results | 6b9ebca3 | 09:52:47 | payment-service, order-service | C12 | diagnosed | payment-service, external_dependency (0.85) | 62248 |
| chaos-results | dcd8666a | 10:01:17 | payment-service, inventory-service, api-gateway | C12 | diagnosed | payment-service, external_dependency (0.85) | 65539 |
