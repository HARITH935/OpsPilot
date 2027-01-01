#!/usr/bin/env bash
# `make fault-status`: which release of order-service runs in Docker Compose, and how many of its requests failed since
# it was started. make bad-release and make rollback start it anew, so the numbers are about the release named here.
set -euo pipefail

service=${ORDER_SERVICE_URL:-http://localhost:18081}
metrics=$(curl -fsS --max-time 5 "$service/actuator/prometheus") ||
  { echo "order-service doesn't answer at $service. Is the shop up? (make up)" >&2; exit 1; }

# One line per kind of request: http_server_requests_seconds_count{...,release="v1",status="200",uri="/api/orders"} 17
awk '
  function label(name,   found) {   # the value of one label on this line; "" if it has none
    if (!match($0, name "=\"[^\"]*\"")) return ""
    found = substr($0, RSTART, RLENGTH)
    return substr(found, length(name) + 3, length(found) - length(name) - 3)
  }
  /^http_server_requests_seconds_count\{/ && label("uri") ~ /^\/api\/orders/ {
    release = label("release")
    all += $NF
    if (label("status") >= 500) failed += $NF
  }
  END {
    if (!all) { print "order-service has answered no order request yet"; exit }
    printf "order-service runs release %s\n", release
    printf "Since it was started it answered %d order requests, %d of them with an error (%.0f %%).\n",
      all, failed, 100 * failed / all
    print "(50 are its own: it warms up with them before it takes customers.)"
  }' <<<"$metrics"
