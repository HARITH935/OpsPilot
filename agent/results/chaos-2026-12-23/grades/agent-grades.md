| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 72.4 s | payment-service, config_error (0.90) | ✓ | 97.2 s | 64500 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 70.2 s | inventory-service, resource_saturation (0.85) | ✗ | 364.9 s | 321017 |
| C03 | order-service, missing_index | ✓ | order-service, 72.2 s (joined an incident opened before the fault) | best guess: inventory-service, transient (0.35) | escalated | 95.2 s | 262314 |
| C04 | payment-service, network_latency | ✓ | order-service, 94.1 s | best guess: payment-service, misconfigured_pool (0.50) | escalated | 277.1 s | 366381 |
| C05 | order-service, faulty_release | ✓ | order-service, 73.1 s | order-service, faulty_release (0.90) | ✓ | 784.1 s | 354304 |
| C06 | order-service, misconfigured_pool | ✓ | api-gateway, 71.2 s | order-service, transient (0.85) | ✗ | 303.4 s | 230130 |
| C07 | inventory-service, slow_consumer | ✗ | payment-service, 8.6 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 80.5 s | 458242 |
| C08 | inventory-service, resource_saturation | ✓ | inventory-service, 66.4 s | inventory-service, dependency_down (0.85) | ✗ | 284 s | 167071 |
| C09 | redis, dependency_down | ✓ | api-gateway, 50.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ | 78.1 s | 162918 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 65.1 s | api-gateway, config_error (0.90) | ✓ | 189.2 s | 47199 |
| C11 | order-service, transient | ✓ | api-gateway, 74.1 s | api-gateway, config_error (0.85) | ✗ | 85.8 s | 72932 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 73.1 s | payment-service, faulty_release (0.95) | ✗ | 601.3 s | 283777 |

- **The agent: 3 of 12 correct** (target ≥ 8: missed); median 189.2 s from the fault to a correct conclusion
- The detector alerted on 12; the agent's incident held the alert in 12; diagnosed 10, escalated 2 (best guess right in 0)
- The right root service (conclusion or guess): 9 of 12; incidents opened by an alarm before the fault: 3
- Every incident: 17 (1 outside any fault's window), 3617801 tokens, 161 model calls; cited ids found in the evidence: 144 of 144

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | 1d0d43d2 | 11:27:02 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 64500 |
| chaos-results-C01-C03 | cdb7eb01 | 11:33:17 | payment-service, order-service | C01 | diagnosed | payment-service, config_error (0.85) | 159178 |
| chaos-results-C01-C03 | d42f274e | 11:47:32 | inventory-service, order-service, api-gateway, payment-service | C02 | diagnosed | inventory-service, resource_saturation (0.85) | 321017 |
| chaos-results-C01-C03 | 5858f3f6 | 11:57:17 | order-service, payment-service | C02 | diagnosed | payment-service, config_error (0.85) | 164054 |
| chaos-results-C01-C03 | 6e0afb54 | 12:10:17 | inventory-service, order-service | C03 | escalated | best guess: inventory-service, transient (0.35) | 262314 |
| chaos-results-C01-C03 | daf20d85 | 12:17:47 | order-service, api-gateway | C03 | diagnosed | order-service, resource_saturation (0.85) | 270888 |
| chaos-results-C04-C06 | d4204c20 | 11:24:17 | order-service, payment-service | C04 | escalated | best guess: payment-service, misconfigured_pool (0.50) | 366381 |
| chaos-results-C04-C06 | f9385f59 | 11:44:17 | order-service, api-gateway, payment-service | C05 | diagnosed | order-service, faulty_release (0.90) | 354304 |
| chaos-results-C04-C06 | f43bbfa4 | 12:05:32 | api-gateway, inventory-service, payment-service | C06 | diagnosed | order-service, transient (0.85) | 230130 |
| chaos-results-C07-C09 | 0e90b736 | 11:18:02 | api-gateway, order-service, payment-service | none (a false alarm) | diagnosed | payment-service, transient (0.85) | 169829 |
| chaos-results-C07-C09 | bf5b8ddd | 11:23:47 | inventory-service, payment-service, order-service, api-gateway | C07 | diagnosed | inventory-service, code_bug (0.85) | 458242 |
| chaos-results-C07-C09 | 70055067 | 11:45:02 | inventory-service, payment-service | C08 | diagnosed | inventory-service, dependency_down (0.85) | 167071 |
| chaos-results-C07-C09 | b53def6d | 12:02:02 | inventory-service, api-gateway | C09 | diagnosed | inventory-service, transient (0.85) | 162918 |
| chaos-results-C10-C12 | 351bb303 | 11:25:17 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 47199 |
| chaos-results-C10-C12 | 89a61e5a | 11:31:47 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 63067 |
| chaos-results-C10-C12 | 514a128d | 11:45:47 | api-gateway | C11 | diagnosed | api-gateway, config_error (0.85) | 72932 |
| chaos-results-C10-C12 | 8ab2b9f9 | 12:06:02 | payment-service, order-service | C12 | diagnosed | payment-service, faulty_release (0.95) | 283777 |
