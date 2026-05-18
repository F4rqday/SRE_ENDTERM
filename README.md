# SRE End-Term Project — Distributed Microservices System

End-to-end implementation of Site Reliability Engineering practices on a multi-orchestrated
microservices system. Covers containerization, Docker Swarm + Kubernetes, Terraform,
Ansible, Prometheus/Grafana, incident response, and capacity planning.

---

## 1. Architecture

```
                          ┌────────────────────┐
       User ─────────────►│ Frontend (Nginx)   │  :8080
                          └────────┬───────────┘
                                   │ /api/*  (reverse proxy)
        ┌──────────┬──────────┬────┴────┬──────────────┬──────────────────┐
        ▼          ▼          ▼         ▼              ▼                  ▼
     Auth      Product     Order     Payment    Notification        User-Profile
     :5001      :5002      :5003     :5004         :5005               :5006
        │          │          │         ▲              ▲                  │
        │          │          └─────────┘              │                  │
        │          │          └──────────────────── notifies              │
        ▼          ▼          ▼                                            ▼
                  ┌───────────────────────────────────┐
                  │      PostgreSQL  :5432            │
                  └───────────────────────────────────┘

   Observability:  Prometheus :9090  →  Grafana :3000
   Infrastructure: Terraform → Docker network + volume
   Configuration:  Ansible → Docker install + stack deploy
   Orchestration:  Docker Compose / Docker Swarm  AND  Kubernetes
```

### Microservices (6)

| Service        | Port | Role                                    | Stores                |
|----------------|------|-----------------------------------------|-----------------------|
| auth           | 5001 | Register/login                          | `users` table         |
| product        | 5002 | Catalog (list/get/create)               | `products` table      |
| order          | 5003 | Place order — calls product+payment     | `orders` table        |
| payment        | 5004 | Simulated payment processor             | (stateless)           |
| notification   | 5005 | In-memory inbox of alerts               | (stateless)           |
| user-profile   | 5006 | User profile data                       | `profiles` table      |
| frontend       | 80   | Nginx static page + API gateway         | —                     |

Every Python service exposes:
- `GET /health`  — liveness (always 200 if process is up)
- `GET /ready`   — readiness (200 only if DB is reachable)
- `GET /metrics` — Prometheus metrics

---

## 2. Quick Start (Docker Compose)

```bash
# 1. Bring everything up (builds 6 images, ~2 minutes the first time)
docker compose up -d --build

# 2. Open the UI
xdg-open http://localhost:8080      # or just open it in a browser

# 3. Monitoring
xdg-open http://localhost:9090      # Prometheus
xdg-open http://localhost:3000      # Grafana — admin / admin
                                    # → Dashboards → "SRE SLI/SLO Dashboard"

# 4. Generate some traffic
./scripts/load.sh 120 5             # 2 min at ~5 rps
```

---

## 3. Docker Swarm

```bash
docker swarm init
docker build -t sre/auth:latest        services/auth
docker build -t sre/product:latest     services/product
docker build -t sre/order:latest       services/order
docker build -t sre/payment:latest     services/payment
docker build -t sre/notification:latest services/notification
docker build -t sre/user-profile:latest services/user-profile
docker build -t sre/frontend:latest    services/frontend

docker stack deploy -c docker-compose.yml app
docker stack services app
```

The `deploy.replicas` and `deploy.restart_policy` blocks in `docker-compose.yml`
take effect in Swarm mode.

---

## 4. Kubernetes

Tested on **Minikube** / **kind** / **Docker Desktop K8s**.

```bash
# Make local images visible to the cluster (minikube example)
eval $(minikube docker-env)
docker build -t sre/auth:latest         services/auth
docker build -t sre/product:latest      services/product
docker build -t sre/order:latest        services/order
docker build -t sre/payment:latest      services/payment
docker build -t sre/notification:latest services/notification
docker build -t sre/user-profile:latest services/user-profile
docker build -t sre/frontend:latest     services/frontend

# Deploy
kubectl apply -f k8s/

# Open services
minikube service -n sre frontend       # http://<minikube-ip>:30080
minikube service -n sre prometheus     # :30090
minikube service -n sre grafana        # :30030
```

HPA (autoscaler) demo:

```bash
kubectl get hpa -n sre -w
# Run ./scripts/load.sh 300 20 in another terminal — order pods scale 2 → up to 6
```

---

## 5. Terraform — Infrastructure as Code

```bash
cd terraform
terraform init
terraform apply -auto-approve
```

Creates the Docker network and Postgres volume used by the compose stack.
See `terraform/README.md` for swapping the provider for AWS/GCP.

---

## 6. Ansible — Configuration Management

```bash
cd ansible
ansible-playbook -i inventory.ini setup.yml
```

The playbook installs Docker on the target host(s) and deploys the stack with
`docker compose up`. Edit `inventory.ini` to add remote VM IPs.

---

## 7. SLIs & SLOs

| SLI                          | SLO              | Where measured              |
|------------------------------|------------------|-----------------------------|
| Availability (`up`)          | ≥ 99 %           | Prometheus `up` series      |
| Latency (p95)                | ≤ 200 ms         | `*_request_latency_seconds` |
| Error rate (5xx)             | ≤ 1 %            | `*_requests_total{status=~"5.."}` |
| Order success rate           | ≥ 99 %           | `orders_created_total` / attempts |

Alert rules in `monitoring/prometheus/alerts.yml`:
- **ServiceDown** — any target with `up == 0` for 30 s
- **HighErrorRate** — 5xx rate > 0.05/s for 1 min
- **HighOrderLatencyP95** — order p95 latency > 200 ms for 1 min

---

## 8. Incident Simulation (Assignment 4)

The **Order Service** has a `BREAK_DB` env var. Flipping it to `true` makes the
service point its DB connection at a non-existent host, so every order attempt
fails — the same shape as a real production misconfiguration.

```bash
# Trigger:
./scripts/incident-trigger.sh
#   Wait ~30s, refresh Prometheus → /alerts → ServiceDown / HighErrorRate fires.
#   Try placing an order on the frontend → 500 error.

# Recover:
./scripts/incident-fix.sh
#   BREAK_DB=false, redeploy. Within ~1 min metrics normalize.
```

A full **postmortem template** is in `docs/postmortem.md`.

---

## 9. Capacity Planning (Assignment 6)

- Resource `requests`/`limits` are set on every k8s Deployment.
- HPAs scale `order` (2→6 pods @ 60 % CPU) and `payment` (2→5 @ 70 % CPU).
- `./scripts/load.sh 300 20` produces ~20 rps for 5 minutes — enough to see
  HPA kick in on a small cluster.

Bottleneck analysis is in `docs/capacity-planning.md`.

---

## 10. Repo Layout

```
sre-project/
├── services/                ← 6 microservices + frontend
│   ├── auth/                ← Flask, Postgres
│   ├── product/             ← Flask, Postgres
│   ├── order/               ← Flask, Postgres (incident toggle)
│   ├── payment/             ← Flask, stateless
│   ├── notification/        ← Flask, stateless (in-memory inbox)
│   ├── user-profile/        ← Flask, Postgres
│   └── frontend/            ← Nginx + tiny HTML SPA
├── monitoring/
│   ├── prometheus/          ← scrape config + alert rules
│   └── grafana/             ← auto-provisioned datasource + dashboard
├── k8s/                     ← Kubernetes manifests + HPA
├── terraform/               ← IaC (docker provider for local demo)
├── ansible/                 ← Playbook: install docker, deploy stack
├── scripts/                 ← load test, incident trigger / fix
├── docs/                    ← postmortem, capacity planning, screenshots
└── docker-compose.yml       ← Compose + Swarm
```

---

## 11. Mapping to Assignment Criteria

| Assignment           | Deliverable in this repo                                |
|----------------------|----------------------------------------------------------|
| A1 — Env setup       | `docker-compose.yml`, Dockerfiles in `services/*`        |
| A2 — SLI/SLO         | This README §7, `monitoring/prometheus/alerts.yml`       |
| A3 — Monitoring      | `monitoring/prometheus/*`, `monitoring/grafana/*`        |
| Midterm — services   | `services/*` (6 working microservices)                   |
| A4 — Incident        | `scripts/incident-{trigger,fix}.sh`, `docs/postmortem.md`|
| A5 — Terraform       | `terraform/main.tf`                                      |
| A6 — Automation      | `ansible/setup.yml`, `k8s/04-hpa.yaml`, restart policies |
