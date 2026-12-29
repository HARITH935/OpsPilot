# ADR 0044 — A C07 that shows every time

- **Status:** Accepted (Harith, 2026-12-29: "go", to: make the C07 failure stronger, without changing how OpsPilot decides)
- **Date:** 2026-12-29
- **Builds on:** [ADR 0019](0019-a-calmer-hpa.md) (which weighed this and chose otherwise), [ADR 0043](0043-repair-first.md)
- **Changes:** C07's strength and its accepted remediation; Part B §B6 names "scale" as C07's right answer

## Context
C07 makes inventory-service wait before each message of `orders.events`. It must push the consumer lag above 20 messages
within 5 minutes. On 2026-12-29 it didn't: the lag reached 16 at most, the runner took the fault out, and the right
plan (a rollback, one minute old) was never answered ([results](../../agent/results/remediate-2026-12-29/README.md)).

That was not bad luck. In the 11 recorded runs with 12 minutes of shopping first, inventory always had **2 pods** when the
fault went in, and 3 of the 11 never passed 20. The reason is arithmetic:
- 20 shoppers make about 2.9 messages a second (measured: 1.47 orders/s, two messages each), so about 1 a second for each
  of the topic's 3 partitions.
- At 500 ms a pod reads 2 a second. With 2 pods, one of them has two partitions: 2 arriving, 2 read. The lag wanders.
- The autoscaler can add a third pod (on 2026-12-29 it did, 157 s into the fault). Then every reader keeps up and the
  fault heals by itself.

Even when it showed, it could vanish again: on 2026-12-23 the lag was below 12 for the first 18 minutes after it had
passed 20. A shop that "recovers" then says nothing about the agent.

## Decision
1. **1.5 s a message instead of 0.5 s.** Even 3 pods, the most the autoscaler gives, read 2 a second while 2.9 arrive.
   A small simulation of the queue (60 runs each) gave the share of runs in which the lag passes 20 within 5 minutes:

   | Delay | 2 pods | 2 pods, a third after 157 s | 3 pods |
   |---|---|---|---|
   | 0.5 s | 85 % | 62 % | 0 % |
   | 0.8 s | 100 % (fades with a third pod) | 100 % | 58 % |
   | 1.0 s | 100 % | 100 % | 97 % |
   | **1.5 s** | **100 %** | **100 %** | **100 %** |

   At 0.5 s it agrees with what the clusters did: 8 of 11.
2. **Only a rollback is accepted.** A fourth reader would get no partition, and three don't keep up, so a scale can't bring the
   shop back. Accepting one would mean approving a plan that is known to fail. The category stays `slow_consumer`.
3. **At most 20 messages a batch in the lab** (`values-chaos.yaml`; Kafka's default is 500). Kafka throws a consumer out of its
   group when one batch takes over 5 minutes. At 1.5 s that is 200 messages, reached within minutes, and the fault would
   turn into another one. It is a setting of the lab, not of the fault, so C07's new revision doesn't show it to the agent.

A test holds 1 and 3 together: whoever changes the delay, the shoppers or the batch size alone is told.

## Consequences
- **C07's results before and after are not the same exam.** The fault is easier to see, and one answer that used to count
  doesn't any more. Earlier results stay as reported. The Phase 13 benchmark isn't touched: it runs from its own frozen
  branches with the old C07.
- **The scale has no scenario of its own any more in which more readers help.** C08 (CPU) still accepts one, and C09 scales Redis.
- **The runbook for C07 still says "scale out".** For a real slow consumer that is often right. It is also what the agent
  reads, and changing it would change the agent, which this step doesn't.
- **The simulation is not the cluster.** It predicts that the fault shows. The pull request's own chaos run (one pod or two,
  no 12 minutes of shopping, the model off) checks that it does. Whether OpsPilot repairs it needs a run with the model on.

## Not chosen
- **0.8 s, keeping the scale as an answer.** Three pods keep up, so the autoscaler would often heal it, and a recovery would
  prove nothing about the agent.
- **More shoppers.** They cost CPU everywhere, start the autoscaler earlier and set off the detector for other reasons.
- **Pinning the autoscaler to 1 pod.** Artificial (ADR 0019 said so too).
- **Letting the stand-in answer plans before the fault shows.** A repaired shop proves nothing if it was never seen broken.
