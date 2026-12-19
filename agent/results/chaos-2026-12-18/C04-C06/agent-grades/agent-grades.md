| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C04 | payment-service, network_latency | ✓ | order-service, 85.1 s | payment-service, transient (0.85) | ✗ | 445.3 s | 191987 |
| C05 | order-service, faulty_release | ✓ | order-service, 68.1 s | order-service, faulty_release (0.90) | ✓ | 486.3 s | 209181 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 81.2 s | best guess: inventory-service, transient (0.35) | escalated | 239 s | 178331 |

- **The agent: 1 of 3 correct** (target ≥ 8: missed); median 486.3 s from the fault to a correct conclusion
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 2, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 2 of 3; incidents opened by an alarm before the fault: 0
- Every incident: 4 (0 outside any fault's window), 624033 tokens, 39 model calls; cited ids found in the evidence: 24 of 24

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 6b4de671 | 09:12:17 | order-service, payment-service | C04 | diagnosed | payment-service, transient (0.85) | 191987 |
| chaos-results | e3c00d53 | 09:32:17 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 209181 |
| chaos-results | 498a8788 | 09:53:32 | api-gateway, inventory-service | C06 | escalated | best guess: inventory-service, transient (0.35) | 178331 |
| chaos-results | 91e23861 | 10:01:17 | api-gateway, inventory-service, payment-service | C06 | diagnosed | order-service, dependency_down (0.85) | 44534 |
