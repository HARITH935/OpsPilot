| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C02 | inventory-service, code_bug | ✓ | inventory-service, 73.2 s | best guess: inventory-service, transient (0.69) | escalated | 439.9 s | 10552 |

- **The agent: 0 of 1 correct** (target ≥ 8: missed)
- The detector alerted on 1; the agent's incident held the alert in 1; diagnosed 0, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 1 of 1; incidents opened by an alarm before the fault: 0
- Every incident: 6 (1 outside any fault's window), 400326 tokens, 33 model calls; cited ids found in the evidence: 34 of 34

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results | a18eac18 | 15:52:02 | payment-service | none (a false alarm) | diagnosed | payment-service, transient (0.85) | 44299 |
| chaos-results | d4f20b5e | 15:59:32 | inventory-service | C02 | escalated | best guess: inventory-service, transient (0.69) | 10552 |
| chaos-results | 178981d6 | 16:04:47 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 109259 |
| chaos-results | e3505818 | 16:18:32 | order-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 42899 |
| chaos-results | f0aa24ca | 16:24:32 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.90) | 76146 |
| chaos-results | 79ba8149 | 16:32:47 | api-gateway, order-service | C02 | diagnosed | inventory-service, dependency_down (0.85) | 117171 |
