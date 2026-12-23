| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ (alarm before) | 95.2 s | payment-service ✓ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 59.2 s | inventory-service ✓ | ✓ | 582 s | ErrorRateAboveSLO (api-gateway) ✗ |
| C03 | order-service | ✓ | ✓ | 72.2 s | inventory-service ✗ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ (alarm before) | 105.2 s | payment-service ✓ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 64.2 s | order-service ✓ | ✓ | 351 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ (alarm before) | 97.4 s | payment-service ✗ | ✗ |  |  |
| C07 | inventory-service | ✓ | ✓ (alarm before) | 339.2 s | order-service ✗ | ✓ | 681 s | SagaSlowerThanSLO ✗ |
| C08 | inventory-service | ✓ | ✓ (alarm before) | 238.3 s | api-gateway ✗ | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 60.2 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ (alarm before) | 71.4 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ (alarm before) | 73.2 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 80.3 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 12 of 12 detected** (target ≥ 10: met), median 76.75 s to detect; first alarm on the root cause in 6 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 8
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 3 of 12 detected**, median 582 s to detect; first alarm on the root cause in 1 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 0

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
