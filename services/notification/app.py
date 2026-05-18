"""
Notification Service — simulates sending emails/alerts.
Stores recent notifications in memory so the demo can show them.
"""
import os
import time
import logging
from collections import deque
from flask import Flask, request, jsonify
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

logging.basicConfig(level=logging.INFO, format="%(asctime)s [notification] %(levelname)s: %(message)s")
log = logging.getLogger("notification")

app = Flask(__name__)

REQUEST_COUNT = Counter("notification_requests_total", "Total HTTP requests", ["method", "endpoint", "status"])
REQUEST_LATENCY = Histogram("notification_request_latency_seconds", "Request latency", ["endpoint"])
NOTIFICATIONS_SENT = Counter("notifications_sent_total", "Notifications sent")

INBOX = deque(maxlen=100)  # keep last 100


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
    return jsonify(status="ok", service="notification"), 200


@app.route("/ready")
def ready():
    return jsonify(status="ready"), 200


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


@app.route("/notify", methods=["POST"])
def notify():
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    message = data.get("message")
    if not message:
        return jsonify(error="message required"), 400
    notif = {"user_id": user_id, "message": message, "ts": time.time()}
    INBOX.append(notif)
    NOTIFICATIONS_SENT.inc()
    log.info("Notify user=%s: %s", user_id, message)
    return jsonify(status="sent"), 200


@app.route("/inbox", methods=["GET"])
def inbox():
    return jsonify(notifications=list(INBOX)), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5005)
