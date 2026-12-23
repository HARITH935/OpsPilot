| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 65.1 s | api-gateway, config_error (0.90) | ✓ | 189.2 s | 47199 |
| C11 | order-service, transient | ✓ | api-gateway, 74.1 s | api-gateway, config_error (0.85) | ✗ | 85.8 s | 72932 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 73.1 s | payment-service, faulty_release (0.95) | ✗ | 601.3 s | 283777 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 189.2 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 4 (0 outside any fault's window), 466975 tokens, 23 model calls; cited ids found in the evidence: 32 of 32

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 351bb303 | 11:25:17 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 47199 |
| chaos-results | 89a61e5a | 11:31:47 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 63067 |
| chaos-results | 514a128d | 11:45:47 | api-gateway | C11 | diagnosed | api-gateway, config_error (0.85) | 72932 |
| chaos-results | 8ab2b9f9 | 12:06:02 | payment-service, order-service | C12 | diagnosed | payment-service, faulty_release (0.95) | 283777 |
