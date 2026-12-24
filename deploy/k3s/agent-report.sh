#!/usr/bin/env bash
# What the agent concluded during a chaos run (step 9.6, ADR 0027): every incident it holds, in its final state, one
# per line (GET /api/incidents/{id}: alerts, evidence, hypotheses, root cause, timeline), plus its /status, /metrics
# and log. Written to <folder> (default agent-report/) and printed in short. A report, not a test: whether each
# conclusion is right is agent/grade.py's job.
#
# It waits first, at most AGENT_REPORT_WAIT seconds (default 600), until:
#   1. 150 s have passed since the last fault's revert in <results> (an alert up to 120 s after it still belongs to
#      the fault, ADR 0023),
#   2. the agent has read every alert on opspilot.incidents (its consumer group's lag is 0), and
#   3. no incident still waits for its first look (9.10), or (with a model) is still being investigated.
# Fails only if the agent itself is broken: it doesn't answer.
#   deploy/k3s/agent-report.sh <folder> [<results folder with C01.json, …>]
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:-agent-report}
results=${2:-}
budget=${AGENT_REPORT_WAIT:-600}
mkdir -p "$out"
# shellcheck source=deploy/k3s/agent-lib.sh
source deploy/k3s/agent-lib.sh   # connect, get, kafka: the same helpers as agent-check.sh
if ! connect; then
  echo "::error::the agent doesn't answer"
  kubectl logs --namespace opspilot-agent deploy/agent --tail=60 || true
  exit 1
fi
started=$(date -u +%s)
left() { echo $((started + budget - $(date -u +%s))); }

# 1. The last revert, plus the 120 s an alert may come after it, plus 30 s for the detector's poll
if [[ -n $results ]] && compgen -G "$results/C[0-9][0-9].json" > /dev/null; then
  # the runner writes "2026-12-14T09:32:51+00:00"; jq reads it as seconds (no GNU date needed)
  last=$(jq -s '[.[].reverted_at // empty | sub("\\.[0-9]+"; "") | sub("\\+00:00$"; "Z") | fromdateiso8601] | max // empty' \
    "$results"/C[0-9][0-9].json)
  if [[ -n $last ]]; then
    wait=$((last + 150 - $(date -u +%s)))
    ((wait < $(left))) || wait=$(left)
    if ((wait > 0)); then
      echo "Waiting ${wait} s: alerts up to 120 s after the last revert still belong to its fault"
      sleep "$wait"
    fi
  fi
fi

# 2 + 3. Every alert read, and every incident concluded (when the agent has a model)
lag() {   # alerts on opspilot.incidents the agent hasn't read yet ("-": nothing committed yet, so all of them);
  # columns found by their header, not their position; no header at all prints "?" (not known: keep waiting)
  kafka kafka-consumer-groups.sh --describe --group opspilot-agent 2> /dev/null | awk '
    $1 == "GROUP" { for (i = 1; i <= NF; i++) col[$i] = i; next }
    "TOPIC" in col && $col["TOPIC"] == "opspilot.incidents" {
      done = $col["CURRENT-OFFSET"]; end = $col["LOG-END-OFFSET"]
      sum += (end == "-" ? 0 : end) - (done == "-" ? 0 : done)
    }
    END { if ("TOPIC" in col) print sum + 0; else print "?" }'
}
graphql() {   # <query>: the agent's own GraphQL, as the dashboard asks it
  curl -sf -m 10 -H 'Content-Type: application/json' -d "$(jq -cn --arg q "$1" '{query: $q}')" \
    http://localhost:19000/graphql
}
ids_and_status() {   # every incident as "<id> <STATUS>", all pages
  local after="" page
  while :; do
    if ! page=$(graphql "{ incidents(first: 50${after:+, after: \"$after\"}) { edges { node { id status } } pageInfo { hasNextPage endCursor } } }"); then
      echo "::warning::the agent's incident list didn't answer${after:+ after $after}: incidents may be missing" >&2
      return 1
    fi
    jq -r '.data.incidents.edges[].node | "\(.id) \(.status)"' <<< "$page"
    [[ $(jq -r '.data.incidents.pageInfo.hasNextPage' <<< "$page") == true ]] || break
    after=$(jq -r '.data.incidents.pageInfo.endCursor' <<< "$page")
  done
}
with_model=$(get /status | jq -r 'if .llm then "yes" else "no" end')
while :; do
  unread=$(lag || echo "?")
  # OPEN: its first look still waits (9.10), with or without a model
  if [[ $with_model == yes ]]; then unfinished=' (OPEN|INVESTIGATING)$'; else unfinished=' OPEN$'; fi
  busy=$(ids_and_status | grep -cE "$unfinished" || true)
  if [[ $unread == 0 && $busy == 0 ]]; then break; fi
  if (($(left) <= 0)); then
    echo "::warning::after ${budget} s: ${unread} alerts unread, ${busy} incidents not concluded; reporting them as they are"
    break
  fi
  echo "Waiting: ${unread} alerts unread, ${busy} incidents being investigated"
  sleep "${AGENT_REPORT_POLL:-15}"
done

# The incidents, each as the agent's REST API answers it (the whole state: grade.py reads it with the agent's model)
: > "$out/incidents.jsonl"
while read -r id _; do
  [[ -n $id ]] || continue
  if ! curl -sf -m 30 "http://localhost:19000/api/incidents/$id" | jq -c . >> "$out/incidents.jsonl"; then
    echo "::warning::incident $id could not be read"
  fi
done < <(ids_and_status)
get /status > "$out/status.json"
get /metrics > "$out/metrics.txt" || true
kubectl logs --namespace opspilot-agent deploy/agent --tail=5000 > "$out/agent.log" 2>&1 || true

echo "The agent: $(jq -c '{alerts, investigations, llm: (.llm // null | if . then {model, killSwitch, calls, tokens, refused, failed} else null end)}' "$out/status.json")"
echo "Incidents: $(grep -c . "$out/incidents.jsonl" || true)"
jq -r '(.root_cause // .hypotheses[0] // null) as $a |
  "  \(.incident_id[:8])  first alert \(.alerts | map(.occurred_at) | min)  \(.affected_services | join(", "))  " +
  "\(.status)" + (if $a then ": \($a.root_service), \($a.category) (\($a.confidence))" +
  (if .root_cause then "" else ", best guess" end) else "" end) + "  \(.token_usage) tokens"' "$out/incidents.jsonl" || true
