| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✓ | inventory-service, 25.3 s (joined an incident opened before the fault) | inventory-service, code_bug (0.90) | ✗ | 98.3 s | 203281 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 2 (0 outside any fault's window), 371925 tokens, 24 model calls; cited ids found in the evidence: 11 of 11

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 985ff63e | 14:46:32 | payment-service, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.90) | 203281 |
| chaos-results | f861049f | 15:11:02 | payment-service | C07 | diagnosed | payment-service, transient (0.85) | 168644 |
