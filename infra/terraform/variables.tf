variable "aws_region" {
  description = "AWS region for the short-lived GhostShip demo"
  type        = string
  default     = "ap-south-1"
}

variable "instance_type" {
  description = "EC2 instance type (verify credits/free-tier eligibility before applying)"
  type        = string
  default     = "t3.large"
}

variable "root_volume_size_gb" {
  description = "Persistent gp3 EBS root volume size in GiB"
  type        = number
  default     = 30
}

variable "allowed_ssh_cidr" {
  description = "Owner /32 IP CIDR allowed for SSH; leave empty to disable port 22 (prefer SSM)"
  type        = string
  default     = ""
}

variable "k3s_version" {
  description = "Pinned K3s release matching local k3d development"
  type        = string
  default     = "v1.35.5+k3s1"
}

variable "enable_s3_backups" {
  description = "Optionally create a versioned encrypted S3 bucket for Postgres backups"
  type        = bool
  default     = false
}

variable "ssh_key_name" {
  description = "Optional existing EC2 key pair name"
  type        = string
  default     = ""
}

