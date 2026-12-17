| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ | 84.2 s | payment-service ✓ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 66.1 s | inventory-service ✓ | ✓ | 647 s | SagaSlowerThanSLO ✗ |
| C03 | order-service | ✓ | ✓ (alarm before) | 74.1 s | order-service ✓ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ | 107.2 s | order-service ✗ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 74.3 s | order-service ✓ | ✓ | 348 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ (alarm before) | 7.6 s | payment-service ✗ | ✓ | 326 s | ErrorRateAboveSLO (api-gateway) ✗ |
| C07 | inventory-service | ✓ | ✓ (alarm before) | 127.2 s | order-service ✗ | ✗ |  |  |
| C08 | inventory-service | ✓ | ✗ (alarm before) |  |  | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 64.1 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ | 73.1 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ | 61.2 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 70.2 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 11 of 12 detected** (target ≥ 10: met), median 73.1 s to detect; first alarm on the root cause in 6 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 5
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 3 of 12 detected**, median 348 s to detect; first alarm on the root cause in 1 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 0

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
