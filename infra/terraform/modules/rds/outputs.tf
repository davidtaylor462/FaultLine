output "address" {
  value = aws_db_instance.this.address
}

output "identifier" {
  value = aws_db_instance.this.identifier
}

output "db_name" {
  value = aws_db_instance.this.db_name
}

output "master_secret_arn" {
  description = "Secrets Manager secret (JSON with username/password) managed and rotated by RDS."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
}
