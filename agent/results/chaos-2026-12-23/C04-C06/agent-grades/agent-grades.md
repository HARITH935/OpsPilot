| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C04 | payment-service, network_latency | ✓ | order-service, 94.1 s | best guess: payment-service, misconfigured_pool (0.50) | escalated | 277.1 s | 366381 |
| C05 | order-service, faulty_release | ✓ | order-service, 73.1 s | order-service, faulty_release (0.90) | ✓ | 784.1 s | 354304 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 71.2 s | order-service, transient (0.85) | ✗ | 303.4 s | 230130 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 784.1 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 3 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 3 (0 outside any fault's window), 950815 tokens, 38 model calls; cited ids found in the evidence: 40 of 40

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | d4204c20 | 11:24:17 | order-service, payment-service | C04 | escalated | best guess: payment-service, misconfigured_pool (0.50) | 366381 |
| chaos-results | f9385f59 | 11:44:17 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 354304 |
| chaos-results | f43bbfa4 | 12:05:32 | api-gateway, inventory-service, payment-service | C06 | diagnosed | order-service, transient (0.85) | 230130 |
