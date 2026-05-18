"""
User Profile Service — stores profile info (display name, email, etc).
"""
import os
import time
import logging
from flask import Flask, request, jsonify
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
import psycopg2
from psycopg2.extras import RealDictCursor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [user-profile] %(levelname)s: %(message)s")
log = logging.getLogger("user-profile")

app = Flask(__name__)

REQUEST_COUNT = Counter("user_profile_requests_total", "Total HTTP requests", ["method", "endpoint", "status"])
REQUEST_LATENCY = Histogram("user_profile_request_latency_seconds", "Request latency", ["endpoint"])
ERROR_COUNT = Counter("user_profile_errors_total", "Total errors", ["endpoint"])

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
                CREATE TABLE IF NOT EXISTS profiles (
                    user_id INTEGER PRIMARY KEY,
                    display_name VARCHAR(128),
                    email VARCHAR(128),
                    updated_at TIMESTAMP DEFAULT NOW()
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
    return jsonify(status="ok", service="user-profile"), 200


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


@app.route("/profiles/<int:user_id>", methods=["GET"])
def get_profile(user_id):
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT user_id, display_name, email FROM profiles WHERE user_id = %s;", (user_id,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        if not row:
            return jsonify(error="not found"), 404
        return jsonify(dict(row)), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/profiles/<id>").inc()
        return jsonify(error=str(e)), 500


@app.route("/profiles", methods=["POST"])
def upsert_profile():
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    display_name = data.get("display_name")
    email = data.get("email")
    if not user_id:
        ERROR_COUNT.labels(endpoint="/profiles").inc()
        return jsonify(error="user_id required"), 400
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO profiles (user_id, display_name, email)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE
                SET display_name = EXCLUDED.display_name,
                    email = EXCLUDED.email,
                    updated_at = NOW();
        """, (user_id, display_name, email))
        conn.commit()
        cur.close()
        conn.close()
        return jsonify(user_id=user_id, display_name=display_name, email=email), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/profiles").inc()
        return jsonify(error=str(e)), 500


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5006)
