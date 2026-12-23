| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ | 84.3 s | payment-service ✓ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 82.3 s | inventory-service ✓ | ✓ | 637 s | SagaSlowerThanSLO ✗ |
| C03 | order-service | ✓ | ✓ (alarm before) | 60.4 s | order-service ✓ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ | 67.2 s | order-service ✗ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 74.2 s | order-service ✓ | ✓ | 355 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ (alarm before) | 58.6 s | api-gateway ✗ | ✓ | 384 s | LatencyP95AboveSLO (order-service) ✓ |
| C07 | inventory-service | ✗ | ✓ (alarm before) | 23.2 s | payment-service ✗ | ✗ |  |  |
| C08 | inventory-service | ✓ | ✗ (alarm before) |  |  | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 65.2 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ | 83.2 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ | 70.2 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 73.2 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 11 of 12 detected** (target ≥ 10: met), median 70.2 s to detect; first alarm on the root cause in 6 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 5
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 3 of 12 detected**, median 384 s to detect; first alarm on the root cause in 2 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 0

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
