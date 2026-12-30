#!/usr/bin/env bash
# Shoppers all the time (step 12.9): in an empty shop nothing can look wrong. start.sh starts this beside everything else.
# Twenty of them, because "Consumer lag" (C07) needs that many: the orders of fewer can still be read in time.
# Locust ends when nobody can log in, as right after a Codespace was opened again. So: wait for the shop, shop, repeat.
set -uo pipefail
cd "$(dirname "$0")/../loadgen" || exit 1
while true; do
  # For two faults break.sh brings its own shoppers. These stay away as long as that file is there
  if [[ ! -e $HOME/opspilot-lab/own-shoppers ]] && curl -sf -m 5 'http://localhost/api/products?size=1' > /dev/null; then
    uv run --no-sync locust --headless -u "${SHOPPERS:-20}" -r 5 --host http://localhost --only-summary
    sleep 25   # a start logs in three users, and the gateway allows ten logins a minute
  fi
  sleep 5
done
