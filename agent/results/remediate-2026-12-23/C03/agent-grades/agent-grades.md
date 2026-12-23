| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C03 | order-service, missing_index | ✓ | order-service, 75.2 s | order-service, faulty_release (0.85) | ✗ | 710.4 s | 306938 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 4 (1 outside any fault's window), 554103 tokens, 28 model calls; cited ids found in the evidence: 18 of 18

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 9f0fcc7e | 12:44:02 | api-gateway | none (a false alarm) | escalated |  | 119665 |
| chaos-results | 8ffd8f09 | 12:53:17 | order-service, inventory-service | C03 | diagnosed | order-service, faulty_release (0.85) | 306938 |
| chaos-results | c0e79917 | 13:18:47 | order-service | C03 | diagnosed | order-service, transient (0.85) | 60706 |
| chaos-results | 60f5657e | 13:24:02 | order-service | C03 | diagnosed | order-service, transient (0.85) | 66794 |
