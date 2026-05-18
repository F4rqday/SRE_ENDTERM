"""
Product Service — catalog management (list, get, create).
"""
import os
import time
import logging
from flask import Flask, request, jsonify
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
import psycopg2
from psycopg2.extras import RealDictCursor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [product] %(levelname)s: %(message)s")
log = logging.getLogger("product")

app = Flask(__name__)

REQUEST_COUNT = Counter("product_requests_total", "Total HTTP requests", ["method", "endpoint", "status"])
REQUEST_LATENCY = Histogram("product_request_latency_seconds", "Request latency", ["endpoint"])
ERROR_COUNT = Counter("product_errors_total", "Total errors", ["endpoint"])

DB_HOST = os.getenv("DB_HOST", "postgres")
DB_NAME = os.getenv("DB_NAME", "sredb")
DB_USER = os.getenv("DB_USER", "sre")
DB_PASS = os.getenv("DB_PASS", "srepass")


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
                CREATE TABLE IF NOT EXISTS products (
                    id SERIAL PRIMARY KEY,
                    name VARCHAR(128) NOT NULL,
                    price NUMERIC(10,2) NOT NULL,
                    stock INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT NOW()
                );
            """)
            # seed a few products if table empty
            cur.execute("SELECT COUNT(*) AS c FROM products;")
            if cur.fetchone()["c"] == 0:
                cur.executemany(
                    "INSERT INTO products (name, price, stock) VALUES (%s, %s, %s)",
                    [("Laptop", 1200.00, 10), ("Headphones", 89.99, 50), ("Coffee Mug", 12.50, 200)],
                )
            conn.commit()
            cur.close()
            conn.close()
            log.info("DB initialized")
            return
        except Exception as e:
            log.warning("DB init attempt %d failed: %s", attempt + 1, e)
            time.sleep(2)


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
    return jsonify(status="ok", service="product"), 200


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


@app.route("/products", methods=["GET"])
def list_products():
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id, name, price, stock FROM products ORDER BY id;")
        rows = cur.fetchall()
        cur.close()
        conn.close()
        return jsonify(products=[dict(r) for r in rows]), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/products").inc()
        log.error("List failed: %s", e)
        return jsonify(error=str(e)), 500


@app.route("/products/<int:pid>", methods=["GET"])
def get_product(pid):
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id, name, price, stock FROM products WHERE id = %s;", (pid,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        if not row:
            return jsonify(error="not found"), 404
        return jsonify(dict(row)), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/products/<id>").inc()
        return jsonify(error=str(e)), 500


@app.route("/products", methods=["POST"])
def create_product():
    data = request.get_json(silent=True) or {}
    name, price, stock = data.get("name"), data.get("price"), data.get("stock", 0)
    if not name or price is None:
        ERROR_COUNT.labels(endpoint="/products").inc()
        return jsonify(error="name and price required"), 400
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO products (name, price, stock) VALUES (%s, %s, %s) RETURNING id;",
            (name, price, stock),
        )
        pid = cur.fetchone()["id"]
        conn.commit()
        cur.close()
        conn.close()
        return jsonify(id=pid, name=name, price=price, stock=stock), 201
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/products").inc()
        return jsonify(error=str(e)), 500


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5002)
