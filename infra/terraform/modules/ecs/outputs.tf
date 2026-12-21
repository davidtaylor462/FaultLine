output "alb_dns_name" {
  value = aws_lb.this.dns_name
}

output "alb_arn_suffix" {
  value = aws_lb.this.arn_suffix
}

output "cluster_name" {
  value = aws_ecs_cluster.this.name
}

output "api_ecr_repository_url" {
  value = aws_ecr_repository.api.repository_url
}

output "web_ecr_repository_url" {
  value = aws_ecr_repository.web.repository_url
}

output "migrate_task_definition" {
  value = aws_ecs_task_definition.migrate.family
}
