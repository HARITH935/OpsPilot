| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 76.1 s | api-gateway, config_error (0.90) | ✓ | 101.9 s | 46582 |
| C11 | order-service, transient | ✓ | api-gateway, 65.1 s |  | escalated | 76.5 s | 26272 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 68.1 s | payment-service, config_error (0.90) | ✗ | 147.2 s | 102747 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 101.9 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 5 (0 outside any fault's window), 260437 tokens, 22 model calls; cited ids found in the evidence: 24 of 24

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | e3b0b8c2 | 10:52:32 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 46582 |
| chaos-results | 72fa6703 | 10:59:17 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 43660 |
| chaos-results | f9371f2e | 11:12:47 | api-gateway | C11 | escalated |  | 26272 |
| chaos-results | b0059421 | 11:33:02 | payment-service, order-service | C12 | diagnosed | payment-service, config_error (0.90) | 102747 |
| chaos-results | ebdd4c0e | 11:41:02 | payment-service | C12 | diagnosed | payment-service, external_dependency (0.85) | 41176 |
