# Architecture Decision Records

One file per decision that deviates from or extends the original architecture design, named `NNNN-title.md`.
Each records the context, the decision, the alternatives considered and the consequences.

| ADR | Decision | Date |
|---|---|---|
| [0001](0001-backend-extras.md) | Backend extras: GitHub OAuth, sliding-window rate limiting, control-plane cache, GraphQL | 2026-10-30 |
| [0002](0002-helm-4.md) | Use Helm 4 instead of Helm 3 | 2026-10-30 |
| [0003](0003-phase1-foundations.md) | Spring Boot 4.1, one Maven parent, one PostgreSQL with a database per service | 2026-10-30 |
| [0004](0004-orders-priced-by-inventory.md) | Orders are priced by inventory during the saga | 2026-10-30 |
| [0005](0005-phase2-foundations.md) | Phase 2: Spring Cloud Gateway MVC, a shared messaging module, a polling outbox, open reads | 2026-11-01 |
| [0006](0006-refund-late-payments.md) | Refund a payment that completed after its order was cancelled | 2026-11-03 |
| [0007](0007-provider-breaker-judges-payments.md) | The payment provider's circuit breaker judges payments, not attempts | 2026-11-04 |
| [0008](0008-phase3-foundations.md) | Phase 3: one Dockerfile for all services, the jar built inside Docker, Temurin 21 base images (addendum 1: letting one scan finding pass, narrowly) | 2026-11-04 |
| [0009](0009-lean-local-kubernetes.md) | Phase 4: a one-node kind cluster locally, the full three-node cluster in CI | 2026-11-09 |
| [0010](0010-postgres-on-kubernetes.md) | PostgreSQL on Kubernetes: CloudNativePG in opspilot-data, local Secrets from .env, Sealed Secrets in Phase 5 | 2026-11-09 |
| [0011](0011-kafka-on-kubernetes.md) | Kafka on Kubernetes: Strimzi in opspilot-data, one KRaft node, topics as KafkaTopic objects | 2026-11-10 |
| [0012](0012-one-generic-service-chart.md) | The four services from one generic Helm chart, bundled by the umbrella chart opspilot | 2026-11-11 |
| [0013](0013-traefik-and-gateway-api.md) | The front door: Traefik and the Gateway API instead of Ingress-NGINX | 2026-11-12 |
| [0014](0014-network-policies.md) | NetworkPolicies: default-deny per namespace, allows live next to what they protect | 2026-11-12 |
| [0015](0015-observability-before-go-live.md) | Phase 6 (observability) is built before Phase 5 (go live) | 2026-11-13 |
| [0016](0016-publish-without-a-cloud-vm.md) | No card: Phase 5 publishes from CI and GitHub Pages instead of a cloud VM | 2026-12-07 |
| [0017](0017-retry-requests-that-never-arrived.md) | The gateway retries a request that never reached the service, POST included | 2026-12-08 |
| [0018](0018-phase7-foundations.md) | Phase 7 foundations: Chaos Mesh in CI, scenarios as data, a fault is a new revision | 2026-12-09 |
| [0019](0019-a-calmer-hpa.md) | A calmer, realistic HPA: CPU requests that match use (120m), a 2-min scale-up window | 2026-12-09 |
| [0020](0020-faults-in-the-schema.md) | Faults in the schema: repeatable migrations behind a flag (C03), and a shop with history (C06) | 2026-12-09 |
| [0021](0021-phase8-foundations.md) | Phase 8 foundations: learn "normal" on the CI cluster where the detector runs; one day as 5 parallel jobs | 2026-12-10 |
| [0022](0022-github-login.md) | Log in with GitHub: a stateless gateway, a token cookie, CSRF tokens | 2026-12-13 |
| [0023](0023-grading-the-detector.md) | Grading the detector on the chaos scenarios: a 12-min warm-up, faults held 7 min, four clusters in parallel | 2026-12-14 |
| [0024](0024-phase9-foundations.md) | Phase 9 foundations: evidence by code, the LLM to reason, MCP tools in the agent's pod, Gemini's free tier, Langfuse Cloud | 2026-12-14 |
| [0025](0025-incident-history-graphql.md) | The incident history API: a read model in the agent, GraphQL on top | 2026-12-15 |
| [0026](0026-the-gateway-routes-to-the-agent.md) | The gateway routes the incident history to the agent | 2026-12-16 |
| [0027](0027-grading-the-agent.md) | Grading the agent on the chaos scenarios: the detector's own alerts, the lab's switches hidden, service and category (numbered 0026 until 12.2b's ADR took 0026 first) | 2026-12-16 |
| [0028](0028-a-second-look.md) | After the first graded run: a second look, a reviewer that must check, errors before and now | 2026-12-16 |
| [0029](0029-the-incident-page-polls-graphql.md) | The incident page polls GraphQL instead of a WebSocket (the gateway can't proxy one) | 2026-12-17 |
| [0030](0030-an-alarm-after-healed.md) | After the second graded run: an alarm after "healed", looks a minute apart, a token budget per look | 2026-12-18 |
| [0031](0031-plan-and-approval.md) | Phase 10: a rule-based plan, an approval the checkpoint holds, an executor of its own | 2026-12-18 |
| [0032](0032-executor-recovery-postmortem.md) | Phase 10 PR B: the executor (scale = the HPA's floor, the agent's image), the recovery check, the postmortem | 2026-12-19 |
| [0033](0033-fix-pull-requests.md) | Phase 10 PR C: fix pull requests, tested in a sandbox Job that reaches nothing, opened by the executor with the workflow's token, unit and web tests only | 2026-12-20 |
| [0034](0034-incident-memory-and-rag.md) | Phase 11: incident memory and runbook RAG, local Hugging Face embeddings (bge-base → pgvector), nodes call the memory directly, only incidents with an outcome (0033 is Phase 10 PR C's) | 2026-12-20 |
| [0035](0035-still-out-of-normal.md) | Phase 9 reopened (9.9): each alarm signal against its normal before the alarm; "transient" not offered while one is still out of normal | 2026-12-22 |
| [0036](0036-the-evaluation.md) | Phase 13: how the benchmark is made: one frozen commit, 5 graded runs per setting, intervals not p-values, the 429 rule, what is not measured (addendum 2: started again on the final version, ten runs, one a day) | 2026-12-23 |
| [0037](0037-argo-cd-on-the-ci-cluster.md) | Phase 5.1: Argo CD on the CI cluster for the apps chart only, in `k8s.yml` only, the image tag bumped in the PR (no bot yet) | 2026-12-23 |
| [0038](0038-sealed-secrets-not-built.md) | Phase 5.2: Sealed Secrets are not built (throwaway random secrets, real ones already in GitHub secrets, one key would decrypt everything) | 2026-12-23 |
| [0039](0039-now-against-before.md) | Phase 9 reopened (9.10): every metric now against before, all rollouts dated against the alarm, the third look kept; no graded run until 10 of 12 scenarios show their deciding fact with Gemini off; Phase 9 closed 2026-12-25 with its target missed (addendum 5) | 2026-12-23 |
| [0040](0040-the-live-lab.md) | "Break it yourself" (12.7): the Chaos API, a small service on the CI cluster that lets a logged-in visitor start one public fault at a time and always takes it out again; its own narrow Kubernetes permissions; proven in a real browser | 2026-12-28 |
| [0041](0041-the-command-center-on-the-cluster.md) | The Command Center on the CI cluster (12.8): its own small image and chart, at the shop's front door beside its data, deployed by Argo CD as a second Application that heals itself; no nginx | 2026-12-28 |
| [0042](0042-deskbasket.md) | Phase 15: DeskBasket, the shop's own website: a second Vite build next to the dashboard, two modes chosen when it is built, ten colours and one font held by tests, GSAP and shadcn/ui, Playwright and axe-core; how the shop and OpsPilot are connected in the browser (Phase 18); movement nobody has to have, recruiter mode and the tour (Phase 19) | 2026-12-28 |
| [0043](0043-repair-first.md) | Phase 10: repair first: a new revision that is a suspect is rolled back before anything else, a dependency scaled to 0 is brought back; the lab accepts the rollback for C02, C03, C06, C07 | 2026-12-28 |
| [0044](0044-a-c07-that-always-shows.md) | Phase 10: a C07 that shows every time: 1.5 s a message instead of 0.5 s, so that even three readers fall behind; only the rollback is accepted; at most 20 messages a batch in the lab | 2026-12-29 |
| [0045](0045-healed-and-back-again.md) | Phase 10: "it healed by itself" is believed once: said again after the alarms came back, about a service with a new revision that is a suspect, that revision is undone | 2026-12-29 |
| [0046](0046-a-new-incident-after-three-healed-looks.md) | Phase 10: a fault after three looks that all said "healed by itself" opens an incident of its own instead of joining one nobody looks at any more; once in a row | 2026-12-29 |
| [0047](0047-the-lab-in-a-codespace.md) | Phase 12.9: the whole lab in a GitHub Codespace, to break the shop with your own hands: one command around CI's own scripts, one Kubernetes node, a small door that logs in as the demo admin, the Codespace's own token kept out, all twelve faults | 2026-12-29 |
| [0048](0048-what-the-shop-may-count-on.md) | Phase 21: what DeskBasket may count on from the real backend: a number and a version on every answer, a code in every error, 503 without the database, a clean stop; `RELEASE=v2-bad`, a bad release only the command line can switch; steps of an order one can watch, in Docker Compose only; where the contract gave way | 2027-01-01 |
