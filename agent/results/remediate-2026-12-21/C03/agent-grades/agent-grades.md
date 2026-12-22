| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C03 | order-service, missing_index | ✓ | order-service, 70.2 s | order-service, transient (0.85) | ✗ | 729.9 s | 182219 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 3 (0 outside any fault's window), 284702 tokens, 19 model calls; cited ids found in the evidence: 32 of 32

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 0b4467b2 | 15:57:02 | order-service, inventory-service | C03 | diagnosed | order-service, transient (0.85) | 182219 |
| chaos-results | 2b52e5fa | 16:22:17 | order-service | C03 | diagnosed | order-service, transient (0.90) | 38168 |
| chaos-results | dea50577 | 16:28:02 | order-service, api-gateway | C03 | diagnosed | order-service, transient (0.85) | 64315 |
