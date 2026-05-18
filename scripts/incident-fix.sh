#!/usr/bin/env bash
# Recovery for the Assignment 4 incident — redeploy order with the
# correct DB config.

set -e
echo "==> Restoring Order Service (BREAK_DB=false)..."
BREAK_DB=false docker compose up -d --no-deps order

echo "==> Waiting for /ready to return 200..."
for i in {1..20}; do
  if curl -fsS http://localhost:8080/api/order/health >/dev/null 2>&1; then
    echo "==> Order service is responding."
    break
  fi
  sleep 2
done

echo "==> Verify with: curl -s -X POST http://localhost:8080/api/order/orders \\"
echo "       -H 'Content-Type: application/json' \\"
echo "       -d '{\"user_id\":1,\"product_id\":1,\"quantity\":1}'"
