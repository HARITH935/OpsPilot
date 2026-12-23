| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 84.3 s | payment-service, config_error (0.90) | ✓ | 104.8 s | 65149 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 82.3 s |  | escalated | 488.6 s | 31523 |
| C03 | order-service, missing_index | ✓ | order-service, 60.4 s (joined an incident opened before the fault) |  | escalated | 608.7 s |  |
| C04 | payment-service, network_latency | ✓ | order-service, 67.2 s | best guess: order-service, code_bug (0.69) | escalated | 450.1 s | 91624 |
| C05 | order-service, faulty_release | ✓ | order-service, 74.2 s | best guess: order-service, code_bug (0.69) | escalated | 676.5 s | 40302 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 58.6 s (joined an incident opened before the fault) |  | escalated | 232.1 s |  |
| C07 | inventory-service, slow_consumer | ✗ | payment-service, 23.2 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 70.3 s | 285509 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 65.2 s (joined an incident opened before the fault) | best guess: inventory-service, transient (0.69) | escalated | 366.2 s | 73496 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 83.2 s | api-gateway, config_error (0.85) | ✓ | 240.8 s | 64883 |
| C11 | order-service, transient | ✓ | api-gateway, 70.2 s |  | escalated | 151.7 s |  |
| C12 | payment-service, external_dependency | ✓ | payment-service, 73.2 s | best guess: payment-service, external_dependency (0.69) | escalated | 403.4 s | 22353 |

- **The agent: 2 of 12 correct** (target ≥ 8: missed); median 172.8 s from the fault to a correct conclusion
- The detector alerted on 11; the agent's incident held the alert in 11; diagnosed 3, escalated 8 (best guess right in 1)
- The right root service (conclusion or guess): 4 of 12; incidents opened by an alarm before the fault: 4
- Every incident: 16 (2 outside any fault's window), 892483 tokens, 44 model calls; cited ids found in the evidence: 85 of 85

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | 73d4df56 | 13:58:17 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 65149 |
| chaos-results-C01-C03 | 396aab82 | 14:05:02 | payment-service | C01 | escalated | best guess: payment-service, config_error (0.69) | 46688 |
| chaos-results-C01-C03 | 23318e6c | 14:18:47 | inventory-service, order-service, payment-service | C02 | escalated |  | 31523 |
| chaos-results-C01-C03 | 40bdb2ca | 14:40:32 | inventory-service, order-service, api-gateway | C03 | escalated |  |  |
| chaos-results-C04-C06 | 181390b9 | 13:58:32 | order-service, payment-service | C04 | escalated | best guess: order-service, code_bug (0.69) | 91624 |
| chaos-results-C04-C06 | 9b26a1a5 | 14:19:02 | order-service, api-gateway, payment-service | C05 | escalated | best guess: order-service, code_bug (0.69) | 40302 |
| chaos-results-C04-C06 | a9ec51f9 | 14:36:47 | api-gateway, order-service, inventory-service, payment-service | C06 | escalated |  |  |
| chaos-results-C07-C09 | 57356ce3 | 13:49:02 | payment-service, order-service, inventory-service | C07 | diagnosed | order-service, transient (0.85) | 285509 |
| chaos-results-C07-C09 | 98e287f7 | 14:10:02 | order-service, inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 110362 |
| chaos-results-C07-C09 | 2f1cb27f | 14:22:47 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 31885 |
| chaos-results-C07-C09 | c9e264c9 | 14:32:32 | inventory-service, api-gateway | C09 | escalated | best guess: inventory-service, transient (0.69) | 73496 |
| chaos-results-C10-C12 | 39547dfd | 13:58:47 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 64883 |
| chaos-results-C10-C12 | b6d13c6f | 14:05:17 | api-gateway | C10 | escalated | best guess: api-gateway, config_error (0.69) | 28709 |
| chaos-results-C10-C12 | b3947a88 | 14:19:02 | api-gateway | C11 | escalated |  |  |
| chaos-results-C10-C12 | e9a1a117 | 14:39:17 | payment-service, order-service | C12 | escalated | best guess: payment-service, external_dependency (0.69) | 22353 |
| chaos-results-C10-C12 | df9e46ed | 14:47:17 | payment-service | C12 | escalated |  |  |
