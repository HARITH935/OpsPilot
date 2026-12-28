# Evaluation harness (Phase 13, [ADR 0036](../docs/adr/0036-the-evaluation.md))

Puts graded `chaos` runs together and writes honest numbers: [RESULTS.md](RESULTS.md) (generated, do not edit) and
`results/<date>.json` (the same numbers as data).

```
cd evals
uv sync
uv run pytest -q                                            # no cluster, no network, no quota
uv run python run_all.py plan --runs 5                      # what a benchmark would cost (an estimate); calls nothing
uv run python run_all.py dispatch --config memory-on --ref main        # DRY RUN: prints the gh command
uv run python run_all.py dispatch --config memory-on --ref main --go   # ONE graded run: spends Gemini quota
uv run python run_all.py next                               # DRY RUN: which of the ten approved runs is due today
uv run python run_all.py collect --run-id <id> --config memory-on --kind benchmark   # after it finished
uv run python run_all.py report [--price-per-mtok 0.3]      # RESULTS.md from every stored run
```

- `opspilot_evals/stats.py` Wilson interval, overlap, median. `runs.py` one stored run on disk. `metrics.py` the numbers.
  `report.py` RESULTS.md. `orchestrate.py` plan / dispatch / collect (every `gh` call goes through one function a test replaces).
- `results/runs/<memory-on|memory-off>-<run id>/` holds a run: `meta.json`, `grades.json` (detector vs static rules),
  `agent-grades.json`, `hypotheses.json`. `kind` is `benchmark`, `earlier` (an older version, before the benchmark started
  again) or `pilot`; only benchmark runs are headline numbers.
- The ten approved runs start by themselves, one a day: [`benchmark.yml`](../.github/workflows/benchmark.yml) runs
  `run_all.py next --go` every morning (ADR 0036 addendum 2).
- Standard library only. A graded run is never dispatched without `--go`, and never while another dispatched `chaos` run goes.
