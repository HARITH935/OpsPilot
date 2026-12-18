| Scenario | Root cause | Lab | Model | Time | First alarm | SLO rules | Time | First alarm |
|---|---|---|---|---|---|---|---|---|
| C01 | payment-service | ✓ | ✓ | 65.3 s | payment-service ✓ | ✗ |  |  |
| C02 | inventory-service | ✓ | ✓ | 69.3 s | inventory-service ✓ | ✗ |  |  |
| C03 | order-service | ✓ | ✓ | 76.3 s | inventory-service ✗ | ✗ |  |  |
| C04 | payment-service | ✓ | ✓ (alarm before) | 63.2 s | order-service ✗ | ✗ |  |  |
| C05 | order-service | ✓ | ✓ | 76.2 s | order-service ✓ | ✓ | 356 s | ErrorRateAboveSLO (order-service) ✓ |
| C06 | order-service | ✓ | ✓ (alarm before) | 84.5 s | payment-service ✗ | ✓ (alarm before) | 349 s | LatencyP95AboveSLO (order-service) ✓ |
| C07 | inventory-service | ✓ | ✓ (alarm before) | 67.1 s | inventory-service ✓ | ✗ |  |  |
| C08 | inventory-service | ✓ | ✓ (alarm before) | 72.2 s | inventory-service ✓ | ✗ |  |  |
| C09 | redis | ✓ | ✓ (alarm before) | 60.1 s | api-gateway | ✗ |  |  |
| C10 | api-gateway | ✓ | ✓ | 76.1 s | api-gateway ✓ | ✗ |  |  |
| C11 | order-service | ✓ | ✓ | 65.1 s | api-gateway ✗ | ✗ |  |  |
| C12 | payment-service | ✓ | ✓ | 68.1 s | payment-service ✓ | ✗ |  |  |

- **Model (LSTM autoencoders): 12 of 12 detected** (target ≥ 10: met), median 68.7 s to detect; first alarm on the root cause in 7 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 5
- **SLO rules (p95 latency, 5xx rate, saga time; 5 min `for`): 2 of 12 detected**, median 352.5 s to detect; first alarm on the root cause in 2 of 11 (where it is one of the four services); an alarm in the 5 min before a fault: 1

✓ / ✗ after a first alarm: it named the root-cause service or not. Detected = an alarm between the fault going in and 120 s after its revert; time from the fault going in (ADR 0023).
