| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C10 | api-gateway, config_error | ✓ | api-gateway, 83.2 s | api-gateway, config_error (0.85) | ✓ | 240.8 s | 64883 |
| C11 | order-service, transient | ✓ | api-gateway, 70.2 s |  | escalated | 151.7 s |  |
| C12 | payment-service, external_dependency | ✓ | payment-service, 73.2 s | best guess: payment-service, external_dependency (0.69) | escalated | 403.4 s | 22353 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 240.8 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 1, escalated 2 (best guess right in 1)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 5 (0 outside any fault's window), 115945 tokens, 7 model calls; cited ids found in the evidence: 24 of 24

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 39547dfd | 13:58:47 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 64883 |
| chaos-results | b6d13c6f | 14:05:17 | api-gateway | C10 | escalated | best guess: api-gateway, config_error (0.69) | 28709 |
| chaos-results | b3947a88 | 14:19:02 | api-gateway | C11 | escalated |  |  |
| chaos-results | e9a1a117 | 14:39:17 | payment-service, order-service | C12 | escalated | best guess: payment-service, external_dependency (0.69) | 22353 |
| chaos-results | df9e46ed | 14:47:17 | payment-service | C12 | escalated |  |  |
