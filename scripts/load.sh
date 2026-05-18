#!/usr/bin/env bash
# Generate steady load against the frontend so Grafana shows nice graphs.
# Usage:  ./scripts/load.sh [DURATION_SECONDS] [RPS]
# Example: ./scripts/load.sh 120 5     # 2 minutes at ~5 req/s

DUR="${1:-60}"
RPS="${2:-3}"
HOST="${HOST:-http://localhost:8080}"
SLEEP=$(awk -v r="$RPS" 'BEGIN { print 1/r }')

echo "Hitting $HOST for ${DUR}s at ~${RPS} rps"
END=$(( $(date +%s) + DUR ))

i=0
while [ "$(date +%s)" -lt "$END" ]; do
  i=$((i+1))
  curl -s -o /dev/null "$HOST/api/product/products" &
  curl -s -o /dev/null -X POST "$HOST/api/order/orders" \
       -H "Content-Type: application/json" \
       -d '{"user_id":1,"product_id":1,"quantity":1}' &
  curl -s -o /dev/null "$HOST/api/notification/inbox" &
  wait
  sleep "$SLEEP"
done

echo "Sent ~$((i*3)) requests."
