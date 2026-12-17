| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 84.2 s | payment-service, faulty_release (0.90) | ✗ | 90.2 s | 22200 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 66.1 s | inventory-service, transient (0.85) | ✗ | 83.9 s | 19124 |
| C03 | order-service, missing_index | ✓ | order-service, 74.1 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 556.7 s | 53393 |
| C04 | payment-service, network_latency | ✓ | order-service, 107.2 s | order-service, transient (0.85) | ✗ | 270.5 s | 55226 |
| C05 | order-service, faulty_release | ✓ | order-service, 74.3 s | order-service, faulty_release (0.90) | ✓ | 635.6 s | 63171 |
| C06 | order-service, misconfigured_pool | ✓ | payment-service, 7.6 s (joined an incident opened before the fault) | inventory-service, code_bug (0.90) | ✗ | 39.8 s | 67201 |
| C07 | inventory-service, slow_consumer | ✓ | order-service, 127.2 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 130.1 s | 62012 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 64.1 s (joined an incident opened before the fault) | redis, transient (0.85) | ✗ | 94.7 s | 53582 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 73.1 s | api-gateway, config_error (0.90) | ✓ | 86.7 s | 22360 |
| C11 | order-service, transient | ✓ | api-gateway, 61.2 s |  | escalated | 74.8 s |  |
| C12 | payment-service, external_dependency | ✓ | payment-service, 70.2 s | payment-service, faulty_release (0.90) | ✗ | 117.6 s | 47431 |

- **The agent: 2 of 12 correct** (target ≥ 8: missed); median 361.15 s from the fault to a correct conclusion
- The detector alerted on 11; the agent's incident held the alert in 11; diagnosed 10, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 7 of 12; incidents opened by an alarm before the fault: 4
- Every incident: 18 (1 outside any fault's window), 660157 tokens, 48 model calls; cited ids found in the evidence: 115 of 115

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0026).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | f7dedc2d | 13:42:32 | payment-service | C01 | diagnosed | payment-service, faulty_release (0.90) | 22200 |
| chaos-results-C01-C03 | d008d1e8 | 13:48:32 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 22167 |
| chaos-results-C01-C03 | 6cda5f64 | 14:02:47 | inventory-service | C02 | diagnosed | inventory-service, transient (0.85) | 19124 |
| chaos-results-C01-C03 | d25a87dc | 14:08:02 | order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 42568 |
| chaos-results-C01-C03 | 51161e68 | 14:23:17 | inventory-service, order-service, api-gateway | C03 | diagnosed | inventory-service, transient (0.85) | 53393 |
| chaos-results-C04-C06 | f32b56a0 | 13:44:17 | order-service, payment-service | C04 | diagnosed | order-service, transient (0.85) | 55226 |
| chaos-results-C04-C06 | b97deb66 | 14:04:32 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 63171 |
| chaos-results-C04-C06 | 1c7055c4 | 14:23:17 | inventory-service, payment-service | C06 | diagnosed | inventory-service, code_bug (0.90) | 67201 |
| chaos-results-C04-C06 | 14327098 | 14:30:02 | payment-service | C06 | escalated | best guess: order-service, config_error (0.69) | 11544 |
| chaos-results-C07-C09 | a61cefed | 13:37:32 | payment-service, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.85) | 62012 |
| chaos-results-C07-C09 | 58574c42 | 13:48:32 | payment-service, order-service | C07 | diagnosed | payment-service, transient (0.85) | 58317 |
| chaos-results-C07-C09 | 4fb3d121 | 14:04:47 | inventory-service | none (a false alarm) | diagnosed | inventory-service, code_bug (0.85) | 21110 |
| chaos-results-C07-C09 | 090fda92 | 14:22:47 | inventory-service, api-gateway | C09 | diagnosed | redis, transient (0.85) | 53582 |
| chaos-results-C07-C09 | 1e42f60e | 14:34:47 | order-service | C09 | diagnosed | order-service, transient (0.90) | 19197 |
| chaos-results-C10-C12 | 695371a3 | 13:42:17 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 22360 |
| chaos-results-C10-C12 | 756c9cdf | 13:48:47 | api-gateway | C10 | diagnosed | api-gateway, faulty_release (0.90) | 19554 |
| chaos-results-C10-C12 | 004525af | 14:02:32 | api-gateway | C11 | escalated |  |  |
| chaos-results-C10-C12 | f156e666 | 14:22:47 | payment-service, order-service | C12 | diagnosed | payment-service, faulty_release (0.90) | 47431 |
