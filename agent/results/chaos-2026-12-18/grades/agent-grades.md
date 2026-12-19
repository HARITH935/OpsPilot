| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | inventory-service, 86.2 s | payment-service, config_error (0.95) | ✓ | 592.1 s | 235856 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 79.3 s | inventory-service, transient (0.85) | ✗ | 101.5 s | 42678 |
| C03 | order-service, missing_index | ✓ | inventory-service, 81.3 s | inventory-service, transient (0.80) | ✗ | 110.7 s | 68369 |
| C04 | payment-service, network_latency | ✓ | order-service, 85.1 s | payment-service, transient (0.85) | ✗ | 445.3 s | 191987 |
| C05 | order-service, faulty_release | ✓ | order-service, 68.1 s | order-service, faulty_release (0.90) | ✓ | 486.3 s | 209181 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 81.2 s | best guess: inventory-service, transient (0.35) | escalated | 239 s | 178331 |
| C07 | inventory-service, slow_consumer | ✓ | order-service, 106.2 s (joined an incident opened before the fault) | inventory-service, code_bug (0.90) | ✗ | 124.7 s | 217911 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 66.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 84.2 s | 223986 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 79.5 s | api-gateway, config_error (0.90) | ✓ | 110.2 s | 48002 |
| C11 | order-service, transient | ✓ | api-gateway, 67.2 s |  | escalated | 91.1 s | 51904 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 70.3 s | payment-service, faulty_release (0.90) | ✗ | 614.6 s | 191385 |

- **The agent: 3 of 12 correct** (target ≥ 8: missed); median 486.3 s from the fault to a correct conclusion
- The detector alerted on 11; the agent's incident held the alert in 11; diagnosed 9, escalated 2 (best guess right in 0)
- The right root service (conclusion or guess): 7 of 12; incidents opened by an alarm before the fault: 2
- Every incident: 18 (3 outside any fault's window), 2025375 tokens, 137 model calls; cited ids found in the evidence: 107 of 107

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | f356b0a1 | 09:14:17 | inventory-service, payment-service, order-service | C01 | diagnosed | payment-service, config_error (0.95) | 235856 |
| chaos-results-C01-C03 | fe9ca007 | 09:34:47 | inventory-service | C02 | diagnosed | inventory-service, transient (0.85) | 42678 |
| chaos-results-C01-C03 | 9ae540b3 | 09:40:02 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 42428 |
| chaos-results-C01-C03 | 20d02ff0 | 09:46:17 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 42949 |
| chaos-results-C01-C03 | a3b053bd | 09:58:32 | inventory-service, order-service, api-gateway | C03 | diagnosed | inventory-service, transient (0.80) | 68369 |
| chaos-results-C01-C03 | 4e8f9942 | 10:04:17 | inventory-service, api-gateway | C03 | diagnosed | inventory-service, transient (0.80) | 104825 |
| chaos-results-C04-C06 | 6b4de671 | 09:12:17 | order-service, payment-service | C04 | diagnosed | payment-service, transient (0.85) | 191987 |
| chaos-results-C04-C06 | e3c00d53 | 09:32:17 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 209181 |
| chaos-results-C04-C06 | 498a8788 | 09:53:32 | api-gateway, inventory-service | C06 | escalated | best guess: inventory-service, transient (0.35) | 178331 |
| chaos-results-C04-C06 | 91e23861 | 10:01:17 | api-gateway, inventory-service, payment-service | C06 | diagnosed | order-service, dependency_down (0.85) | 44534 |
| chaos-results-C07-C09 | 2697141a | 09:08:32 | payment-service, api-gateway, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.90) | 217911 |
| chaos-results-C07-C09 | 3e3d2083 | 09:39:32 | inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 45616 |
| chaos-results-C07-C09 | d1cff611 | 09:56:47 | order-service, inventory-service, api-gateway | C09 | diagnosed | inventory-service, transient (0.85) | 223986 |
| chaos-results-C07-C09 | 6f701bcc | 10:11:02 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 41762 |
| chaos-results-C10-C12 | 6d765607 | 09:13:47 | api-gateway, inventory-service | C10 | diagnosed | api-gateway, config_error (0.90) | 48002 |
| chaos-results-C10-C12 | aa83307b | 09:20:32 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 43671 |
| chaos-results-C10-C12 | e39c3988 | 09:34:02 | api-gateway | C11 | escalated |  | 51904 |
| chaos-results-C10-C12 | e41fb9f2 | 09:54:17 | payment-service, order-service | C12 | diagnosed | payment-service, faulty_release (0.90) | 191385 |
