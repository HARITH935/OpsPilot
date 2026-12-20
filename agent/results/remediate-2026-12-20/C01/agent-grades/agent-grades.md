| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 68.1 s | payment-service, config_error (0.90) | ✓ | 79.8 s | 48506 |

- **The agent: 1 of 1 correct** (target ≥ 8: missed); median 79.8 s from the fault to a correct conclusion
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 1 (0 outside any fault's window), 48506 tokens, 4 model calls; cited ids found in the evidence: 5 of 5

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 7bd38694 | 10:50:17 | payment-service | C01 | resolved | payment-service, config_error (0.90) | 48506 |
