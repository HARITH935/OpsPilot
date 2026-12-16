| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C04 | payment-service, network_latency | ✓ | order-service, 107.2 s | order-service, transient (0.85) | ✗ | 270.5 s | 55226 |
| C05 | order-service, faulty_release | ✓ | order-service, 74.3 s | order-service, faulty_release (0.90) | ✓ | 635.6 s | 63171 |
| C06 | order-service, misconfigured_pool | ✓ | payment-service, 7.6 s (joined an incident opened before the fault) | inventory-service, code_bug (0.90) | ✗ | 39.8 s | 67201 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 635.6 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 3, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 3; incidents opened by an alarm before the fault: 1
- Every incident: 4 (0 outside any fault's window), 197142 tokens, 13 model calls; cited ids found in the evidence: 21 of 21

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0026).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | f32b56a0 | 13:44:17 | order-service, payment-service | C04 | diagnosed | order-service, transient (0.85) | 55226 |
| chaos-results | b97deb66 | 14:04:32 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 63171 |
| chaos-results | 1c7055c4 | 14:23:17 | inventory-service, payment-service | C06 | diagnosed | inventory-service, code_bug (0.90) | 67201 |
| chaos-results | 14327098 | 14:30:02 | payment-service | C06 | escalated | best guess: order-service, config_error (0.69) | 11544 |
