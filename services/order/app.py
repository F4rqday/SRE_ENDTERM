"""
Order Service — processes orders. Calls product service to verify stock,
then payment service to charge. Has a FAULT_MODE toggle used for incident simulation.

To simulate the Assignment 4 incident, redeploy with env BREAK_DB=true — the service
will then try to connect to a wrong DB host and fail (= Order service down).
"""
import os
import time
import logging
import requests
from flask import Flask, request, jsonify
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
import psycopg2
from psycopg2.extras import RealDictCursor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [order] %(levelname)s: %(message)s")
log = logging.getLogger("order")

app = Flask(__name__)

REQUEST_COUNT = Counter("order_requests_total", "Total HTTP requests", ["method", "endpoint", "status"])
REQUEST_LATENCY = Histogram("order_request_latency_seconds", "Request latency", ["endpoint"])
ERROR_COUNT = Counter("order_errors_total", "Total errors", ["endpoint"])
ORDERS_CREATED = Counter("orders_created_total", "Orders successfully created")

# Incident-simulation toggle. If true, point DB to a non-existent host
# so every order attempt blows up exactly like a real misconfig would.
BREAK_DB = os.getenv("BREAK_DB", "false").lower() == "true"

DB_HOST = "nonexistent-db" if BREAK_DB else os.getenv("DB_HOST", "postgres")
DB_NAME = os.getenv("DB_NAME", "sredb")
DB_USER = os.getenv("DB_USER", "sre")
DB_PASS = os.getenv("DB_PASS", "srepass")

PRODUCT_URL = os.getenv("PRODUCT_URL", "http://product:5002")
PAYMENT_URL = os.getenv("PAYMENT_URL", "http://payment:5004")
NOTIFICATION_URL = os.getenv("NOTIFICATION_URL", "http://notification:5005")

if BREAK_DB:
    log.warning("BREAK_DB=true — running in INCIDENT-SIMULATION mode!")


def get_db():
    return psycopg2.connect(
        host=DB_HOST, dbname=DB_NAME, user=DB_USER, password=DB_PASS,
        cursor_factory=RealDictCursor, connect_timeout=3,
    )


def init_db():
    for attempt in range(10):
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    product_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    total NUMERIC(10,2) NOT NULL,
                    status VARCHAR(32) DEFAULT 'created',
                    created_at TIMESTAMP DEFAULT NOW()
                );
            """)
            conn.commit()
            cur.close()
            conn.close()
            log.info("DB initialized")
            return
        except Exception as e:
            log.warning("DB init attempt %d failed: %s", attempt + 1, e)
            time.sleep(2)
    log.error("Could not initialize DB after retries (BREAK_DB=%s)", BREAK_DB)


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
    # Liveness — we're up even if DB is broken (otherwise the orchestrator restarts us
    # in a loop and we never see the incident in monitoring).
    return jsonify(status="ok", service="order", break_db=BREAK_DB), 200


@app.route("/ready")
def ready():
    try:
        get_db().close()
        return jsonify(status="ready"), 200
    except Exception as e:
        return jsonify(status="not ready", error=str(e)), 503


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


@app.route("/orders", methods=["POST"])
def create_order():
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    product_id = data.get("product_id")
    quantity = data.get("quantity", 1)

    if not user_id or not product_id:
        ERROR_COUNT.labels(endpoint="/orders").inc()
        return jsonify(error="user_id and product_id required"), 400

    # 1. Look up the product
    try:
        r = requests.get(f"{PRODUCT_URL}/products/{product_id}", timeout=3)
        if r.status_code != 200:
            ERROR_COUNT.labels(endpoint="/orders").inc()
            return jsonify(error="product not found"), 404
        product = r.json()
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/orders").inc()
        log.error("Product service call failed: %s", e)
        return jsonify(error="product service unavailable"), 503

    total = float(product["price"]) * quantity

    # 2. Charge via payment service
    try:
        r = requests.post(
            f"{PAYMENT_URL}/pay",
            json={"user_id": user_id, "amount": total},
            timeout=3,
        )
        if r.status_code != 200:
            ERROR_COUNT.labels(endpoint="/orders").inc()
            return jsonify(error="payment failed"), 402
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/orders").inc()
        log.error("Payment service call failed: %s", e)
        return jsonify(error="payment service unavailable"), 503

    # 3. Save the order
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO orders (user_id, product_id, quantity, total, status) "
            "VALUES (%s, %s, %s, %s, 'paid') RETURNING id;",
            (user_id, product_id, quantity, total),
        )
        order_id = cur.fetchone()["id"]
        conn.commit()
        cur.close()
        conn.close()
        ORDERS_CREATED.inc()
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/orders").inc()
        log.error("DB insert failed: %s", e)
        return jsonify(error="database unavailable"), 500

    # 4. Notify (best-effort, don't fail the order if it errors)
    try:
        requests.post(
            f"{NOTIFICATION_URL}/notify",
            json={"user_id": user_id, "message": f"Order {order_id} confirmed"},
            timeout=2,
        )
    except Exception as e:
        log.warning("Notification failed: %s", e)

    return jsonify(id=order_id, user_id=user_id, product_id=product_id,
                   quantity=quantity, total=total, status="paid"), 201


@app.route("/orders", methods=["GET"])
def list_orders():
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id, user_id, product_id, quantity, total, status, created_at "
                    "FROM orders ORDER BY id DESC LIMIT 100;")
        rows = cur.fetchall()
        cur.close()
        conn.close()
        return jsonify(orders=[dict(r) for r in rows]), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/orders").inc()
        return jsonify(error=str(e)), 500


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5003)
