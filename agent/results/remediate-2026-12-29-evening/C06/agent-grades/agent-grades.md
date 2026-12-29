| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C06 | order-service, misconfigured_pool | ✓ | payment-service, 69.1 s (joined an incident opened before the fault) | order-service, config_error (0.90) | ✗ | 161.1 s | 173899 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 1, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 1
- Every incident: 3 (1 outside any fault's window), 312182 tokens, 16 model calls; cited ids found in the evidence: 24 of 24

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 3c88802a | 12:25:47 | order-service, payment-service, api-gateway | none (a false alarm) | diagnosed | order-service, resource_saturation (0.85) | 79873 |
| chaos-results | 7099677f | 12:33:32 | inventory-service, payment-service, api-gateway | C06 | resolved | order-service, config_error (0.90) | 173899 |
| chaos-results | 7ab3e666 | 12:43:32 | payment-service | C06 | diagnosed | order-service, config_error (0.85) | 58410 |
