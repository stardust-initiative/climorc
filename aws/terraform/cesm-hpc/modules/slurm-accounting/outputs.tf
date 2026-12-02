output "uri" {
  description = "host:port for ParallelCluster Scheduling/SlurmSettings/Database/Uri."
  value       = "${aws_db_instance.db.address}:3306"
}

output "username" {
  value = var.db_username
}

output "password_secret_arn" {
  description = "Secret ARN for Database/PasswordSecretArn."
  value       = aws_secretsmanager_secret.db.arn
}

output "endpoint" {
  value = aws_db_instance.db.endpoint
}
