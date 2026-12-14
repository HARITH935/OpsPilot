| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ | 76.2 s | payment-service ✓ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 80.2 s | inventory-service ✓ | ✗ |  |  |
| C03 | order-service | ✓ | ✓ | 63.2 s | order-service ✓ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ | 56.1 s | order-service ✗ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 74.1 s | order-service ✓ | ✓ | 354 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ | 42.4 s | inventory-service ✗ | ✗ |  |  |
| C07 | inventory-service | ✓ | ✓ (alarm before) | 15.3 s | inventory-service ✓ | ✓ | 641 s | SagaSlowerThanSLO ✗ |
| C08 | inventory-service | ✓ | ✗ (alarm before) |  |  | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 54.1 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ | 93.1 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ | 70.1 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 64.1 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 11 of 12 detected** (target ≥ 10: met), median 64.1 s to detect; first alarm on the root cause in 7 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 3
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 2 of 12 detected**, median 497.5 s to detect; first alarm on the root cause in 1 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 0

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
