| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C05 | order-service, faulty_release | ✓ | order-service, 69.1 s | order-service, code_bug (0.85) | ✗ | 108.3 s | 131666 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 2 (0 outside any fault's window), 279162 tokens, 16 model calls; cited ids found in the evidence: 14 of 14

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 7a841ce4 | 10:50:17 | order-service, api-gateway | C05 | diagnosed | order-service, code_bug (0.85) | 131666 |
| chaos-results | 1e2e8c1f | 10:55:32 | api-gateway, order-service | C05 | diagnosed | order-service, faulty_release (0.85) | 147496 |
