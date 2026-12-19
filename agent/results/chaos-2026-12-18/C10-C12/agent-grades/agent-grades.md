| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 79.5 s | api-gateway, config_error (0.90) | ✓ | 110.2 s | 48002 |
| C11 | order-service, transient | ✓ | api-gateway, 67.2 s |  | escalated | 91.1 s | 51904 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 70.3 s | payment-service, faulty_release (0.90) | ✗ | 614.6 s | 191385 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 110.2 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 4 (0 outside any fault's window), 334962 tokens, 24 model calls; cited ids found in the evidence: 20 of 20

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 6d765607 | 09:13:47 | api-gateway, inventory-service | C10 | diagnosed | api-gateway, config_error (0.90) | 48002 |
| chaos-results | aa83307b | 09:20:32 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 43671 |
| chaos-results | e39c3988 | 09:34:02 | api-gateway | C11 | escalated |  | 51904 |
| chaos-results | e41fb9f2 | 09:54:17 | payment-service, order-service | C12 | diagnosed | payment-service, faulty_release (0.90) | 191385 |
