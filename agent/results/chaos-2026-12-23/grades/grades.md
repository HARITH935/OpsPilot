| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ | 72.4 s | payment-service ✓ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 70.2 s | inventory-service ✓ | ✓ | 597 s | SagaSlowerThanSLO ✗ |
| C03 | order-service | ✓ | ✓ (alarm before) | 72.2 s | order-service ✓ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ | 94.1 s | order-service ✗ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 73.1 s | order-service ✓ | ✓ | 355 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ | 71.2 s | api-gateway ✗ | ✗ |  |  |
| C07 | inventory-service | ✗ | ✓ (alarm before) | 8.6 s | payment-service ✗ | ✗ |  |  |
| C08 | inventory-service | ✓ | ✓ | 66.4 s | inventory-service ✓ | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 50.2 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ | 65.1 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ | 74.1 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 73.1 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 12 of 12 detected** (target ≥ 10: met), median 71.7 s to detect; first alarm on the root cause in 7 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 3
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 2 of 12 detected**, median 476 s to detect; first alarm on the root cause in 1 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 0

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
