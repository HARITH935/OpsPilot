#!/usr/bin/env bash
# Follows the README's "Run locally" to the letter, with a stopwatch (Phase 14: runnable locally within 15 minutes).
# The commands are read out of README.md and never copied here, so a README that no longer works turns this red.
# For a machine that can be thrown away (the quick-start workflow): it builds and starts the whole shop in Docker.
# Usage: .github/scripts/quick-start.sh
set -euo pipefail
README="$(cd "$(dirname "$0")/../.." && pwd)/README.md"
LIMIT=900   # seconds: the 15 minutes
cd "$(mktemp -d)"

fail() { echo "::error::$1"; exit 1; }
# The n-th bash block of the section "Run locally"
block() {
  awk -v want="$1" '/^## /{here = ($0 == "## Run locally")} here && /^```bash$/{n++; on = (n == want); next} /^```$/{on = 0} on' "$README"
}
# From step <from> up to step <to> of the shop's block, which numbers its steps: "# 1. ...", "# 2. ..."
steps() {
  block 2 | awk -v from="# $1." -v to="# $2." 'index($0, to) == 1 {on = 0} index($0, from) == 1 {on = 1} on'
}
clock() { printf '%d min %02d s' $(($1 / 60)) $(($1 % 60)); }
# Bytes the machine has received so far, on the network card that leads to the internet
received() { cat "/sys/class/net/$(ip route show default | awk '{print $5; exit}')/statistics/rx_bytes" 2> /dev/null || echo 0; }

[ -n "$(block 1)" ] && [ -n "$(steps 1 3)" ] && [ -n "$(steps 3 4)" ] && [ -n "$(steps 4 5)" ] ||
  fail "README.md, \"Run locally\": its two bash blocks or the steps # 1. to # 4. are not where this script looks"
before=$(received)

echo "::group::The recorded incidents"
block 1
set -m   # the block ends in a server: its own process group, so that all of it can be stopped
bash -e <(block 1) < /dev/null > recordings.log 2>&1 &
server=$!
set +m
stop_server() { kill -- -$server 2> /dev/null && wait $server 2> /dev/null || true; }
trap stop_server EXIT
until curl -sf -o /dev/null http://localhost:5173/; do
  kill -0 $server 2> /dev/null || { cat recordings.log; fail "the first block ended before the page was there"; }
  [ $SECONDS -lt $LIMIT ] || fail "no page after 15 minutes"
  sleep 1
done
curl -sf http://localhost:5173/recorded/incidents.json | jq -e '.incidents | length > 0' > /dev/null || fail "the page has no recorded incidents"
page=$SECONDS
stop_server
echo "The page and its incidents after $(clock $page)"
echo "::endgroup::"

cd OpsPilot   # "Run from the repo root"
echo "::group::The shop: settings, build, start"
steps 1 3
bash -euo pipefail <(steps 1 3)
healthy=$SECONDS
echo "Everything healthy after another $(clock $((healthy - page)))"
echo "::endgroup::"

steps 3 4
answer=$(bash -euo pipefail <(steps 3 4 | grep -v PASTE-THE-ORDER-ID))
order=$(jq -er .orderId <<< "$answer") || fail "the order was not taken: $answer"
ask=$(steps 3 4 | grep PASTE-THE-ORDER-ID)
state=""
for _ in $(seq 1 60); do
  state=$(bash -c "${ask/PASTE-THE-ORDER-ID/$order}" 2> /dev/null | jq -r .status) || true
  [ "$state" = CONFIRMED ] && break
  sleep 1
done
[ "$state" = CONFIRMED ] || fail "a minute after the order it is still '$state'"
all=$SECONDS
echo "Order $order: CONFIRMED after $((all - healthy)) s"
megabytes=$((($(received) - before) / 1000000))
bash -euo pipefail <(steps 4 5)

{
  echo "### The README's \"Run locally\", followed on a clean machine"
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| The recorded incidents: clone, install, page open | $(clock $page) |"
  echo "| The shop: settings file, build, start, everything healthy | $(clock $((healthy - page))) |"
  echo "| The first order CONFIRMED | $((all - healthy)) s |"
  echo "| **Everything** | **$(clock $all)** (limit: 15 min) |"
  echo "| Downloaded | $megabytes MB: $(clock $((megabytes * 8 / 50))) on a 50 Mbit/s line |"
  echo
  echo "The machine: $(nproc) processors, $(awk '/MemTotal/{printf "%.0f GB", $2 / 1000000}' /proc/meminfo) of memory and a much faster line than most homes have."
} | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
[ $all -le $LIMIT ] || fail "it took longer than 15 minutes"
