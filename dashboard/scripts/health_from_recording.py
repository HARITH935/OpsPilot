"""Turns a recording of the real systems' answers into the Overview's snapshot (src/types/health.ts).

    python3 scripts/health_from_recording.py ../agent/tests/data/investigation-recorded public/recorded/health.json

The input is what Prometheus and Jaeger answered on the CI cluster (agent step 9.3, artifact investigation-recorded):
nothing is invented here, only reshaped. Each number is the answer to the same PromQL the agent used for its SLO
evidence. "NaN" (0 / 0: no traffic in the window) becomes null, shown as "no data". Standard library only.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path


def records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def vector(record: dict) -> dict[str, float | None]:
    """{job: value} from a Prometheus instant-query answer."""
    result = json.loads(record["text"])["data"]["result"]
    out: dict[str, float | None] = {}
    for item in result:
        value = float(item["value"][1])
        out[item["metric"]["job"]] = None if value != value else value  # NaN is the only value != itself
    return out


def main(recording: Path, out: Path) -> None:
    source = json.loads((recording / "source.json").read_text())
    prom = records(recording / "prometheus.jsonl")

    def answer(match) -> dict:
        found = [r for r in prom if match(r["params"].get("query", ""))]
        if not found:
            raise SystemExit("the recording has no answer for one of the three queries")
        return found[0]

    requests = answer(lambda q: "requests_seconds_count" in q and "5.." not in q)  # the plain requests-per-second query
    errors = answer(lambda q: "5.." in q and " / " in q)
    latency = answer(lambda q: "histogram_quantile(0.95" in q)
    rps, err, p95 = vector(requests), vector(errors), vector(latency)

    deps = json.loads(next(r for r in records(recording / "jaeger.jsonl") if r["path"] == "/api/dependencies")["text"])
    links = [{"caller": d["parent"], "callee": d["child"], "calls": d["callCount"]} for d in deps["data"]]

    names = sorted(set(rps) | set(err) | set(p95) | {n for link in links for n in (link["caller"], link["callee"])})
    snapshot = {
        "provenance": {
            "kind": "recording",
            "capturedAt": datetime.fromtimestamp(float(requests["params"]["time"]), UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "note": "Real answers of the CI cluster's Prometheus and Jaeger, taken while the agent investigated a "
            "hand-made alert in the k8s workflow, after its load test and pod kills. The shop was within its SLOs; "
            "payment-service had no traffic in the 5-minute window.",
            "runUrl": source["run"],
            "commit": source["commit"],
        },
        "services": [
            {"name": n, "requestsPerSecond": rps.get(n), "errorShare": err.get(n), "p95Seconds": p95.get(n)} for n in names
        ],
        "links": links,
    }
    out.write_text(json.dumps(snapshot, indent=2) + "\n")
    print(f"{len(names)} services, {len(links)} links -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
