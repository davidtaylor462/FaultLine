output "alb_dns_name" {
  description = "Public entry point (web UI at /, API under /api, WebSocket under /ws)."
  value       = module.ecs.alb_dns_name
}

output "ecr_api_repository" {
  value = module.ecs.api_ecr_repository_url
}

output "ecr_web_repository" {
  value = module.ecs.web_ecr_repository_url
}

output "rds_address" {
  value = module.rds.address
}

output "db_secret_arn" {
  value = module.rds.master_secret_arn
}

output "event_bus_name" {
  description = "Put webhook events here with source=faultline.webhooks and detail-type=events.batch|incident.opened."
  value       = module.messaging.event_bus_name
}

output "migrate_command" {
  description = "Run database migrations as a one-off Fargate task before deploying a new image."
  value       = "aws ecs run-task --cluster ${module.ecs.cluster_name} --launch-type FARGATE --task-definition ${module.ecs.migrate_task_definition} --network-configuration 'awsvpcConfiguration={subnets=[${join(",", module.vpc.private_subnet_ids)}],securityGroups=[${aws_security_group.app.id}],assignPublicIp=DISABLED}'"
}
