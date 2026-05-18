"""
Payment Service — simulated payment processor.
Always succeeds unless amount is negative or > 10000 (toy fraud rule).
"""
import os
import time
import random
import logging
from flask import Flask, request, jsonify
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

logging.basicConfig(level=logging.INFO, format="%(asctime)s [payment] %(levelname)s: %(message)s")
log = logging.getLogger("payment")

app = Flask(__name__)

REQUEST_COUNT = Counter("payment_requests_total", "Total HTTP requests", ["method", "endpoint", "status"])
REQUEST_LATENCY = Histogram("payment_request_latency_seconds", "Request latency", ["endpoint"])
PAYMENTS_OK = Counter("payments_succeeded_total", "Successful payments")
PAYMENTS_FAIL = Counter("payments_failed_total", "Failed payments")

# small artificial latency so the latency SLO is meaningful in demo
LATENCY_MS = int(os.getenv("FAKE_LATENCY_MS", "30"))


@app.before_request
def start_timer():
    request._start = time.time()


@app.after_request
def record_metrics(response):
    if hasattr(request, "_start"):
        REQUEST_LATENCY.labels(endpoint=request.path).observe(time.time() - request._start)
    REQUEST_COUNT.labels(method=request.method, endpoint=request.path, status=response.status_code).inc()
    return response


@app.route("/health")
def health():
    return jsonify(status="ok", service="payment"), 200


@app.route("/ready")
def ready():
    return jsonify(status="ready"), 200


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


@app.route("/pay", methods=["POST"])
def pay():
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    amount = data.get("amount")
    if amount is None:
        PAYMENTS_FAIL.inc()
        return jsonify(error="amount required"), 400
    # simulate processing latency
    time.sleep(LATENCY_MS / 1000.0 + random.uniform(0, 0.02))
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        PAYMENTS_FAIL.inc()
        return jsonify(error="invalid amount"), 400
    if amount <= 0 or amount > 10000:
        PAYMENTS_FAIL.inc()
        log.info("Payment rejected user=%s amount=%s", user_id, amount)
        return jsonify(status="rejected", reason="amount out of range"), 402
    txid = f"tx-{int(time.time()*1000)}-{random.randint(1000,9999)}"
    PAYMENTS_OK.inc()
    log.info("Payment OK user=%s amount=%s tx=%s", user_id, amount, txid)
    return jsonify(status="ok", tx_id=txid, amount=amount), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5004)
