| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 75.2 s | payment-service, config_error (0.90) | ✓ | 128 s | 48712 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 74.1 s | inventory-service, resource_saturation (0.90) | ✗ | 536 s | 183179 |
| C03 | order-service, missing_index | ✓ | order-service, 77.2 s | order-service, transient (0.85) | ✗ | 87 s | 52729 |
| C04 | payment-service, network_latency | ✓ | order-service, 68.1 s | payment-service, transient (0.88) | ✗ | 299.7 s | 198135 |
| C05 | order-service, faulty_release | ✓ | order-service, 76.2 s | order-service, faulty_release (0.90) | ✓ | 666.4 s | 236952 |
| C06 | order-service, misconfigured_pool | ✓ | inventory-service, 73.3 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 100.4 s | 195071 |
| C07 | inventory-service, slow_consumer | ✓ | order-service, 100.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 122.1 s | 120533 |
| C08 | inventory-service, resource_saturation | ✓ | inventory-service, 66.2 s (joined an incident opened before the fault) | inventory-service, transient (0.88) | ✗ | 96.2 s | 118258 |
| C09 | redis, dependency_down | ✓ | api-gateway, 60.1 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 71.6 s | 120486 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 71.4 s | api-gateway, config_error (0.90) | ✓ | 164.6 s | 50301 |
| C11 | order-service, transient | ✓ | api-gateway, 65.2 s |  | escalated | 103.5 s | 62794 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 64.2 s | payment-service, config_error (0.90) | ✗ | 141.1 s | 107385 |

- **The agent: 3 of 12 correct** (target ≥ 8: missed); median 164.6 s from the fault to a correct conclusion
- The detector alerted on 12; the agent's incident held the alert in 12; diagnosed 11, escalated 1 (best guess right in 0)
- The right root service (conclusion or guess): 10 of 12; incidents opened by an alarm before the fault: 4
- Every incident: 21 (3 outside any fault's window), 2483431 tokens, 162 model calls; cited ids found in the evidence: 149 of 149

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | 3560b1b3 | 10:42:02 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 50055 |
| chaos-results-C01-C03 | c03311c6 | 10:50:47 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 48712 |
| chaos-results-C01-C03 | 45e0b7d8 | 10:57:02 | payment-service, order-service | C01 | diagnosed | payment-service, config_error (0.90) | 90422 |
| chaos-results-C01-C03 | e988e077 | 11:05:47 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 45901 |
| chaos-results-C01-C03 | 016b76f1 | 11:11:17 | inventory-service, api-gateway, order-service, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.90) | 183179 |
| chaos-results-C01-C03 | 15d9f09b | 11:21:32 | order-service | C02 | diagnosed | order-service, transient (0.85) | 92128 |
| chaos-results-C01-C03 | beab690e | 11:35:02 | order-service | C03 | diagnosed | order-service, transient (0.85) | 52729 |
| chaos-results-C01-C03 | 006c53c5 | 11:40:17 | inventory-service, order-service | C03 | diagnosed | order-service, transient (0.85) | 219795 |
| chaos-results-C04-C06 | 143e4a56 | 10:50:17 | order-service, payment-service | C04 | diagnosed | payment-service, transient (0.88) | 198135 |
| chaos-results-C04-C06 | 3abdfcca | 11:10:47 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 236952 |
| chaos-results-C04-C06 | 6c8710bc | 11:30:17 | api-gateway, inventory-service, payment-service | C06 | diagnosed | order-service, transient (0.85) | 195071 |
| chaos-results-C07-C09 | 967e82f9 | 10:41:17 | payment-service, order-service, api-gateway | none (a false alarm) | diagnosed | payment-service, transient (0.85) | 219988 |
| chaos-results-C07-C09 | 9b276aee | 10:48:17 | inventory-service, order-service | C07 | diagnosed | inventory-service, transient (0.85) | 120533 |
| chaos-results-C07-C09 | 2a5764cd | 10:55:47 | payment-service, api-gateway, order-service | C07 | diagnosed | payment-service, transient (0.80) | 180791 |
| chaos-results-C07-C09 | 57d8af00 | 11:13:02 | inventory-service | C08 | diagnosed | inventory-service, transient (0.88) | 118258 |
| chaos-results-C07-C09 | 114e6aa0 | 11:33:32 | inventory-service, api-gateway | C09 | diagnosed | inventory-service, transient (0.85) | 120486 |
| chaos-results-C10-C12 | 35b18daf | 10:50:47 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 50301 |
| chaos-results-C10-C12 | 0d1cffcd | 10:57:47 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 45404 |
| chaos-results-C10-C12 | 272e1bae | 11:11:02 | api-gateway, inventory-service | C11 | escalated |  | 62794 |
| chaos-results-C10-C12 | 1d82e7e7 | 11:31:17 | payment-service, order-service | C12 | diagnosed | payment-service, config_error (0.90) | 107385 |
| chaos-results-C10-C12 | 7cb3a9cc | 11:39:17 | payment-service | C12 | diagnosed | payment-service, external_dependency (0.85) | 44412 |
