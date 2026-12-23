| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C04 | payment-service, network_latency | ✓ | order-service, 67.2 s | best guess: order-service, code_bug (0.69) | escalated | 450.1 s | 91624 |
| C05 | order-service, faulty_release | ✓ | order-service, 74.2 s | best guess: order-service, code_bug (0.69) | escalated | 676.5 s | 40302 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 58.6 s (joined an incident opened before the fault) |  | escalated | 232.1 s |  |

- **The agent: 0 of 3 correct** (target ≥ 8: missed)
- The detector alerted on 3; the agent's incident held the alert in 3; diagnosed 0, escalated 3 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 3; incidents opened by an alarm before the fault: 1
- Every incident: 3 (0 outside any fault's window), 131926 tokens, 6 model calls; cited ids found in the evidence: 9 of 9

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | 181390b9 | 13:58:32 | order-service, payment-service | C04 | escalated | best guess: order-service, code_bug (0.69) | 91624 |
| chaos-results | 9b26a1a5 | 14:19:02 | order-service, api-gateway, payment-service | C05 | escalated | best guess: order-service, code_bug (0.69) | 40302 |
| chaos-results | a9ec51f9 | 14:36:47 | api-gateway, order-service, inventory-service, payment-service | C06 | escalated |  |  |
