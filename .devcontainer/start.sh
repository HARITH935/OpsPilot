#!/usr/bin/env bash
# The whole lab in this Codespace with one command (step 12.9, ADR 0047): the shop, OpsPilot, and the button that breaks
# the shop for real.   .devcontainer/start.sh
#   1. looks whether this machine can do it
#   2. installs everything, with the scripts CI uses (deploy/k3s/): about 15 minutes
#   3. lets shoppers in and waits until the detector knows what normal looks like: 20 to 30 minutes
#   4. says where to click, then writes a line a minute about what is going on
# After a failure, or when the Codespace was stopped, run it again: it goes on with what is missing.
# To test this script without a Gemini key: LAB_WITHOUT_MODEL=true (OpsPilot then notices a fault but names no cause).
set -euo pipefail
cd "$(dirname "$0")/.."

LAB=$HOME/opspilot-lab   # every step's output, and which steps are done
mkdir -p "$LAB/done"
STEPS=9
number=0

# A Codespace's own GitHub token may write to the repository. agent-up.sh would hand it to the agent, which must only
# read (CLAUDE.md, Safety). Without one the agent reads the public repository as any visitor does.
unset GITHUB_TOKEN GH_TOKEN EXECUTOR_GITHUB_TOKEN

stop() { printf '\n%s\n' "$*" >&2; exit 1; }
trap 'stop "Something unforeseen failed: line $LINENO of start.sh, $BASH_COMMAND"' ERR   # never without a word
clock() { date +%H:%M; }

# running <name> <word>: does the program with this name still run? After a restart of the machine its number can belong
# to another one, so the word has to be in its command as well
running() { [[ -f $LAB/$1.pid ]] && grep -qsz -- "$2" "/proc/$(cat "$LAB/$1.pid")/cmdline"; }

# One start.sh at a time: a second one would install over the first. (Closing the browser tab doesn't end the first)
if running start start.sh && [[ $(cat "$LAB/start.pid") != "$$" ]]; then
  stop "start.sh runs already, in another terminal. Look there. Or end that one first:   kill $(cat "$LAB/start.pid")"
fi
echo $$ > "$LAB/start.pid"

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

# keep <name> <command...>: runs beside everything else, also after Ctrl+C here (setsid). Started once
keep() {
  local name=$1
  shift
  if running "$name" "${*: -1}"; then return; fi
  setsid nohup "$@" > "$LAB/$name.log" 2>&1 < /dev/null &
  echo $! > "$LAB/$name.pid"
}

# ── 1. Can this machine do it? ─────────────────────────────────────────────────────────────────────────────────────────
echo "Looking at this machine ..."
if [[ ! -f /.dockerenv && ${CODESPACES:-} != true ]]; then
  stop "This is for a GitHub Codespace. It deletes Docker's unused images and volumes: on your own computer those are yours."
fi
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
# Is the key right? Better known now than in half an hour. Asking Google for its list of models costs nothing
if [[ ${LAB_WITHOUT_MODEL:-} != true ]]; then
  GEMINI_API_KEY=$(tr -d '[:space:]' <<< "$GEMINI_API_KEY")   # a space or a line break that was copied along
  answer=$(curl -s -o /dev/null -m 20 -w '%{http_code}' -H @<(printf 'x-goog-api-key: %s' "$GEMINI_API_KEY") \
    'https://generativelanguage.googleapis.com/v1beta/models?pageSize=1') || true
  case $answer in
    200) ;;
    400 | 401 | 403) stop "Google refuses the key in GEMINI_API_KEY (HTTP $answer). Was it copied completely?
1. Open https://github.com/settings/codespaces and update the secret GEMINI_API_KEY.
2. Stop this Codespace and open it again: only then it can see the new value." ;;
    *) echo "  Google didn't say whether the key is right (HTTP $answer). I go on." ;;
  esac
fi

# A Codespace that was stopped and opened again: its cluster only has to be started, or it went with /tmp (see below)
if [[ -e $LAB/done/cluster ]]; then
  node=$(docker ps --all --quiet --filter label=io.x-k8s.kind.cluster=opspilot)
  if [[ -n $node ]]; then
    docker start "$node" > /dev/null || true
    for _ in $(seq 1 24); do kubectl get --raw /readyz > /dev/null 2>&1 && break; sleep 5; done
  fi
  if ! kubectl get --raw /readyz > /dev/null 2>&1; then
    echo "  The cluster from last time is gone. I build it again."
    rm -f "$LAB"/done/*
  fi
fi

# Room for it all: 22 GB while it installs, 15 GB in the end. A Codespace's own disk has 32, but GitHub's images take
# part of that. Its /tmp is a second disk, nearly empty: if only that one has the room, Docker moves there. The price:
# GitHub empties /tmp when a Codespace stops
room() { df --output=avail -BG "$1" | tail -n 1 | tr -dc 0-9; }   # GB
docker_to_tmp() {
  local part
  sudo pkill -x dockerd || true
  sudo pkill -x containerd || true
  for _ in $(seq 1 30); do pgrep -x 'dockerd|containerd' > /dev/null || break; sleep 1; done
  for part in docker containerd; do   # an empty folder of /tmp in the place of each of Docker's own
    sudo rm -rf "/tmp/opspilot-$part"
    sudo mkdir "/tmp/opspilot-$part"
    sudo mount --bind "/tmp/opspilot-$part" "/var/lib/$part"
  done
  setsid --wait /usr/local/share/docker-init.sh true   # as the Codespace itself starts it. setsid: Ctrl+C can't stop it
}
if [[ ! -e $LAB/done/cluster ]]; then
  # What a failed try left behind
  { kind delete cluster --name opspilot; docker volume prune --force; } > /dev/null 2>&1 || true
  if (($(room /var/lib/docker) < 24 && $(room /tmp) >= 24)); then
    echo "  This machine's own disk has only $(room /var/lib/docker) GB free. Docker moves to its second one, /tmp."
    docker_to_tmp > "$LAB/docker.log" 2>&1 || true
    docker info > /dev/null 2>&1 || stop "Docker doesn't start there. Its own words: /tmp/dockerd.log"
  fi
  if (($(room /var/lib/docker) < 24)); then
    stop "Only $(room /var/lib/docker) GB of disk are free, the lab needs 24. Delete this Codespace and make a new one."
  fi
fi
echo "  $cpus CPUs, $memory GB of memory, $(room /var/lib/docker) GB of disk free: good."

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

# Kubernetes watches many files at once: kind's own advice for "too many open files". Where it isn't allowed, one node
# mostly manages without
sudo sysctl -q -w fs.inotify.max_user_watches=524288 fs.inotify.max_user_instances=512 || true
# kind would make this network itself, but with IPv6, which not every Codespace has
docker network inspect kind > /dev/null 2>&1 || docker network create kind > /dev/null
# One Kubernetes node, as on a laptop: three would each keep their own copy of every image, too much for this disk
export KIND_CONFIG=$LAB/kind-config.yaml
cp deploy/k3s/kind-config.yaml "$KIND_CONFIG"
cat >> "$KIND_CONFIG" << END
    extraMounts:   # images of Docker Hub from a public copy first (docker-hub.toml says why)
      - containerPath: /etc/containerd/certs.d/docker.io/hosts.toml
        hostPath: $PWD/.devcontainer/docker-hub.toml
        readOnly: true
END

tools() { uv sync --locked --project loadgen && uv sync --locked --project chaos && uv sync --locked --project .devcontainer/door; }
# At most a million tokens a day here (the chart: 3 million): the free quota is one for everything that uses the key.
# The model stays off until everything is READY: a false alarm while the shop warms up would only cost tokens
agent() {
  AGENT_LLM_OFF=true deploy/k3s/agent-up.sh &&
    kubectl set env --namespace opspilot-agent deployment/agent LLM_DAILY_TOKENS=1000000 &&
    kubectl rollout status --namespace opspilot-agent deployment/agent --timeout 5m
}

echo "Installing (about 15 minutes; $LAB holds the details):"
step tools        "the shoppers and the tools" tools
step cluster      "Kubernetes, with what runs the databases and the queue" deploy/k3s/kind-up.sh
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
# The first time, and after the machine was stopped, the shop was empty: then the detector has to learn first
running shoppers shoppers.sh || rm -f "$LAB/done/ready" "$LAB/own-shoppers"
keep shoppers .devcontainer/shoppers.sh
status() {
  keep detector kubectl port-forward --namespace opspilot-agent deploy/anomaly-detector 18090:8090
  curl -sf -m 5 --retry 3 --retry-delay 2 --retry-connrefused http://localhost:18090/status
}
# The services it can't judge yet: it needs 10 minutes of complete data for each. Right after its start it knows none
unjudged() {
  status | jq -r '.services | if . == {} then error else [to_entries[] | select(.value.score == null).key] | join(", ") end' \
    2> /dev/null || echo "anything, it has only just started"
}
alarms() { status | jq '[.services[].published] | add' || echo unknown; }
model() { kubectl set env --namespace opspilot-agent deployment/agent "LLM_KILL_SWITCH=$1" > /dev/null; }   # true: off

if [[ ! -e $LAB/done/ready ]]; then
  model true
  echo
  echo "Everything runs. Shoppers come in, and the detector learns what normal looks like (20 to 30 minutes)."
  echo "Look around meanwhile, but don't break anything yet: $page"
  for _ in $(seq 1 30); do
    left=$(unjudged)
    [[ -z $left ]] && break
    echo "  $(clock)  it can't judge yet: $left"
    sleep 60
  done
  # One service can have a longer gap in its data. More than one: something is wrong
  [[ $left != *,* ]] || stop "After half an hour the detector still can't judge $left.
Are there shoppers in the shop? $LAB/shoppers.log says so. Then run .devcontainer/start.sh again."
  [[ -z $left ]] || echo "  $(clock)  It still can't judge $left, so it would miss a fault there. I go on."
  # An alarm less than 5 minutes before your fault would share its incident, and use up its three looks (live-check.sh).
  # So: 6 minutes without a new one. After 20 it starts anyway: a busy shop is a shop too
  quiet=0
  before=$(alarms)
  for _ in $(seq 1 40); do
    ((quiet >= 360)) && break
    ((quiet % 60 == 0)) && echo "  $(clock)  it knows normal now. Without an alarm for $((quiet / 60)) of 6 minutes"
    sleep 30
    now=$(alarms)
    if [[ $now == "$before" ]]; then quiet=$((quiet + 30)); else quiet=0 before=$now; fi
  done
  if [[ ${LAB_WITHOUT_MODEL:-} != true ]]; then
    model false
    kubectl rollout status --namespace opspilot-agent deployment/agent --timeout 5m > /dev/null ||
      stop "OpsPilot's agent doesn't start. More about it: kubectl get pods --namespace opspilot-agent"
  fi
  touch "$LAB/done/ready"
fi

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
    (if .repaired then ", repaired" elif .state | IN("done", "failed") then ", taken out by the lab" else "" end) end') || lab="the button's service doesn't answer"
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
