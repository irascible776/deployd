output "instance_id" {
  description = "EC2 instance ID (use AWS SSM Session Manager if port 22 is closed)"
  value       = aws_instance.k3s_node.id
}

output "public_ip" {
  description = "Public IPv4 address for wildcard DNS / smoke test"
  value       = aws_instance.k3s_node.public_ip
}

output "backup_bucket_name" {
  description = "Optional S3 backup bucket name (empty if disabled)"
  value       = var.enable_s3_backups ? aws_s3_bucket.backups[0].id : ""
}

