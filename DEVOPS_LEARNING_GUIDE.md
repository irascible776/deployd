# GhostShip | DevOps & Cloud Learning Guide

A practical, zero-fluff roadmap to learn every core infrastructure and DevOps tool used in **GhostShip** (plus the prerequisite Docker & Linux basics), mapped directly to what you'll actually build in each milestone.

> **How to use this guide:** Don't binge 30 hours of video before coding. For each tool, watch the short intro, do the **GhostShip mini-lab** right away, and use the official docs as reference when you get stuck.

---

## Recommended Learning Order

```text
1. Docker (quick refresher)
2. Kubernetes + K3s / k3d
3. Traefik + DNS + TLS (cert-manager / Let's Encrypt)
4. Helm
5. GitHub Actions + GHCR
6. Prometheus + Grafana
7. Terraform + AWS (EC2, VPC, IAM, SG, EBS, S3)
```

---

## 1. Docker & Container Basics *(Prerequisite)*

**What you need to know:** Images vs. containers, writing clean `Dockerfile`s, multi-stage builds, ports, env vars, image tags vs. immutable `@sha256` digests, resource limits (`--cpus`, `--memory`), non-root users.

- **Video (Full Course, ~3 hrs):** [TechWorld with Nana — Docker Tutorial for Beginners](https://www.youtube.com/watch?v=3c-iBn73dDE)
- **Video (Shorter Crash Course):** [TechWorld with Nana — Docker Crash Course for Absolute Beginners](https://www.youtube.com/watch?v=pTFZFxd4hOI)
- **Official Docs:**
  - [Docker Image Pull & Digests](https://docs.docker.com/reference/cli/docker/image/pull/)
  - [Docker Resource Constraints](https://docs.docker.com/engine/containers/resource_constraints/)
  - [Docker Engine Security](https://docs.docker.com/engine/security/)
- **GhostShip Mini-Lab:**
  1. Write a tiny FastAPI or Node HTTP app with `/healthz`, `/readyz`, and `/version`.
  2. Build it with a non-root user and run it locally with memory/CPU limits.
  3. Inspect its image digest (`docker image inspect`).

---

## 2. Kubernetes (K8s), K3s & k3d

**What you need to know:** Pods, Deployments, ReplicaSets, Services (`ClusterIP`), Namespaces, ConfigMaps, Secrets, Ingress, readiness/liveness/startup probes, rolling updates (`maxUnavailable`, `maxSurge`), ResourceQuotas/LimitRanges, RBAC, HPA, and basic `kubectl` debugging (`describe`, `logs`, `get events`).

- **Video (Core Full Course, ~4 hrs):** [TechWorld with Nana — Kubernetes Tutorial for Beginners](https://www.youtube.com/watch?v=X48VuDVv0do)
- **Videos (K3s / k3d Local Setup — search titles on YouTube):**
  - *"K3D Kubernetes Tutorial: Local Clusters in Seconds"* — Mischa van den Burg
  - *"Learn to Set Up a Kubernetes Cluster with K3s & K3d!"* — DevOps Toolbox (Omer XX)
  - *"K3d - How to run Kubernetes cluster locally using Rancher K3s"* — Viktor Farcic
- **Video (KodeKloud Crash Course — search on [KodeKloud YouTube](https://www.youtube.com/@KodeKloud)):**
  - *"Kubernetes Crash Course: Learn the Basics and Build a Microservice Application"*
- **Official Docs:**
  - [Kubernetes Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
  - [Liveness, Readiness & Startup Probes](https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/)
  - [Horizontal Pod Autoscaler (HPA)](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/)
  - [Kubernetes Multi-Tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/)
  - [K3s Requirements](https://docs.k3s.io/installation/requirements)
  - [K3s Networking & Traefik](https://docs.k3s.io/networking/networking-services)
- **Hands-on Practice:** [SadServers](https://sadservers.com) (browser-based broken Linux/SRE debugging scenarios — great for interview prep).
- **GhostShip Mini-Lab (matches M0–M1):**
  1. Spin up a local cluster: `k3d cluster create ghostship`.
  2. Deploy your demo image into a `gs-demo` namespace with a `Deployment`, `Service`, and readiness probe.
  3. Roll out `v2` (healthy), then `v3` (broken `/readyz`), watch K8s protect `v2`, and inspect `kubectl describe` + `kubectl get events`.

---

## 3. Traefik, DNS & TLS (cert-manager + Let's Encrypt)

**What you need to know:**
- **DNS:** A/AAAA/CNAME records, wildcard DNS (`*.apps.example.com`), how a browser resolves a hostname to an IP.
- **Traefik (Ingress Controller):** Reverse proxy routing HTTP requests by `Host` header to the right Kubernetes `Service`.
- **TLS / HTTPS:** What a TLS handshake does, certificates & CAs, HTTP-01 vs. DNS-01 challenges (DNS-01 is required for **wildcard** certificates).
- **cert-manager + Let's Encrypt:** Automating certificate issuance and renewal inside Kubernetes via `ClusterIssuer` and `Certificate`.

- **Video (Traefik + cert-manager + Let's Encrypt + Cloudflare Wildcard Certs):** [Techno Tim — Wildcard Certificates with Traefik + cert-manager + Let's Encrypt in Kubernetes](https://www.youtube.com/watch?v=CbkEWcUZ7zM)
  - Companion written guide: [Techno Tim Blog Post](https://technotim.live/posts/kube-traefik-cert-manager-le/)
- **Video (Search on YouTube):** *"Simple HTTPs for Kubernetes // Traefik + Cert-Manager"* — Christian Lempa
- **Official Docs / Concept Guides:**
  - [K3s Networking Services (Traefik)](https://docs.k3s.io/networking/networking-services)
  - Check ByteByteGo's written explainers on DNS, HTTPS, and the TLS handshake (great for interviews).
- **GhostShip Mini-Lab (matches M1 locally, M7 on cloud):**
  1. Locally in `k3d`, expose two demo apps via `Ingress` hostnames (`v1.localtest.me` and `v2.localtest.me` or `curl -H "Host: app1.local" ...`).
  2. Confirm Traefik forwards traffic only to Ready Pods.
  3. Later on cloud (if using a domain), configure Cloudflare DNS-01 + cert-manager for wildcard HTTPS.

---

## 4. Helm

**What you need to know:** Why raw YAML gets messy across environments, what **charts**, **templates**, **values.yaml**, **releases**, and **repositories** are, and commands: `helm repo add`, `helm upgrade --install`, `helm list`, `helm rollback`, `helm uninstall`.

- **Video (Core Explained):** [TechWorld with Nana — What is Helm in Kubernetes? Helm and Helm Charts Explained](https://www.youtube.com/watch?v=-YkUjqhnsVM)
- **Video (Search on [KodeKloud YouTube](https://www.youtube.com/@KodeKloud)):** *"What is Helm? | Helm Concepts Explained"*
- **Note:** In GhostShip, Helm installs the **platform stack** (GhostShip API/worker + Prometheus/Grafana), while GhostShip's Python worker uses the K8s API directly for dynamic user apps.
- **GhostShip Mini-Lab (matches M6–M7):**
  1. Inspect an existing chart (`prometheus-community/kube-prometheus-stack` values) with `helm template`.
  2. Package GhostShip's API + worker + ConfigMap + Service + Ingress into a small `infra/helm/ghostship/` chart with `values.yaml`.

---

## 5. GitHub Actions & GHCR

**What you need to know:** Workflows, triggers (`push`, `pull_request`, `workflow_run`), jobs, steps, runners, secrets, permissions (`packages: write`), Docker Buildx push to **GHCR**, capturing the exact pushed image **digest** (`@sha256:...`), HMAC webhook verification (`X-Hub-Signature-256`), and **never** running untrusted fork PRs with privileged tokens (`pull_request_target` trap).

- **Video (Fast & Practical — CI/CD + Docker):** [TechWorld with Nana — GitHub Actions Tutorial (Basic Concepts & CI/CD with Docker)](https://www.youtube.com/watch?v=R8_veQiYBjI)
- **Video (Deep Full Course):** [freeCodeCamp (Andrew Brown / ExamPro) — GitHub Actions Certification Full Course](https://www.youtube.com/watch?v=Tz7FsunBbfQ)
- **Official Docs:**
  - [GitHub Webhook Signature Validation](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
  - [GitHub Container Registry (GHCR)](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
  - [GitHub Actions Events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
  - [GitHub Actions Security](https://docs.github.com/en/actions/reference/security/secure-use)
- **GhostShip Mini-Lab (matches M3):**
  1. Write `.github/workflows/ghostship.yml` to run `pytest`, build Docker image, push to `ghcr.io/<you>/<demo-app>`, and output its `@sha256` digest.
  2. Send a signed callback payload (or test HMAC signature verification locally with `curl`/Pytest).

---

## 6. Prometheus & Grafana

**What you need to know:**
- **Prometheus:** Pull/scrape model, counters vs. gauges vs. histograms, **PromQL** basics (`up`, `rate()`, `sum by`, `histogram_quantile()` for P95 latency), label cardinality (never put commit SHA or request IDs in metric labels!), scraping `kube-state-metrics`, cAdvisor, Traefik, and your own FastAPI/worker `/metrics`.
- **Grafana:** Connecting Prometheus data source, building panels for **CPU/RAM, RPS, 5xx error rate, P95 latency, Pod restarts, queue depth, deploy duration, and wake-up time**.

- **Video (Architecture & Concepts):** [TechWorld with Nana — How Prometheus Monitoring Works (Architecture Explained)](https://www.youtube.com/watch?v=QoDqxm7ybLc)
- **Video (Hands-on on Kubernetes with Helm):** [TechWorld with Nana — Setup Prometheus Monitoring on Kubernetes using Helm & Prometheus Operator](https://www.youtube.com/watch?v=mLPg49b33sA)
- **Bonus Search Terms on YouTube:** *"Prometheus and Grafana Full Tutorial for Beginners"* / *"Prometheus Crash Course Docker Compose"*
- **GhostShip Mini-Lab (matches M6):**
  1. Expose `/metrics` from FastAPI and the worker (using `prometheus-client`) with `ghostship_jobs_queued`, `ghostship_deploy_duration_seconds`, and `ghostship_rollbacks_total`.
  2. Install Prometheus + Grafana in the `observability` namespace on `k3d` (watch RAM limits!).
  3. Build 1 dashboard with 6 panels: app CPU, app RAM, RPS, HTTP 5xx, deploy duration, and queue depth.

---

## 7. Terraform & AWS

**What you need to know:**
- **Terraform (IaC):** Providers, resources, variables, outputs, `terraform.tfstate`, remote state (e.g., S3 later), `init` → `plan` → `apply` → `destroy`, avoiding hardcoded secrets and drift.
- **AWS Core:** **VPC**, subnet, route table, Internet Gateway, **Security Groups** (only allow 80/443 + restricted SSH/SSM — never expose `5432` or `6443`!), **EC2**, **EBS** persistent volumes, **IAM** roles/least privilege, optional **S3** (remote state / backups) and **CloudWatch**. Always verify credits/pricing before `terraform apply`!

- **Video (Quick Terraform Intro, ~15 min):** [TechWorld with Nana — Terraform Explained in 15 mins](https://www.youtube.com/watch?v=l5k1ai_GBDE)
- **Video (Full Terraform + AWS Course):** [freeCodeCamp (Sanjeev Thiyagarajan) — Terraform Course: Automate Your AWS Cloud Infrastructure](https://www.youtube.com/watch?v=7xngnjfIlN4)
- **Video (Full AWS Foundations Course):** [freeCodeCamp (Andrew Brown / ExamPro) — AWS Certified Cloud Practitioner (CLF-C02)](https://www.youtube.com/watch?v=7HKot-brXFE)
- **Video (Search on [KodeKloud YouTube](https://www.youtube.com/@KodeKloud)):** *"Terraform Tutorial for Beginners + Labs"*
- **Official Links:**
  - [AWS Free Tier](https://aws.amazon.com/free/) *(always double-check current credit/instance eligibility before launching!)*
- **GhostShip Mini-Lab (matches M7 — run only when budget/credits confirmed):**
  1. Write Terraform files for VPC + subnet + IGW + SG + IAM role + EC2 + EBS + `cloud-init` (K3s bootstrap).
  2. Run `terraform plan` and review every resource **without** applying until ready.
  3. When authorized, `apply`, smoke-test GhostShip, record evidence, and run `terraform destroy` — then double-check AWS Console for stray EBS volumes/Elastic IPs/snapshots.

---

## Optional Follow-Up Topics (If You Expand GhostShip Later)

- **ArgoCD / GitOps:** Look up *"ArgoCD Tutorial for Beginners"* on TechWorld with Nana / KodeKloud — understand declarative Git sync and why two controllers shouldn't fight over the same `Deployment`.
- **CloudWatch & S3:** Focus on S3 bucket policies/versioning (for Terraform state or DB backups) and basic EC2 host metrics/alarms in CloudWatch.
- **OCI (Oracle Cloud Infrastructure):** Map AWS concepts 1:1 — EC2 ↔ Compute, VPC ↔ VCN, S3 ↔ Object Storage, Security Groups ↔ Security Lists/NSGs.

