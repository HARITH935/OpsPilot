| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C04 | payment-service, network_latency | ✓ | order-service, 63.2 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 81 s | 116800 |
| C05 | order-service, faulty_release | ✓ | order-service, 76.2 s | best guess: order-service, faulty_release (0.69) | escalated | 614.6 s | 202600 |
| C06 | order-service, misconfigured_pool | ✓ | payment-service, 84.5 s (joined an incident opened before the fault) | best guess: order-service, misconfigured_pool (0.69) | escalated | 554.3 s | 188953 |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 1, escalated 2 (best guess right in 2)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 2
- Every incident: 3 (0 outside any fault's window), 508353 tokens, 30 model calls; cited ids found in the evidence: 33 of 33

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 9ad2a3e8 | 10:50:02 | payment-service, order-service | C04 | diagnosed | order-service, transient (0.85) | 116800 |
| chaos-results | 97cc8217 | 11:15:02 | order-service, api-gateway, payment-service | C05 | escalated | best guess: order-service, faulty_release (0.69) | 202600 |
| chaos-results | 4071e179 | 11:33:47 | inventory-service, payment-service | C06 | escalated | best guess: order-service, misconfigured_pool (0.69) | 188953 |
