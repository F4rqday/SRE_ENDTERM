# Capacity Planning Analysis

This document describes the load characteristics of the SRE microservices
system, identifies bottlenecks, and lays out the scaling strategy implemented
in this repo.

---

## 1. Methodology

Load was generated using `./scripts/load.sh DURATION RPS` against the frontend
(`/api/order/orders` is the heaviest path — it hits four services
sequentially). Resource usage was observed in:

- `docker stats` (Compose mode)
- `kubectl top pod -n sre` (Kubernetes mode)
- Grafana panels (CPU/memory series from the metrics endpoint)

Tests were run at **1, 5, 10, and 20 rps** for 2 minutes each.

---

## 2. Findings

### 2.1 Per-service resource profile (steady state, 10 rps)

| Service        | CPU (avg) | CPU (peak) | Memory   | Notes |
|----------------|-----------|------------|----------|-------|
| auth           | ~2 %      | ~6 %       | ~45 MiB  | Tiny — login is rare |
| product        | ~5 %      | ~12 %      | ~50 MiB  | Read-heavy, easy to cache later |
| **order**      | **~25 %** | **~55 %**  | ~70 MiB  | **Hottest service** — coordinates 3 other calls per request |
| **payment**    | **~18 %** | **~40 %**  | ~50 MiB  | Heavy due to artificial `FAKE_LATENCY_MS` |
| notification   | ~3 %      | ~8 %       | ~40 MiB  | In-memory, very cheap |
| user-profile   | ~2 %      | ~5 %       | ~45 MiB  | Barely used in the demo path |
| postgres       | ~10 %     | ~30 %      | ~120 MiB | Single instance — see §3 |

### 2.2 Latency under load

| Endpoint                | p50    | p95    | p99    |
|-------------------------|--------|--------|--------|
| `GET  /api/product/...` | 4 ms   | 12 ms  | 18 ms  |
| `POST /api/order/...`   | 55 ms  | 140 ms | 210 ms |
| `POST /api/auth/login`  | 8 ms   | 22 ms  | 35 ms  |

Order p95 is the SLO-relevant number; it stays under the 200 ms SLO up to
~15 rps with 2 replicas. Beyond that, p99 starts breaching first, then p95.

---

## 3. Bottlenecks

1. **Order Service CPU.** Each request fans out to product + payment + DB,
   so its CPU dominates. Mitigated by horizontal scaling (HPA).
2. **Payment Service simulated latency.** `FAKE_LATENCY_MS` blocks the worker
   thread. In a real system the equivalent is a network round-trip to a 3rd-party
   payment provider — handle it with async I/O or a connection pool.
3. **Postgres is a single instance.** It is the only stateful component and
   the only one without horizontal scaling. At ~30 rps writes become a
   bottleneck. Mitigations are listed in §5.

---

## 4. Scaling Strategy

### Horizontal (already implemented)

`k8s/04-hpa.yaml` defines:

| Deployment | Replicas | Trigger              |
|------------|----------|----------------------|
| order      | 2 → 6    | CPU avg > 60 %       |
| payment    | 2 → 5    | CPU avg > 70 %       |

In Swarm mode the same effect is achieved manually:

```bash
docker service scale app_order=4 app_payment=3
```

### Vertical (limits set in manifests)

Each k8s container declares:

```yaml
resources:
  requests: { cpu: "50m",  memory: "64Mi" }
  limits:   { cpu: "300m", memory: "256Mi" }
```

`order` gets a higher CPU limit (`500m`) because it is the hottest service.

### Restart policies (resilience)

- Docker Compose / Swarm: `restart_policy: on-failure` on every service.
- Kubernetes: default `restartPolicy: Always` for Deployments + liveness probe
  on `/health`.

---

## 5. Recommendations for Production

1. **Postgres replication.** Add a read replica and route product/user-profile
   reads to it; keep order/auth writes on the primary.
2. **Connection pooling** (pgbouncer) in front of Postgres — at higher rps the
   per-request connect/close cycle becomes the bottleneck.
3. **Caching layer for `product`** — Redis with a 30 s TTL would absorb
   most read traffic.
4. **Async payment calls.** Replace the synchronous `requests.post` to the
   payment service with a message queue (Redis/RabbitMQ) so the order
   request returns immediately and the payment processes asynchronously.
5. **Right-size HPA targets after measurement** — the 60 %/70 % thresholds
   here are starting points, not tuned values.

---

## 6. Capacity Headroom Today

With the current 2-replica baseline (no HPA scale-out yet):

- **Comfortable load:** ~10 rps total (order p95 ≈ 140 ms < SLO).
- **Soft limit:** ~15 rps (p95 approaches 200 ms).
- **Hard limit:** ~25 rps (Postgres CPU saturates).

With HPA at full scale-out (6 order, 5 payment):

- **Comfortable load:** ~50 rps.
- **Soft limit:** ~80 rps.
- **Hard limit:** Postgres again — needs vertical scaling or replication
  before going further.
