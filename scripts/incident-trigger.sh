#!/usr/bin/env bash
# Assignment 4 — simulate a production incident in the Order service.
# Flips BREAK_DB=true so it points the DB host to a non-existent name
# and order creation starts failing. Prometheus alert "ServiceDown" /
# "HighErrorRate" should fire within ~30-60 seconds.

set -e
echo "==> Triggering Order Service incident (BREAK_DB=true)..."
BREAK_DB=true docker compose up -d --no-deps order

echo
echo "==> Watch the alert in Prometheus:"
echo "    http://localhost:9090/alerts"
echo
echo "==> Try placing an order; it should fail:"
echo "    curl -s -X POST http://localhost:8080/api/order/orders \\"
echo "         -H 'Content-Type: application/json' \\"
echo "         -d '{\"user_id\":1,\"product_id\":1,\"quantity\":1}'"
echo
echo "==> To recover, run:  ./scripts/incident-fix.sh"
