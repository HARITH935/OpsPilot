| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C07 | inventory-service, slow_consumer | ✓ | order-service, 141.3 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ |  | 285406 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 3 (1 outside any fault's window), 713886 tokens, 34 model calls; cited ids found in the evidence: 21 of 21

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 44b1c338 | 12:44:17 | order-service, payment-service, api-gateway | none (a false alarm) | diagnosed | order-service, transient (0.85) | 232348 |
| chaos-results | 914274b0 | 12:50:02 | order-service, inventory-service, payment-service | C07 | diagnosed | inventory-service, code_bug (0.85) | 285406 |
| chaos-results | 94c7b5c1 | 13:27:32 | payment-service | C07 | diagnosed | payment-service, transient (0.85) | 196132 |
