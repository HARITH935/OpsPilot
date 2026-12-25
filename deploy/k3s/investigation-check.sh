#!/usr/bin/env bash
# The investigation on the cluster's real data (step 9.3). Runs late in the k8s workflow, after the load test and the
# pod kills, so Jaeger has the saga's traces and Kubernetes has killed and replaced pods and their events to find (a
# deleted pod's replacement starts at 0 restarts: pod-kill-check.sh makes no container restart). One hand-made alert in
# C05's shape: the api-gateway's 5xx share and a signal on order-service. Then:
#   1. the investigation finishes: the dependency analysis and the five specialists, every tool answering;
#   2. the graph is the shop's real one, from Jaeger: at least 4 services, the saga's services in a circle;
#   3. the root candidate is order-service (the failing service behind the gateway), and each source has evidence about
#      it: its logs, its traces, its pods, its rollout history;
#   4. with an LLM (step 9.4; the pod has a Gemini key): the kill switch agent-check.sh ran with goes off for this one
#      alert (Harith's yes, 2026-12-15: one real investigation per CI run, ~2-8 calls), and the model's part is
#      checked: hypotheses whose every cited id is real evidence, a verifier's review, a conclusion (diagnosed or
#      escalated), tokens counted. A busy Gemini (429 / 503 / no answer) is a warning, not a failure: Google's
#      capacity is not this code's to prove; a request Gemini rejects (400: a bad schema) is a failure;
#   5. with Langfuse keys (step 9.5): the incident's trace in Langfuse Cloud, read back through its API: one root for
#      the alert, a span per step on the timeline, a generation per question the model answered. Wrong keys (401/403)
#      or a trace that hasn't arrived after 3 minutes are failures; Langfuse itself unreachable is a warning;
#   6. what the tools answered and, with an LLM, what the model answered (gemini.jsonl, 9.5), from AGENT_RECORD_DIR in
#      the pod (set by agent-up.sh), with the alert and the resulting incident, are copied to <out>: a cassette. The
#      replay tests (agent/tests/test_cassettes.py; test_investigation_recorded.py without an LLM) run the same
#      investigation on it, no cluster and no model, and must reach the same incident.
# Needs agent-up.sh (with AGENT_RECORD_DIR) and the obs stack. Usage: deploy/k3s/investigation-check.sh <out-dir>
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:-investigation-recorded}
record=${AGENT_RECORD_DIR:-/tmp/investigation-recorded}

source deploy/k3s/agent-lib.sh   # kafka, send, alert, connect, get, until_true, fail, at, uuid
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

connect
llm=$(get /status | jq 'has("llm")')
if [[ $llm == true ]]; then   # the switch goes off: a new pod (its /tmp, the recording folder, starts empty)
  helm upgrade agent deploy/helm/agent --namespace opspilot-agent --reuse-values --set llm.killSwitch=false \
    --wait --timeout 5m > /dev/null
  kubectl rollout status deploy/agent --namespace opspilot-agent --timeout 3m
  connect
  get /status | jq -e '.llm.killSwitch == false' > /dev/null || fail "the kill switch is still on"
  echo "the LLM is on for this alert: $(get /status | jq -c .llm)"
fi
# Only this investigation's answers in the recording: anything earlier in this pod goes first
kubectl exec --namespace opspilot-agent deploy/agent -- python -c \
  "import shutil, sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$record"

incident=$(uuid)
message=$(alert "$(uuid)" "$incident" api-gateway error_share_5xx "$(at 0)" order-service.restarts)
send "$message"
if [[ $llm == true ]]; then last=conclude wait=420; else last=gather wait=90; fi   # 2-8 model calls, 10-30 s each
until_true "/api/incidents/$incident" "[.timeline[] | select(.step == \"$last\")] | length == 1" "$wait" \
  || fail "incident $incident was not investigated within $wait s"
# The run goes on after `$last` (plan, and since 11.1 the memory step): take the incident once its timeline has stopped
# growing, or the copy below, the span count of 5. and the recorded incident.json would miss the last lines
settled=-1
for _ in $(seq 15); do
  now=$(get "/api/incidents/$incident" | jq '.timeline | length')
  [[ $now == "$settled" ]] && break
  settled=$now
  sleep 4
done
incident_json=$(get "/api/incidents/$incident")

echo "The investigation, step by step:"
echo "$incident_json" | jq -r '.timeline[] | "  \(.step): \(.summary[:400])"'
echo "$incident_json" | jq -c '{root_candidates, blast_radius, investigated, status, token_usage, probes}'

# ── 1. finished, every tool answering ─────────────────────────────────────────────────────────────────────────────
# The five tool servers' sources; "memory" (11.2) is the runbooks and earlier incidents, not a tool: checked on its own below
sources=$(echo "$incident_json" | jq -c '[.evidence[].source] | unique | map(select(. != "memory"))')
if [[ $sources == '["changes","k8s","logs","metrics","traces"]' ]]; then ok "evidence from every source: $sources"
else bad "evidence from $sources, want changes, k8s, logs, metrics, traces"; fi
# 11.2: on the way to the model the agent recalls runbook sections (step recall_memory): they are in the evidence, with
# their text and the query used, as ids the model could cite. Without a model the look ends before it.
if [[ $llm == true ]]; then
  if echo "$incident_json" | jq -e '[.evidence[] | select(.source == "memory" and (.data_ref | test("^memory:C[0-9]+:")) and (.query | length > 0))] | length >= 1' > /dev/null
  then ok "runbook sections recalled as evidence: $(echo "$incident_json" | jq -r '[.evidence[] | select(.source == "memory") | .data_ref] | join(", ")')"
  else bad "no runbook section among the evidence (memory: $(echo "$incident_json" | jq -c '[.timeline[] | select(.step == "recall_memory") | .summary]'))"; fi
fi
missing=$(echo "$incident_json" | jq -r '[.evidence[] | select(.summary | startswith("no answer")) | .query] | join("; ")')
if [[ -z $missing ]]; then ok "every tool answered ($(echo "$incident_json" | jq '.evidence | length') pieces of evidence)"
else bad "no answer from: $missing"; fi

# ── 2. the real graph ─────────────────────────────────────────────────────────────────────────────────────────────
graph=$(echo "$incident_json" | jq -c '[.evidence[] | select(.query | startswith("jaeger.service_dependencies"))][0]')
# The counts come from the summary ("N services, M links; ..."): REST no longer returns Evidence.detail, the tool's
# raw answer (12.2b: it is public through the gateway)
counts=$(echo "$graph" | jq -r '.summary | capture("(?<s>[0-9]+) services, (?<l>[0-9]+) links") | "\(.s) \(.l)"')
read -r services links <<< "$counts"
if (( services >= 4 && links >= 4 )); then ok "Jaeger's graph: $services services, $links links"
else bad "Jaeger's graph has $services services and $links links (want ≥ 4 each)"; fi
if echo "$graph" | jq -e '.summary | contains("in a circle")' > /dev/null; then ok "the saga's circle found: $(echo "$graph" | jq -r .summary)"
else bad "no circle in the graph: $(echo "$graph" | jq -r .summary)"; fi

# ── 3. the root candidate, and evidence about it from every side ─────────────────────────────────────────────────
root=$(echo "$incident_json" | jq -r '.root_candidates[0]')
if [[ $root == order-service ]]; then ok "root candidate: order-service (behind the alarming api-gateway)"
else bad "root candidate: $root, want order-service"; fi
# Logs and traces twice (9.7): the last 5 minutes and the 15 before them; the rollout history once. The specialists'
# fixed queries only: the model's probe ("probe 1: …") may call the same tool (9.8's first run: its probe asked Jaeger)
for pair in 'loki.top_errors(:2' 'jaeger.find_error_traces(:2' 'kubernetes.rollout_history(:1'; do
  query=${pair%:*} want=${pair##*:}
  if echo "$incident_json" | jq -e --arg q "$query" --argjson n "$want" \
       '[.evidence[] | select((.query | startswith($q)) and (.query | contains("order-service"))
          and (.summary | startswith("probe ") | not))] | length == $n' > /dev/null
  then ok "${query}… about order-service (×$want)"; else bad "not $want × ${query}… about order-service"; fi
done
if echo "$incident_json" | jq -e '[.evidence[] | select(.source == "logs" or .source == "traces") | .summary]
     | any(contains("in the last 5 min")) and any(contains("the 15 min before"))' > /dev/null
then ok "logs and traces before and now: $(echo "$incident_json" | jq -r '[.evidence[] | select(.source == "logs")][0].summary[:200]')"
else bad "no before / now windows in the logs and traces"; fi
if echo "$incident_json" | jq -e '[.evidence[] | select(.query == "kubernetes.get_pods({})")] | length == 1' > /dev/null
then ok "every pod of opspilot-apps: $(echo "$incident_json" | jq -r '.evidence[] | select(.query == "kubernetes.get_pods({})") | .summary[:200]')"
else bad "no kubernetes.get_pods({}) evidence"; fi
# An empty answer must not stand for "no errors": every service with traffic gets a 5xx share, 0 % included
errors=$(echo "$incident_json" | jq -r '[.evidence[] | select(.summary | startswith("share of 5xx"))][0].summary')
if [[ $errors == *api-gateway* ]]; then ok "$errors"; else bad "the 5xx share names no api-gateway: $errors"; fi
# The helm tests' finished pods (phase Succeeded, 0/1 ready by design) are not counted as unwell
if echo "$incident_json" | jq -e '.evidence[] | select(.query == "kubernetes.get_pods({})") | .summary | contains("(Succeeded)") | not' > /dev/null
then ok "finished helm test pods are not counted as unwell"; else bad "a finished pod counted as unwell"; fi

# ── 4. the model's part ───────────────────────────────────────────────────────────────────────────────────────────
if [[ $llm == true ]]; then
  made=$(echo "$incident_json" | jq -r '[.timeline[] | select(.step == "hypotheses")][0].summary')
  if [[ $made == "no hypotheses: "* && $made =~ (Gemini\ answered\ (429|500|503)|no\ answer\ from\ Gemini) ]]; then
    echo "::warning::Gemini was busy, the model's part is not checked this run: $made"
  else
    # Formed, as the hypotheses step says ("1 hypotheses: h1 …"): since 9.7 the reviewer may refute them all by the
    # end, and an incident with none left escalates. That is an answer; only none formed at all is a failure
    if [[ $made =~ ^[1-9][0-9]*\ hypothes ]] && echo "$incident_json" | jq -e '.token_usage > 0' > /dev/null
    then ok "the model formed hypotheses ($(echo "$incident_json" | jq .token_usage) tokens so far, $(echo "$incident_json" | jq '.hypotheses | length') left at the end): $made"
    else bad "no hypotheses: $made"; fi
    # Every id a hypothesis or the root cause cites is a real piece of evidence (code checks it; this proves it)
    if echo "$incident_json" | jq -e '[.evidence[].data_ref] as $ids
         | [.hypotheses[], (.root_cause // empty) | .supporting[], .contradicting[]] | all(. as $i | $ids | index($i))' > /dev/null
    then ok "every cited id is real evidence"; else bad "a hypothesis cites an id that is not evidence"; fi
    if echo "$incident_json" | jq -e '[.timeline[].step] | index("verifier")' > /dev/null
    then ok "reviewed: $(echo "$incident_json" | jq -r '[.timeline[] | select(.step == "verifier")][-1].summary[:400]')"
    else bad "no verifier step"; fi
    # 9.7: every look checks once before it concludes, a real tool call the model picked. Except when the review
    # refuted every hypothesis: with none left, after_verifier goes straight to conclude (the model's answer varies,
    # so this run can legitimately end that way; found by PR #146's k8s run, an escalation with 0 probes)
    if echo "$incident_json" | jq -e '[.timeline[].step] | index("probe")' > /dev/null
    then ok "probed: $(echo "$incident_json" | jq -r '[.timeline[] | select(.step == "probe")][0].summary[:300]')"
    elif echo "$incident_json" | jq -e '(.hypotheses | length) == 0' > /dev/null
    then ok "no probe needed: the review left no hypothesis (nothing to check)"
    else bad "no probe step"; fi
    if echo "$incident_json" | jq -e '.status == "diagnosed" or .status == "escalated"' > /dev/null
    then ok "concluded ($(echo "$incident_json" | jq -r .status)): $(echo "$incident_json" | jq -r '.timeline[-1].summary[:400]')"
    else bad "not concluded: status $(echo "$incident_json" | jq -r .status)"; fi
  fi
  get /metrics | grep '^agent_llm' || true
fi

# The model's questions in this pod (the switch above restarted it, so its counters are this alert's): each one a
# generation in Langfuse; the answered ones (calls and cache hits) a line of the cassette
status=$(get /status)
answered=$(echo "$status" | jq '[.llm // {} | .calls, .cacheHits] | add // 0')
asked=$(echo "$status" | jq '[.llm // {} | .calls, .cacheHits, .failed, (.refused // {} | add)] | add // 0')

# ── 5. the trace in Langfuse Cloud ────────────────────────────────────────────────────────────────────────────────
if [[ $(echo "$status" | jq -c .tracing) == null ]]; then
  echo "no Langfuse keys (secrets LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY): the trace is not checked"
else
  trace="" reason=""
  for _ in $(seq 18); do   # Langfuse stores what it receives within seconds, usually
    # The timeline is read again every time: the memory step (11.1) can still be at work (the first embedding loads the
    # model, a minute on a CI CPU) and adds its line, and its span, when it is done
    # A plan that waits for an admin: the paused human_approval step has its span already, its line only with the answer
    steps=$(get "/api/incidents/$incident" | jq '(.timeline | length) + (if .approval == "pending" then 1 else 0 end)')
    want="{\"AGENT\":1,\"SPAN\":$steps,\"GENERATION\":$asked}"
    if line=$(kubectl exec --namespace opspilot-agent deploy/agent -- python -m app.tracing "$incident"); then
      got=$(echo "$line" | jq -c '.types | with_entries(.key |= ascii_upcase) | {AGENT, SPAN, GENERATION} | map_values(. // 0)')
      if [[ $got == "$want" ]]; then trace=$line; break; fi
      reason="stored so far: $got, want $want"
    else
      reason=$(echo "$line" | jq -r '.error // "no answer"')
      if [[ $reason == *"HTTP Error 401"* || $reason == *"HTTP Error 403"* ]]; then break; fi   # the keys: no use waiting
    fi
    sleep 10
  done
  if [[ -n $trace ]]; then
    ok "the trace in Langfuse: $(echo "$trace" | jq -c '{observations, types, levels}')"
    echo "      open it (logged in to Langfuse): $(echo "$trace" | jq -r '.url // "no address"')"
  elif [[ $reason == *"HTTP Error 401"* || $reason == *"HTTP Error 403"* ]]; then bad "Langfuse refused the keys: $reason"
  elif [[ $reason == "stored so far"* ]]; then bad "the trace in Langfuse is not what the agent did: $reason"
  else echo "::warning::Langfuse could not be read, the trace is not checked this run: $reason"; fi
fi

# ── 6. the cassette, for the replay tests ─────────────────────────────────────────────────────────────────────────
incident_json=$(get "/api/incidents/$incident")   # the final state: it now has the memory step's line too
mkdir -p "$out"
if kubectl exec --namespace opspilot-agent deploy/agent -- tar -C "$record" -cf - . | tar -C "$out" -xf -; then
  echo "$message" | jq . > "$out/alert.json"
  echo "$incident_json" | jq . > "$out/incident.json"
  ok "recorded: $(ls "$out" | tr '\n' ' ')($(du -sh "$out" | cut -f1))"
  if [[ $llm == true ]]; then
    # No file at all when the model gave no answer (a 429, a kill switch): that is 0 lines, not a failure of the
    # script. `cat missing | wc -l` under `pipefail` used to end the whole check silently (PR #150's k8s run)
    lines=0
    if [[ -f $out/gemini.jsonl ]]; then lines=$(wc -l < "$out/gemini.jsonl" | tr -d ' '); fi
    if (( lines == answered && lines > 0 )); then ok "the model's $lines answers recorded: the whole investigation replays"
    elif [[ $made =~ (Gemini\ answered\ (429|500|503)|no\ answer\ from\ Gemini) ]]; then echo "::warning::Gemini was busy: $lines answers recorded"
    else bad "$lines of the model's $answered answers recorded"; fi
  fi
else
  bad "could not copy the recorded answers out of the pod"
fi

if (( failed )); then
  kubectl logs --namespace opspilot-agent deploy/agent --tail=60 || true
  echo "The investigation: something failed (above)"
  exit 1
fi
echo "The investigation: every source answered, the real graph, order-service found behind the gateway$(
  [[ $llm == true ]] && echo ", and the model's reasoning checked")"
