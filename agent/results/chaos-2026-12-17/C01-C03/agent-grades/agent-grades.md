| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 65.3 s | payment-service, config_error (0.90) | ✓ | 148.6 s | 125446 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 69.3 s | best guess: inventory-service, dependency_down (0.69) | escalated | 483.6 s | 186971 |
| C03 | order-service, missing_index | ✓ | inventory-service, 76.3 s | order-service, faulty_release (0.85) | ✗ | 146.1 s | 82785 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 148.6 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 3 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 5 (0 outside any fault's window), 541600 tokens, 41 model calls; cited ids found in the evidence: 32 of 32

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 4af475b5 | 12:29:47 | payment-service, inventory-service | C01 | diagnosed | payment-service, config_error (0.90) | 125446 |
| chaos-results | 94fe5642 | 12:36:32 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 104464 |
| chaos-results | 029d183c | 12:50:17 | inventory-service, order-service, payment-service | C02 | escalated | best guess: inventory-service, dependency_down (0.69) | 186971 |
| chaos-results | 4dfac531 | 13:14:02 | inventory-service, order-service | C03 | diagnosed | order-service, faulty_release (0.85) | 82785 |
| chaos-results | e282db5e | 13:21:17 | inventory-service | C03 | diagnosed | inventory-service, code_bug (0.85) | 41934 |
