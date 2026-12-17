| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 73.1 s | api-gateway, config_error (0.90) | ✓ | 86.7 s | 22360 |
| C11 | order-service, transient | ✓ | api-gateway, 61.2 s |  | escalated | 74.8 s |  |
| C12 | payment-service, external_dependency | ✓ | payment-service, 70.2 s | payment-service, faulty_release (0.90) | ✗ | 117.6 s | 47431 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 86.7 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 4 (0 outside any fault's window), 89345 tokens, 7 model calls; cited ids found in the evidence: 20 of 20

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0026).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 695371a3 | 13:42:17 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 22360 |
| chaos-results | 756c9cdf | 13:48:47 | api-gateway | C10 | diagnosed | api-gateway, faulty_release (0.90) | 19554 |
| chaos-results | 004525af | 14:02:32 | api-gateway | C11 | escalated |  |  |
| chaos-results | f156e666 | 14:22:47 | payment-service, order-service | C12 | diagnosed | payment-service, faulty_release (0.90) | 47431 |
