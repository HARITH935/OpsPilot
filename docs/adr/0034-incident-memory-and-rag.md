# ADR 0034 — Phase 11: incident memory and runbook RAG, with local Hugging Face embeddings

- **Status:** Accepted (Harith, 2026-12-20: "I need to use Hugging Face" → local `sentence-transformers` embeddings;
  2026-12-20 "go" on the plan's three recommended choices: nodes call the memory directly, only incidents with an
  outcome are stored, the model lives in the agent's pod). Numbered 0034: 0033 is taken by Phase 10 PR C (the fix-PR
  sandbox), not yet merged.
- **Date:** 2026-12-20
- **Builds on:** Part B §B5.2 (`recall_memory`, `store_memory`), §B5.3 (`memory` tools), §B5.5 (memory tables), ADR 0010
  (the Postgres image has pgvector), ADR 0018 (the agent must not read the chaos ground truth), ADR 0024 (the agent's
  image and pod)
- **Changes:** adds a local embedding model (new libraries `sentence-transformers` and CPU `torch` in the agent's
  image, ~0.5 GB of weights), two tables in the agent's database, two graph nodes (`recall_memory`, `store_memory`) and
  one retrieval step before `hypotheses`; raises the agent pod's memory limit

## Context
Every incident starts from zero. Phase 11 gives the agent two memories, both searched by meaning, not by words: past
incidents (what was wrong, what fixed it, whether it worked) and the 12 runbooks in `docs/runbooks/`. "By meaning" means
**embeddings**: a model turns a text into 768 numbers, and texts that mean similar things get close numbers.
pgvector stores them in Postgres and answers "the 3 nearest" in one SQL query. Retrieval + the LLM reading what was
found = **RAG**.

## Decisions
1. **The model: `BAAI/bge-base-en-v1.5`**, run locally with `sentence-transformers`. 768 dimensions (what §B5.5's
   `vector(768)` says), MIT licence, ~440 MB, English text, good retrieval scores for its size, and it runs on a CPU:
   one short text takes tens of milliseconds, and the agent embeds a handful per incident. Not chosen: Gemini's
   embedding API (free-tier quota is shared with the investigation, a network call per text, and the retrieval would
   change when Google changes the model); a smaller 384-dim model (cheaper, but §B5.5 is 768 and bge-base is the
   quality step up that costs nothing in quota).
2. **Packaging follows the detector's precedent.** CPU-only `torch` from PyTorch's own index on Linux (PyPI's brings
   ~2.5 GB of GPU libraries; ml/anomaly-detector/pyproject.toml explains), pinned in `uv.lock`. **The weights are
   downloaded while the image is built and stay in it**: the agent's NetworkPolicy is default-deny, so it could not
   fetch them at run time, and a pinned model revision (a commit hash) makes the image reproducible. Loaded lazily, on
   the first embedding, so a start-up and the health checks never wait for it.
3. **One process, a bigger pod.** The model runs inside the agent, not in a service of its own: one fewer Deployment,
   NetworkPolicy and failure mode. The agent's memory limit goes from 768 Mi to about 1.5 Gi (measured in CI, not
   guessed; the request grows with it). Not chosen: a separate embedder Deployment (worth it only if 1.5 Gi doesn't
   fit the CI cluster).
4. **Two memories, two tables, in the agent's database.**
   `agent_incident_memory(incident_id pk, summary, root_service, category, root_cause, remediation, outcome,
   embedding vector(768), created_at)` and `agent_runbook_chunks(runbook, section, text, content_hash, embedding)`.
   Created the way `store.py` creates its tables (`CREATE TABLE IF NOT EXISTS`), plus `CREATE EXTENSION IF NOT EXISTS
   vector`. The data is dozens of rows, so an exact scan with cosine distance (`<=>`) is both correct and fast: **no
   HNSW / IVFFlat index** (an approximate index on 50 rows only adds a way to miss the nearest one).
5. **Nodes call the memory code directly; no sixth MCP server for now.** `recall_memory` (after `triage`) and the
   runbook lookup (after `gather`) are graph nodes, so retrieval is deterministic, costs no LLM tokens and no LLM
   decision, and shows up as a step in the timeline. §B5.3's `memory` tools (`similar_incidents`, `get_runbook`) are
   the same functions behind an MCP server: not built now (another process holding the model, and retrieval would then
   depend on the model choosing to ask); reopened if the specialists need to ask follow-up questions.
6. **What is stored: only an incident that ended with an outcome.** `store_memory` runs after `postmortem` and upserts
   by `incident_id` (a re-run never duplicates). `outcome` is one of `recovered`, `not_recovered`, `rejected`,
   `no_action`. Retrieval shows the outcome with every hit, and the prompt says "this fixed it" only for `recovered`.
   An unverified diagnosis is never presented as a fix. **Never stored: anything from `chaos/scenarios/`** (ADR 0018):
   memory holds what the agent concluded and what then happened, not the lab's answer, otherwise the benchmark would
   measure lookup.
7. **Two retrieval points, because the question changes.** (a) *Past incidents*, early: the query is the alert's
   service and top signals. (b) *Runbooks*, after the specialists have gathered evidence: the query is the evidence
   summaries; the alert alone is too thin to match a runbook. The top 3 hits become `Evidence(source="memory")` with
   the query and the runbook section (or incident id) cited, which is the phase's acceptance item.
8. **Runbooks are indexed at agent start**, by `##` section, re-embedding only chunks whose `content_hash` changed.
   The runbooks must therefore be in the image (the build context changes from `agent/` to include `docs/runbooks/`).
9. **Tests without the model.** An `Embedder` protocol with a `FakeEmbedder` (a deterministic hash into 768 numbers)
   for unit tests and the laptop, as `MemoryStore` stands in for `PostgresStore`; the real model is loaded only by one
   test marked `slow` (CI) and in the cluster. The 8 GB laptop never loads it.
10. **Measuring (11.3).** Two measurements, kept apart: (a) **retrieval quality**, free and offline: for each of the 12
   scenarios, run the evidence recorded in `agent/results/` through the runbook search and report top-1 / top-3; (b)
   **diagnosis time with vs without memory**: each scenario twice in a row, `MEMORY_ENABLED` on vs off, compared on
   time-to-diagnose. (b) spends Gemini quota and ~1 h of CI: **not started without Harith's go**, and reported with its
   spread, because n is small.

## Consequences
- The agent's image grows by torch (~200 MB) and the weights (~440 MB); `images.yml` takes longer (arm64 torch under
  emulation, as the detector's does) and Trivy scans more packages. The Docker layer for the weights comes before the
  code, so a code change doesn't re-download them.
- A new failure mode: the memory is down or empty. It fails open: no hits means the investigation runs as today.
- Risk, found early in 11.1's CI run: the agent's database user may not be allowed `CREATE EXTENSION vector`; if so the
  fix is the CloudNativePG database's bootstrap SQL, a change to the postgres chart.
- Honest limit: with 12 scenarios and an agent that missed its Phase 9 target, "repeat incidents are diagnosed faster"
  may not show; if so it is reported as not shown, as in Phases 9 and 10.

## Alternatives
| Option | Why not |
|---|---|
| Gemini embeddings | Quota shared with the investigation; a network call per text; the vectors change when the model does |
| `bge-small` (384-dim) | Smaller, but §B5.5 says 768 and the pod has room |
| A separate embedder Deployment | More moving parts; only if the agent's pod can't hold the model |
| HNSW / IVFFlat index | Slower to be right on dozens of rows; an exact scan can't miss |
| `memory` MCP server now | One more process with the model; retrieval would depend on the LLM choosing to ask |
| Store every incident | A wrong diagnosis would come back as advice |

## Addendum 1 (2026-12-21, step 11.2): where the recall sits, what it is measured at, and what it must not do
1. **One recall step, after `gather`, not two places.** Decision 7 planned past incidents early (after `triage`) and runbooks
   after `gather`. The only reader of both is the hypotheses prompt, so both searches now run in one node, `recall_memory`,
   between `gather` and `hypotheses` (only on the way to the model; without one the look ends at `gather`, as before). Two
   queries still: the alert's symptoms for earlier incidents, the evidence for runbooks. Without a memory the graph has no
   such node (nothing changes for a pod without one: same prompts, so the recorded cassettes still replay).
2. **Memory is evidence of a special kind.** Each hit is `Evidence(source="memory")` with the query used and a stable id
   (`memory:C05:what-you-see`, `memory:<incident>`); the runbook's text is its `detail`. The prompt says (only when memory
   evidence exists) that it is background: what to check and what helped, never proof that the same thing is happening.
   **In code, a hypothesis whose only support is memory is rejected** (`_grounded`): a runbook describes a kind of
   failure, it cannot show that this incident is one.
3. **Measured offline (decision 10a), not tuned:** the query rule (`query_of`) was fixed before the first measurement. On
   34 recorded queries from the three graded runs the right runbook is the first section found 32 % of the time and one of
   the first three 47 % (fake embedder, the floor: 21 % / 35 %). See `agent/results/memory-2026-12-21/`. So the memory
   will often show a related runbook and sometimes a wrong one; that is why it is background only. The distance of the
   nearest section is 0.26–0.34 whether right or wrong, so the cutoff (0.6) filters nothing on this data.
   Not done, on purpose: a better query tuned on these same answers. It needs fresh recordings.
4. **A caution for 11.3 and Phase 13.** A cluster's memory fills as scenarios run on it: scenario 2's incident may
   recall scenario 1's. For a graded run or the with/without comparison that is a confound to design for (memory off for
   the grading, a fresh database per run, or the comparison itself). Until 11.3 decides, any `grade` or `remediate` run
   needs Harith's go anyway; **the memory is on by default in the image**, so say it in the request.

## Addendum 2 (2026-12-22, step 11.3): with and without memory, on the cluster
Two graded `chaos` runs on one commit, one switch apart (`MEMORY_ENABLED`; `agent/results/memory-2026-12-22/`), Harith's go
for the Gemini quota. **Both 3 of 12 correct, the same three scenarios (C01, C05, C10).** Median fault → conclusion of the
correct ones 164.6 s with memory, 193.3 s without; per scenario, the same within a run's variation. Memory cost ~18 % more tokens
per incident (118 k vs 101 k). The switch worked (41 recalls and 26 stores with, 0 and 0 without; 27 of the 41 recalls found an
earlier incident, never the incident's own).
1. **The acceptance item "repeat incidents are diagnosed measurably faster" is not shown, and this run could not show it:** each
   scenario runs once per cluster in a fresh memory, so true repeats are rare and uncontrolled. A fair test is Phase 13's
   "every scenario × 5 runs" with the memory ablation. Reported, not tuned (as Phases 8, 9, 10).
2. **The other item is met:** runbook sections appear as cited `memory` evidence in every investigation of the with-memory run.
3. **The memory stays on by default.** It does no harm to correctness on this evidence and costs ~18 % tokens; its value is
   unproven, not disproven. Phase 13 decides with 5 runs per scenario, a fresh database per run (the confound of addendum 1).
4. **A risk seen, not measured:** many stored incidents carry a wrong "transient" answer, and later incidents recall them.
   Phase 13 should compare answers to recalled wrong ones.
