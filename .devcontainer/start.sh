#!/usr/bin/env bash
# The whole lab in this Codespace with one command (step 12.9, ADR 0046): the shop, OpsPilot, and the button that breaks
# the shop for real.   .devcontainer/start.sh
#   1. looks whether this machine can do it
#   2. installs everything, with the scripts CI uses (deploy/k3s/): about 12 minutes
#   3. lets shoppers in and waits until the detector knows what normal looks like: about 20 minutes
#   4. says where to click, then writes a line a minute about what is going on
# After a failure run it again: it goes on with the step that failed.
# To test this script without a Gemini key: LAB_WITHOUT_MODEL=true (OpsPilot then notices a fault but names no cause).
set -euo pipefail
cd "$(dirname "$0")/.."

LAB=${LAB:-$HOME/opspilot-lab}   # every step's output, and which steps are done
mkdir -p "$LAB/done"
STEPS=9
number=0

# A Codespace's own GitHub token may write to the repository. agent-up.sh would hand it to the agent, which must only
# read (CLAUDE.md, Safety). Without one the agent reads the public repository as any visitor does.
unset GITHUB_TOKEN GH_TOKEN EXECUTOR_GITHUB_TOKEN

stop() { printf '\n%s\n' "$*" >&2; exit 1; }
clock() { date +%H:%M; }

# step <name> <what it is> <command...>: runs it once, its output in a file. Again after a failure, never after a success
step() {
  local name=$1 what=$2 begin=$SECONDS
  shift 2
  number=$((number + 1))
  if [[ -e $LAB/done/$name ]]; then echo "  $number/$STEPS  $what: done before"; return; fi
  echo "  $number/$STEPS  $(clock)  $what"
  if ! "$@" > "$LAB/$name.log" 2>&1; then
    tail -n 30 "$LAB/$name.log"
    stop "This step failed. Its whole output: $LAB/$name.log
Run .devcontainer/start.sh again: it goes on from here."
  fi
  touch "$LAB/done/$name"
  # What a step built is in the cluster now. Docker's own copy and its build cache would fill half of this disk
  { docker builder prune --all --force && docker image prune --all --force; } > /dev/null 2>&1 || true
  echo "                done in $(((SECONDS - begin) / 60)) min $(((SECONDS - begin) % 60)) s"
}

# keep <name> <command...>: runs beside everything else, also after Ctrl+C here (setsid). Started once. After a restart of
# the machine its number can belong to another program, so the command's last word has to fit as well
keep() {
  local name=$1
  shift
  if [[ -f $LAB/$name.pid ]] && grep -qsz -- "${*: -1}" "/proc/$(cat "$LAB/$name.pid")/cmdline"; then return; fi
  setsid nohup "$@" > "$LAB/$name.log" 2>&1 < /dev/null &
  echo $! > "$LAB/$name.pid"
}

# ── 1. Can this machine do it? ─────────────────────────────────────────────────────────────────────────────────────────
echo "Looking at this machine ..."
cpus=$(nproc)
memory=$(awk '/^MemTotal/ {printf "%d", $2 / 1000000}' /proc/meminfo)   # GB
if ((cpus < 4 || memory < 15)); then
  stop "This machine has $cpus CPUs and $memory GB of memory. The lab needs 4 CPUs and 16 GB.
Delete this Codespace and make a new one with the 4-core machine."
fi
for _ in $(seq 1 30); do docker info > /dev/null 2>&1 && break; sleep 2; done   # it starts together with the Codespace
docker info > /dev/null 2>&1 || stop "Docker doesn't answer on this machine. Its own words: /tmp/dockerd.log"
if [[ $(docker info --format '{{.CgroupVersion}}') != 2 ]]; then
  stop "This machine's Linux still has cgroup v1. Kubernetes 1.36 needs v2, so the lab can't run here."
fi
if [[ -z ${GEMINI_API_KEY:-} && ${LAB_WITHOUT_MODEL:-} != true ]]; then
  stop "OpsPilot finds a cause with Google's Gemini, and this Codespace has no key for it.
1. Get a free key: https://aistudio.google.com/apikey
2. Open https://github.com/settings/codespaces, 'New secret': the name GEMINI_API_KEY, your key, this repository.
3. Stop this Codespace and open it again: only then it can see the new secret.
Never paste the key into a file here."
fi
# A Codespace that was stopped and opened again: start the cluster, too. If it doesn't come back, build it again
if [[ -e $LAB/done/cluster ]]; then
  docker ps --all --quiet --filter label=io.x-k8s.kind.cluster=opspilot | xargs -r docker start > /dev/null || true
  for _ in $(seq 1 24); do kubectl get --raw /readyz > /dev/null 2>&1 && break; sleep 5; done
  if ! kubectl get --raw /readyz > /dev/null 2>&1; then
    echo "The cluster from last time doesn't come back: building it again."
    rm -f "$LAB"/done/*
  fi
fi
free=$(df --output=avail -BG /var/lib/docker | tail -n 1 | tr -dc 0-9)
if [[ ! -e $LAB/done/cluster ]] && ((free < 20)); then
  stop "Only $free GB of disk are free, the lab needs about 20. Delete this Codespace and make a new one."
fi
echo "  $cpus CPUs, $memory GB of memory, $free GB of disk free: good."

# ── 2. Install everything ──────────────────────────────────────────────────────────────────────────────────────────────
# Passwords for this machine only: every change-me of the template becomes a random value. The file is never in Git
if [[ ! -f deploy/docker/.env ]]; then
  cp deploy/docker/.env.example deploy/docker/.env
  chmod 600 deploy/docker/.env
  for key in $(grep -E '^[A-Z_]+=change-me$' deploy/docker/.env | cut -d= -f1); do
    sed -i "s/^$key=change-me\$/$key=$(openssl rand -hex 16)/" deploy/docker/.env
  done
fi
DEMO_USERS_PASSWORD=$(grep '^DEMO_USERS_PASSWORD=' deploy/docker/.env | cut -d= -f2-)
export DEMO_USERS_PASSWORD

# Kubernetes watches many files at once: kind's own advice for "too many open files"
sudo sysctl -q -w fs.inotify.max_user_watches=524288 fs.inotify.max_user_instances=512
# kind would make this network itself, but with IPv6, which not every Codespace has
docker network inspect kind > /dev/null 2>&1 || docker network create kind > /dev/null
# One Kubernetes node, as on a laptop: three would each keep their own copy of every image, too much for this disk
if [[ -z ${KIND_CONFIG:-} ]]; then
  export KIND_CONFIG=$LAB/kind-config.yaml
  cp deploy/k3s/kind-config.yaml "$KIND_CONFIG"
  cat >> "$KIND_CONFIG" << END
    extraMounts:   # images of Docker Hub from a public copy first (docker-hub.toml says why)
      - containerPath: /etc/containerd/certs.d/docker.io/hosts.toml
        hostPath: $PWD/.devcontainer/docker-hub.toml
        readOnly: true
END
fi

cluster() { kind delete cluster --name opspilot; deploy/k3s/kind-up.sh; }   # what a failed try left is in the way
python() { (cd loadgen && uv sync --locked) && (cd chaos && uv sync --locked) && (cd .devcontainer/door && uv sync --locked); }
# At most a million tokens a day here (the chart: 3 million): the free quota is one for everything that uses the key
agent() {
  AGENT_LLM_OFF=${LAB_WITHOUT_MODEL:-false} deploy/k3s/agent-up.sh &&
    kubectl set env --namespace opspilot-agent deployment/agent LLM_DAILY_TOKENS=1000000 &&
    kubectl rollout status --namespace opspilot-agent deployment/agent --timeout 5m
}

echo "Installing (about 12 minutes; $LAB holds the details):"
step python       "the shoppers and the tools" python
step cluster      "Kubernetes, with what runs the databases and the queue" cluster
step monitoring   "monitoring: Prometheus, logs, traces" deploy/k3s/obs-up.sh
step shop         "the shop" env SHOP_VALUES=deploy/helm/opspilot/values-chaos.yaml deploy/k3s/shop-up.sh
step chaos        "Chaos Mesh, which breaks things" deploy/k3s/chaos-up.sh
step detector     "the anomaly detector" deploy/k3s/detector-up.sh
step agent        "OpsPilot's agent" agent
step chaos-api    "the button's own service" env FAULT_AT_MOST=1800 deploy/k3s/chaos-api-up.sh
step command-center "the Command Center, OpsPilot's page" deploy/k3s/dashboard-up.sh

page=http://localhost:8000
if [[ -n ${CODESPACE_NAME:-} ]]; then page="https://$CODESPACE_NAME-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"; fi
keep door env -C .devcontainer/door uv run --no-sync python main.py

# ── 3. Shoppers, and a detector that knows what normal looks like ──────────────────────────────────────────────────────
# Five shoppers all the time, as in the lab's own runs: in an empty shop nothing can look wrong
keep shoppers env -C loadgen uv run --no-sync locust --headless -u 5 -r 5 --host http://localhost --only-summary
status() {
  keep detector kubectl port-forward --namespace opspilot-agent deploy/anomaly-detector 18090:8090
  curl -sf -m 5 --retry 3 --retry-delay 2 --retry-connrefused http://localhost:18090/status
}
echo
echo "Everything runs. Shoppers are in the shop, and the detector learns what normal looks like (about 20 minutes)."
echo "Look around meanwhile, but don't break anything yet: $page"
# It can judge a service once it has 10 minutes of complete data
for _ in $(seq 1 25); do
  now=$(status) || now='{"services": {}}'
  if jq -e '.services | length > 0 and all(.[]; .score != null)' <<< "$now" > /dev/null; then break; fi
  echo "  $(clock)  it can judge $(jq -r '"\([.services[] | select(.score != null)] | length) of \(.services | length)"' <<< "$now") services"
  sleep 60
done
# An alarm less than 5 minutes before your fault would share its incident, and use up its three looks (live-check.sh).
# So: 6 minutes without a new one. After 20 it starts anyway: a busy shop is a shop too
alarms() { status | jq '[.services[].published] | add' || echo unknown; }
quiet=0
before=$(alarms)
for _ in $(seq 1 40); do
  ((quiet >= 360)) && break
  ((quiet % 60 == 0)) && echo "  $(clock)  it can judge all of them. Without an alarm for $((quiet / 60)) of 6 minutes"
  sleep 30
  now=$(alarms)
  if [[ $now == "$before" ]]; then quiet=$((quiet + 30)); else quiet=0 before=$now; fi
done

# ── 4. Your turn ───────────────────────────────────────────────────────────────────────────────────────────────────────
cat << END

  ────────────────────────────────────────────────────────────────────────────────────────────
  $(clock)  READY. Everything is healthy, and nobody has told OpsPilot anything.

  1. Open   $page/#/chaos-lab
  2. Press "Break it yourself" on one card. Good first ones: "Crash loop after a bad config", "Bad deploy".
  3. Wait. When OpsPilot notices, the page takes you to its incident (a few minutes).
  4. Read its cause and its plan. Approve it if you believe it. Reject it, and it looks again.

  Four more faults have no button. In a second terminal:   .devcontainer/break.sh
  When you have finished, DELETE this Codespace: https://github.com/codespaces
  ────────────────────────────────────────────────────────────────────────────────────────────

END

# GitHub stops a Codespace after 30 minutes without a key pressed or a line written in a terminal; the web page doesn't
# count. So a line a minute, for two hours: a forgotten Codespace must not eat the whole month's free time
look() {
  local lab incident id
  lab=$(curl -sf -m 10 http://localhost/api/chaos | jq -r '.run | if . == null then "nothing broken yet" else
    "\(.scenario) \(.name): \({checking: "about to go in", broken: "in the shop", recovering: "out again, the shop recovers", done: "over", failed: "over"}[.state])" +
    (if .repaired then ", repaired by the approved plan" else "" end) end') || lab="the button's service doesn't answer"
  id=$(curl -sf -m 10 -H 'Content-Type: application/json' -d '{"query":"{ incidents(first: 1) { edges { node { id } } } }"}' \
    http://localhost/graphql | jq -r '.data.incidents.edges[0].node.id // empty') || id=""
  incident="no incident"
  if [[ -n $id ]]; then
    incident=$(curl -sf -m 10 "http://localhost/api/incidents/$id" | jq -r '"\(.incident_id): \(.status)" +
      (if .plan != null and .approval == "pending" then ", WAITS FOR YOUR ANSWER: \(.plan.action) \(.plan.target)" else "" end)') || incident="$id"
  fi
  echo "  $(clock)  $lab  |  $incident"
}
for _ in $(seq 1 "${LAB_LINES:-120}"); do look; sleep 60; done
echo "Two hours are over, so I stop writing. Without another key pressed here, GitHub stops this Codespace in 30 minutes."
