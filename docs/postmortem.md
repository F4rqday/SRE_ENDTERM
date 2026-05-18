# Postmortem — Order Service Outage

**Incident ID:** INC-2025-001
**Date:** 2025-11-18
**Duration:** ~6 minutes (detection to recovery)
**Severity:** SEV-2 (partial degradation — checkout unavailable, other services healthy)
**Author:** SRE Team

---

## 1. Summary

The Order Service became unable to write to the database after a configuration
change pointed it at a non-existent Postgres host. Order creation returned HTTP
500 for the entire duration of the incident, while all other services
(`auth`, `product`, `payment`, `notification`, `user-profile`) continued to
serve requests normally.

The incident was detected by Prometheus alerts (`ServiceDown` for the `order`
target and `HighErrorRate` on order endpoints) approximately 30 seconds after
onset, and resolved by redeploying the service with the correct DB hostname.

---

## 2. Impact

| Metric                          | Value                          |
|---------------------------------|--------------------------------|
| User-facing impact              | Checkout / order creation broken |
| Services affected               | `order` only                     |
| Other services                  | Healthy (verified via `/health`) |
| Failed order attempts           | ~25 (during the 6 min window)    |
| SLO error budget consumed       | ~0.4 % of monthly budget         |

---

## 3. Timeline (UTC)

| Time      | Event                                                                   |
|-----------|-------------------------------------------------------------------------|
| T+00:00   | `BREAK_DB=true` deployment rolls out. Order service starts up but its `/ready` endpoint returns 503. |
| T+00:30   | Prometheus fires **`ServiceDown`** alert for `order` (target scrape failing because DB connection times out inside the readiness probe). |
| T+00:45   | First end-user reports order failure on the frontend (500 response). |
| T+01:10   | On-call engineer opens Grafana dashboard, sees `order` request rate normal but 5xx rate spiked to 100 %. |
| T+01:40   | Engineer inspects logs: `docker logs sre-project-order-1` → `psycopg2.OperationalError: could not translate host name "nonexistent-db"`. |
| T+02:30   | Root cause identified: env var `DB_HOST` was set incorrectly in the last deployment. |
| T+03:30   | Fix prepared (`BREAK_DB=false`). |
| T+04:00   | `./scripts/incident-fix.sh` runs — order container restarted with correct env. |
| T+05:00   | `/ready` returns 200; first successful order placed. |
| T+06:00   | Error rate back to 0; Prometheus alert clears. |

---

## 4. Root Cause

The Order Service reads its database host from the `DB_HOST` environment
variable. A misconfiguration in the deployment manifest (`BREAK_DB=true` flag)
overrode the value to `nonexistent-db`, which has no DNS resolution inside the
Docker network. Every `psycopg2.connect()` call therefore failed.

Because the application catches the exception and returns HTTP 500 (instead of
crashing the process), Docker's restart policy did **not** trigger — the
container looked "running" but was non-functional. Without monitoring, the
incident would have gone unnoticed until users complained.

---

## 5. Detection

| Signal                              | Time-to-fire | Effective? |
|-------------------------------------|--------------|------------|
| Prometheus `up == 0` alert          | 30 s         | ✅ Primary signal |
| `HighErrorRate` alert (5xx > 0.05/s)| ~60 s        | ✅ Confirmed scope |
| User report                          | 45 s         | ⚠ Slower than monitoring |
| Container health check               | Never        | ❌ Liveness probe was on `/health`, not `/ready` |

---

## 6. Resolution

The incident was resolved by redeploying the order service with the correct
`BREAK_DB=false` value:

```bash
BREAK_DB=false docker compose up -d --no-deps order
```

This re-creates the container with `DB_HOST=postgres` (the correct internal
DNS name). The application picked up the change immediately, `/ready` returned
200 after roughly 5 seconds, and the alert cleared on the next Prometheus
evaluation interval.

---

## 7. What Went Well

1. **Monitoring caught it before customers did** — 30 s detection vs 45 s for
   the first user report.
2. **Blast radius was contained** — only the order service was affected;
   `auth`, `product`, etc. continued serving traffic normally because each
   service has its own DB connection logic.
3. **Recovery was fast** — the system is fully scripted, so the fix was a
   single command.

## 8. What Went Wrong

1. **Liveness vs readiness confusion** — the liveness probe used `/health`
   (which doesn't check the DB), so the orchestrator never tried to restart
   the unhealthy container. A failing readiness probe alone doesn't trigger
   restarts.
2. **Misconfigured env var slipped into deploy** — there is no validation that
   `DB_HOST` resolves before the deployment is marked successful.
3. **No dashboard panel for "service ready"** — current dashboard only shows
   `up`, which was technically true.

---

## 9. Action Items

| # | Action                                                              | Owner   | Priority |
|---|---------------------------------------------------------------------|---------|----------|
| 1 | Add a readiness panel to the Grafana SLO dashboard                  | SRE     | P1       |
| 2 | Configure k8s liveness probe to also depend on `/ready`             | SRE     | P1       |
| 3 | Add a pre-deploy check that resolves all configured hostnames       | DevOps  | P2       |
| 4 | Document the `BREAK_DB` flag clearly so it can't end up in prod     | SRE     | P3       |
| 5 | Add an integration test that creates an order in CI                 | Dev     | P2       |

---

## 10. Lessons Learned

- **Liveness ≠ readiness.** A service that responds but can't do work is
  invisible to a basic liveness probe. Always have a readiness signal that
  actually exercises downstream dependencies.
- **Config errors are the most common production incidents.** Validation
  upstream (in CI, in pre-deploy hooks) is cheaper than incident response.
- **Per-service DB connections limited the blast radius.** Worth keeping —
  do not introduce a shared DB-access library that fails everything at once.
