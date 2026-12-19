| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ | 86.2 s | inventory-service ✗ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 79.3 s | inventory-service ✓ | ✓ | 651 s | SagaSlowerThanSLO ✗ |
| C03 | order-service | ✓ | ✓ | 81.3 s | inventory-service ✗ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ | 85.1 s | order-service ✗ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 68.1 s | order-service ✓ | ✓ | 354 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ | 81.2 s | api-gateway ✗ | ✗ |  |  |
| C07 | inventory-service | ✓ | ✓ (alarm before) | 106.2 s | order-service ✗ | ✗ |  |  |
| C08 | inventory-service | ✓ | ✗ (alarm before) |  |  | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 66.2 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ | 79.5 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ | 67.2 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 70.3 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 11 of 12 detected** (target ≥ 10: met), median 79.5 s to detect; first alarm on the root cause in 4 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 3
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 2 of 12 detected**, median 502.5 s to detect; first alarm on the root cause in 1 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 0

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
