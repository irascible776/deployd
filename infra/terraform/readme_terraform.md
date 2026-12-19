# terraform

Reproducible AWS EC2 single-node K3s infrastructure templates (M7). **Templates only — do NOT run `terraform apply` without checking AWS account credits/region and explicit owner approval.**

- **Start reading:** [variables.tf](variables.tf), [network.tf](network.tf), [compute.tf](compute.tf), then [cloud_init.yaml.tftpl](cloud_init.yaml.tftpl).
- **Depends on:** Terraform >= 1.6 and AWS credentials (only when authorized to plan/apply).
- **Security:** Keeps PostgreSQL (`5432`) and Kubernetes API (`6443`) closed to the public internet; SSH (`22`) restricted to `allowed_ssh_cidr` (empty by default).

