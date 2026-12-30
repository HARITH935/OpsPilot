| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C08 | inventory-service, resource_saturation | ✓ | api-gateway, 223.2 s (joined an incident opened before the fault) | inventory-service, dependency_down (0.85) | ✗ | 234 s | 134763 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 2 (1 outside any fault's window), 187104 tokens, 12 model calls; cited ids found in the evidence: 19 of 19

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 06cf2e40 | 02:58:47 | api-gateway | none (a false alarm) | diagnosed | api-gateway, transient (0.85) | 52341 |
| chaos-results | 5a96d2f4 | 03:03:47 | inventory-service, api-gateway, payment-service | C08 | escalated | inventory-service, dependency_down (0.85) | 134763 |
