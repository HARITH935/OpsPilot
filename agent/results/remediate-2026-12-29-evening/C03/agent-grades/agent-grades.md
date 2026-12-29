| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C03 | order-service, missing_index | ✓ | order-service, 68.3 s (joined an incident opened before the fault) | order-service, transient (0.88) | ✗ | 393.4 s | 208099 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 3 (1 outside any fault's window), 353232 tokens, 20 model calls; cited ids found in the evidence: 21 of 21

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 352f49ed | 12:26:02 | order-service, payment-service, api-gateway | none (a false alarm) | diagnosed | order-service, transient (0.85) | 74640 |
| chaos-results | 4afac76e | 12:33:02 | inventory-service, order-service, api-gateway | C03 | diagnosed | order-service, transient (0.88) | 208099 |
| chaos-results | 75e3959b | 13:06:17 | order-service, inventory-service, api-gateway | C03 | diagnosed | order-service, faulty_release (0.85) | 70493 |
