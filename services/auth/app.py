"""
Auth Service — handles user login/register.
Minimal Flask service with Prometheus metrics and PostgreSQL.
"""
import os
import time
import hashlib
import logging
from flask import Flask, request, jsonify
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
import psycopg2
from psycopg2.extras import RealDictCursor

# --- Logging ---
logging.basicConfig(level=logging.INFO, format="%(asctime)s [auth] %(levelname)s: %(message)s")
log = logging.getLogger("auth")

app = Flask(__name__)

# --- Prometheus metrics ---
REQUEST_COUNT = Counter(
    "auth_requests_total", "Total HTTP requests", ["method", "endpoint", "status"]
)
REQUEST_LATENCY = Histogram(
    "auth_request_latency_seconds", "Request latency", ["endpoint"]
)
ERROR_COUNT = Counter("auth_errors_total", "Total errors", ["endpoint"])

# --- DB config ---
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
    """Create users table if it doesn't exist. Retry on startup."""
    for attempt in range(10):
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    username VARCHAR(64) UNIQUE NOT NULL,
                    password_hash VARCHAR(128) NOT NULL,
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
    log.error("Could not initialize DB after retries")


def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


@app.before_request
def start_timer():
    request._start = time.time()


@app.after_request
def record_metrics(response):
    if hasattr(request, "_start"):
        latency = time.time() - request._start
        REQUEST_LATENCY.labels(endpoint=request.path).observe(latency)
    REQUEST_COUNT.labels(
        method=request.method, endpoint=request.path, status=response.status_code
    ).inc()
    return response


@app.route("/health")
def health():
    """Liveness probe — does the service respond?"""
    return jsonify(status="ok", service="auth"), 200


@app.route("/ready")
def ready():
    """Readiness probe — can we reach the DB?"""
    try:
        conn = get_db()
        conn.close()
        return jsonify(status="ready"), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/ready").inc()
        return jsonify(status="not ready", error=str(e)), 503


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    username = data.get("username")
    password = data.get("password")
    if not username or not password:
        ERROR_COUNT.labels(endpoint="/register").inc()
        return jsonify(error="username and password required"), 400
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id",
            (username, hash_pw(password)),
        )
        user_id = cur.fetchone()["id"]
        conn.commit()
        cur.close()
        conn.close()
        log.info("Registered user %s (id=%s)", username, user_id)
        return jsonify(id=user_id, username=username), 201
    except psycopg2.errors.UniqueViolation:
        ERROR_COUNT.labels(endpoint="/register").inc()
        return jsonify(error="user already exists"), 409
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/register").inc()
        log.error("Register failed: %s", e)
        return jsonify(error=str(e)), 500


@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = data.get("username")
    password = data.get("password")
    if not username or not password:
        ERROR_COUNT.labels(endpoint="/login").inc()
        return jsonify(error="username and password required"), 400
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "SELECT id, password_hash FROM users WHERE username = %s", (username,)
        )
        row = cur.fetchone()
        cur.close()
        conn.close()
        if not row or row["password_hash"] != hash_pw(password):
            ERROR_COUNT.labels(endpoint="/login").inc()
            return jsonify(error="invalid credentials"), 401
        # toy token, this is not for production
        token = hashlib.sha256(f"{username}{time.time()}".encode()).hexdigest()
        return jsonify(token=token, user_id=row["id"]), 200
    except Exception as e:
        ERROR_COUNT.labels(endpoint="/login").inc()
        log.error("Login failed: %s", e)
        return jsonify(error=str(e)), 500


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5001)
