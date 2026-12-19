# M7 — AWS, Terraform & Helm (Conditional Cloud Demo)

> [!CAUTION]
> **Cost & Authorization Rule:** You can write and `terraform plan` everything for free. **Never run `terraform apply` or create paid/credit-consuming AWS resources until you verify your AWS account, remaining credits, region, instance eligibility, and explicitly approve it.**

## Goal
Reproduce your working local GhostShip platform on a **single AWS EC2 Linux VM** using **Terraform**, `cloud-init`/Bash bootstrap, **Helm**, and optional wildcard DNS/TLS — then verify smoke tests and clean `terraform destroy` teardown.

## Concepts You'll Learn
- Terraform IaC (`init`, `plan`, `apply`, `destroy`, variables, outputs, state)
- AWS networking: VPC, subnet, route table, IGW, Security Groups (keep `5432` & `6443` private!)
- IAM roles (least privilege), EBS persistent storage, `cloud-init` bootstrapping
- Helm chart packaging (`values.yaml`, templates, `helm upgrade --install`)
- Optional: S3 remote Terraform state & Postgres backups, CloudWatch basic host alarms

## Suggested Files
```text
infra/terraform/
  providers.tf
  variables.tf                  # region, instance_type, disk_size, allowed_ssh_cidr, domain
  network.tf                    # VPC, subnet, IGW, route table, Security Group
  compute.tf                    # EC2, EBS volume, IAM role/instance profile
  cloud_init.yaml.tftpl         # Install pinned K3s + basic hardening
  outputs.tf                    # public_ip, ssh command hints (no secrets!)
  terraform.tfvars.example      # Safe placeholders only
infra/helm/ghostship/
  Chart.yaml
  values.yaml
  templates/                    # API, worker, Postgres, Services, Ingress, RBAC
```

## Step-by-Step Checklist

### 1. Package GhostShip as a Helm chart (`infra/helm/ghostship/`)
- Parameterize image tags/digests, replica counts, resource requests/limits, Ingress hostname, and secret references.
- Verify first on local `k3d` with `helm template` and `helm upgrade --install`!

### 2. Write Terraform templates (free — no cloud cost yet)
- **Network:** VPC, public subnet, Internet Gateway, route table.
- **Security Group:**
  - Allow inbound `80` / `443` (HTTP/HTTPS via Traefik).
  - Allow SSH `22` **only** from your IP CIDR (or prefer AWS SSM Session Manager with no port 22!).
  - Do **NOT** expose `5432` (Postgres) or `6443` (K8s API) publicly.
- **Compute:** Ubuntu LTS EC2 (target ~`4 vCPU / 8 GB RAM` if credits allow; measure actual minimum), persistent EBS volume, `cloud-init` installing version-pinned K3s.
- **IAM:** minimal instance role (e.g., S3 backup bucket access *only* if enabled).
- Keep `.tfstate` and `*.tfvars` out of Git!

### 3. Optional DNS + TLS
- If you own a domain on Cloudflare: point `*.apps.<domain>` to EC2 IP and install **cert-manager** + Let's Encrypt DNS-01 `ClusterIssuer` (scoped DNS API token in a K8s Secret).
- If you don't want to buy a domain: use `cloudflared` tunnel or `nip.io`/Host-header smoke test for the demo.

### 4. Review plan → apply (only after checking credits/approval)
```bash
cd infra/terraform
terraform init
terraform plan -out=tfplan
# Review EVERY resource and estimated hourly cost before applying!
```
After `apply`:
1. Confirm K3s is Ready over SSH/SSM.
2. Install GhostShip + monitoring via Helm.
3. Run the core demo: register repo → push/deploy → URL → broken release rollback → check Grafana.
4. Save screenshots/logs/raw benchmark outputs into `docs/benchmarks/`.

### 5. Clean teardown & leftover check
```bash
terraform destroy
```
Verify manually in AWS Console that **zero** stray resources remain: EC2 instances, EBS volumes, snapshots, Elastic IPs, load balancers, or unused buckets.

## Acceptance Gate
- [ ] Helm chart installs cleanly on local `k3d` via `helm upgrade --install`.
- [ ] `terraform validate` and `terraform plan` succeed with no hardcoded credentials.
- [ ] Cloud smoke test passed on EC2 (if budget/account approved) — otherwise explicitly marked *"templates ready, cloud test pending"*.
- [ ] Clean teardown verified with zero surprise billing resources left behind.

