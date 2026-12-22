| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 99.2 s | payment-service, config_error (0.90) | ✓ | 134.7 s | 50269 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 68.1 s | inventory-service, resource_saturation (0.85) | ✗ | 381.5 s | 113912 |
| C03 | order-service, missing_index | ✓ | inventory-service, 31.1 s | order-service, faulty_release (0.85) | ✗ | 545.8 s | 212593 |
| C04 | payment-service, network_latency | ✓ | order-service, 107.2 s | order-service, transient (0.85) | ✗ | 164.9 s | 75026 |
| C05 | order-service, faulty_release | ✓ | order-service, 66.2 s | order-service, faulty_release (0.90) | ✓ | 661.7 s | 231179 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 78.3 s | order-service, transient (0.85) | ✗ | 220.6 s | 163461 |
| C07 | inventory-service, slow_consumer | ✓ | order-service, 86.2 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 246.1 s | 193773 |
| C08 | inventory-service, resource_saturation | ✓ |  |  | no alert |  |  |
| C09 | redis, dependency_down | ✓ | api-gateway, 63.2 s (joined an incident opened before the fault) | redis, transient (0.85) | ✗ | 78.1 s | 109250 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 83.3 s | api-gateway, config_error (0.90) | ✓ | 193.3 s | 115120 |
| C11 | order-service, transient | ✓ | api-gateway, 67.3 s | api-gateway, config_error (0.90) | ✗ | 82 s | 48056 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 70.3 s | payment-service, config_error (0.90) | ✗ | 198.6 s | 143585 |

- **The agent: 3 of 12 correct** (target ≥ 8: missed); median 193.3 s from the fault to a correct conclusion
- The detector alerted on 11; the agent's incident held the alert in 11; diagnosed 11, escalated 0 (best guess right in 0)
- The right root service (conclusion or guess): 9 of 12; incidents opened by an alarm before the fault: 2
- Every incident: 18 (3 outside any fault's window), 1811163 tokens, 132 model calls; cited ids found in the evidence: 124 of 124

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | 16d36bfd | 12:11:02 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 50269 |
| chaos-results-C01-C03 | c39e2303 | 12:17:17 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 41979 |
| chaos-results-C01-C03 | e74d27cc | 12:31:17 | inventory-service, order-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 113912 |
| chaos-results-C01-C03 | 6bb83011 | 12:42:02 | order-service | none (a false alarm) | diagnosed | order-service, transient (0.85) | 40704 |
| chaos-results-C01-C03 | 9103bc45 | 12:53:32 | inventory-service, order-service | C03 | diagnosed | order-service, faulty_release (0.85) | 212593 |
| chaos-results-C04-C06 | 2dc05cf5 | 12:12:32 | order-service, payment-service | C04 | diagnosed | order-service, transient (0.85) | 75026 |
| chaos-results-C04-C06 | e4f73328 | 12:18:17 | payment-service | C04 | diagnosed | payment-service, transient (0.85) | 39049 |
| chaos-results-C04-C06 | 0ab55407 | 12:32:32 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 231179 |
| chaos-results-C04-C06 | 941299b2 | 12:54:17 | api-gateway, inventory-service, payment-service | C06 | diagnosed | order-service, transient (0.85) | 163461 |
| chaos-results-C07-C09 | 18aa24b7 | 12:04:17 | payment-service | none (a false alarm) | diagnosed | payment-service, transient (0.85) | 43630 |
| chaos-results-C07-C09 | a21f3592 | 12:10:17 | order-service, inventory-service, payment-service | C07 | diagnosed | inventory-service, code_bug (0.85) | 193773 |
| chaos-results-C07-C09 | 5a028816 | 12:32:47 | inventory-service | none (a false alarm) | diagnosed | inventory-service, transient (0.85) | 43423 |
| chaos-results-C07-C09 | 6ad40a25 | 12:53:17 | inventory-service, api-gateway | C09 | diagnosed | redis, transient (0.85) | 109250 |
| chaos-results-C10-C12 | 6d89ad67 | 12:13:02 | api-gateway, inventory-service | C10 | diagnosed | api-gateway, config_error (0.90) | 115120 |
| chaos-results-C10-C12 | 6491345c | 12:19:32 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 42284 |
| chaos-results-C10-C12 | dcf138a2 | 12:33:17 | api-gateway | C11 | diagnosed | api-gateway, config_error (0.90) | 48056 |
| chaos-results-C10-C12 | e1eedc8a | 12:53:32 | payment-service, order-service | C12 | diagnosed | payment-service, config_error (0.90) | 143585 |
| chaos-results-C10-C12 | 4fc2f0e2 | 13:02:32 | payment-service, inventory-service | C12 | diagnosed | payment-service, config_error (0.85) | 103870 |
