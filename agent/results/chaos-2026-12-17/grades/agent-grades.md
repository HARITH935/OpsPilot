| Scenario | Ground truth | Lab | First alert | Agent's answer | Verdict | Fault → conclusion | Tokens |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | ✓ | payment-service, 65.3 s | payment-service, config_error (0.90) | ✓ | 148.6 s | 125446 |
| C02 | inventory-service, code_bug | ✓ | inventory-service, 69.3 s | best guess: inventory-service, dependency_down (0.69) | escalated | 483.6 s | 186971 |
| C03 | order-service, missing_index | ✓ | inventory-service, 76.3 s | order-service, faulty_release (0.85) | ✗ | 146.1 s | 82785 |
| C04 | payment-service, network_latency | ✓ | order-service, 63.2 s (joined an incident opened before the fault) | order-service, transient (0.85) | ✗ | 81 s | 116800 |
| C05 | order-service, faulty_release | ✓ | order-service, 76.2 s | best guess: order-service, faulty_release (0.69) | escalated | 614.6 s | 202600 |
| C06 | order-service, misconfigured_pool | ✓ | payment-service, 84.5 s (joined an incident opened before the fault) | best guess: order-service, misconfigured_pool (0.69) | escalated | 554.3 s | 188953 |
| C07 | inventory-service, slow_consumer | ✓ | inventory-service, 67.1 s (joined an incident opened before the fault) | inventory-service, code_bug (0.85) | ✗ | 102.8 s | 196681 |
| C08 | inventory-service, resource_saturation | ✓ | inventory-service, 72.2 s (joined an incident opened before the fault) | inventory-service, transient (0.85) | ✗ |  | 45703 |
| C09 | redis, dependency_down | ✓ | api-gateway, 60.1 s (joined an incident opened before the fault) | redis, dependency_down (0.85) | ✓ | 68.4 s | 107864 |
| C10 | api-gateway, config_error | ✓ | api-gateway, 76.1 s | api-gateway, config_error (0.90) | ✓ | 101.9 s | 46582 |
| C11 | order-service, transient | ✓ | api-gateway, 65.1 s |  | escalated | 76.5 s | 26272 |
| C12 | payment-service, external_dependency | ✓ | payment-service, 68.1 s | payment-service, config_error (0.90) | ✗ | 147.2 s | 102747 |

- **The agent: 3 of 12 correct** (target ≥ 8: missed); median 101.9 s from the fault to a correct conclusion
- The detector alerted on 12; the agent's incident held the alert in 12; diagnosed 8, escalated 4 (best guess right in 2)
- The right root service (conclusion or guess): 10 of 12; incidents opened by an alarm before the fault: 5
- Every incident: 16 (0 outside any fault's window), 1660638 tokens, 117 model calls; cited ids found in the evidence: 100 of 100

Correct = diagnosed (the review supports it at ≥ 0.7) with the scenario's root service and category, every cited id in the evidence. Graded: the incident holding the first alert from the fault going in to 120 s after its revert (ADR 0027).

| Cluster | Incident | First alert | Services | Scenario | Status | Answer | Tokens |
|---|---|---|---|---|---|---|---|
| chaos-results-C01-C03 | 4af475b5 | 12:29:47 | payment-service, inventory-service | C01 | diagnosed | payment-service, config_error (0.90) | 125446 |
| chaos-results-C01-C03 | 94fe5642 | 12:36:32 | payment-service | C01 | diagnosed | payment-service, config_error (0.90) | 104464 |
| chaos-results-C01-C03 | 029d183c | 12:50:17 | inventory-service, order-service, payment-service | C02 | escalated | best guess: inventory-service, dependency_down (0.69) | 186971 |
| chaos-results-C01-C03 | 4dfac531 | 13:14:02 | inventory-service, order-service | C03 | diagnosed | order-service, faulty_release (0.85) | 82785 |
| chaos-results-C01-C03 | e282db5e | 13:21:17 | inventory-service | C03 | diagnosed | inventory-service, code_bug (0.85) | 41934 |
| chaos-results-C04-C06 | 9ad2a3e8 | 10:50:02 | payment-service, order-service | C04 | diagnosed | order-service, transient (0.85) | 116800 |
| chaos-results-C04-C06 | 97cc8217 | 11:15:02 | order-service, api-gateway, payment-service | C05 | escalated | best guess: order-service, faulty_release (0.69) | 202600 |
| chaos-results-C04-C06 | 4071e179 | 11:33:47 | inventory-service, payment-service | C06 | escalated | best guess: order-service, misconfigured_pool (0.69) | 188953 |
| chaos-results-C07-C09 | 00df3548 | 10:48:02 | payment-service, inventory-service, order-service | C07 | diagnosed | inventory-service, code_bug (0.85) | 196681 |
| chaos-results-C07-C09 | 0fb2fdc3 | 11:15:47 | inventory-service | C08 | diagnosed | inventory-service, transient (0.85) | 45703 |
| chaos-results-C07-C09 | dfd95faf | 11:36:32 | inventory-service, api-gateway | C09 | diagnosed | redis, dependency_down (0.85) | 107864 |
| chaos-results-C10-C12 | e3b0b8c2 | 10:52:32 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.90) | 46582 |
| chaos-results-C10-C12 | 72fa6703 | 10:59:17 | api-gateway | C10 | diagnosed | api-gateway, config_error (0.85) | 43660 |
| chaos-results-C10-C12 | f9371f2e | 11:12:47 | api-gateway | C11 | escalated |  | 26272 |
| chaos-results-C10-C12 | b0059421 | 11:33:02 | payment-service, order-service | C12 | diagnosed | payment-service, config_error (0.90) | 102747 |
| chaos-results-C10-C12 | ebdd4c0e | 11:41:02 | payment-service | C12 | diagnosed | payment-service, external_dependency (0.85) | 41176 |
