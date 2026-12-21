data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  name = "${var.project}-${var.environment}"
  azs  = slice(data.aws_availability_zones.available.names, 0, var.az_count)
}

module "vpc" {
  source             = "./modules/vpc"
  name               = local.name
  cidr               = var.vpc_cidr
  azs                = local.azs
  region             = var.region
  single_nat_gateway = var.single_nat_gateway
}

# Security groups live here (not in the modules) so the data stores and the ECS services can
# reference each other without a dependency cycle.
resource "aws_security_group" "alb" {
  name_prefix = "${local.name}-alb-"
  description = "Public HTTP/HTTPS to the load balancer"
  vpc_id      = module.vpc.vpc_id
  tags        = { Name = "${local.name}-alb" }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_ingress_rule" "alb_https" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "alb_all" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_security_group" "app" {
  name_prefix = "${local.name}-app-"
  description = "ECS tasks (api, web, worker)"
  vpc_id      = module.vpc.vpc_id
  tags        = { Name = "${local.name}-app" }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "app_api_from_alb" {
  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

resource "aws_vpc_security_group_ingress_rule" "app_web_from_alb" {
  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 3000
  to_port                      = 3000
}

resource "aws_vpc_security_group_egress_rule" "app_all" {
  security_group_id = aws_security_group.app.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

module "rds" {
  source                = "./modules/rds"
  name                  = local.name
  vpc_id                = module.vpc.vpc_id
  subnet_ids            = module.vpc.private_subnet_ids
  app_security_group_id = aws_security_group.app.id
  instance_class        = var.db_instance_class
  multi_az              = var.db_multi_az
  deletion_protection   = var.db_deletion_protection
  skip_final_snapshot   = var.db_skip_final_snapshot
}

module "redis" {
  source                = "./modules/redis"
  name                  = local.name
  vpc_id                = module.vpc.vpc_id
  subnet_ids            = module.vpc.private_subnet_ids
  app_security_group_id = aws_security_group.app.id
  node_type             = var.redis_node_type
  num_cache_clusters    = var.redis_num_cache_clusters
}

module "messaging" {
  source = "./modules/messaging"
  name   = local.name
}

module "ecs" {
  source                = "./modules/ecs"
  name                  = local.name
  region                = var.region
  vpc_id                = module.vpc.vpc_id
  public_subnet_ids     = module.vpc.public_subnet_ids
  private_subnet_ids    = module.vpc.private_subnet_ids
  alb_security_group_id = aws_security_group.alb.id
  app_security_group_id = aws_security_group.app.id
  image_tag             = var.image_tag
  certificate_arn       = var.certificate_arn
  db_host               = module.rds.address
  db_name               = module.rds.db_name
  db_secret_arn         = module.rds.master_secret_arn
  redis_endpoint        = module.redis.primary_endpoint
  queue_names           = module.messaging.queue_names
  queue_arns            = module.messaging.queue_arns
  anthropic_secret_arn  = var.anthropic_secret_arn
  otel_endpoint         = var.otel_endpoint
  api_desired_count     = var.api_desired_count
  worker_min_count      = var.worker_min_count
  worker_max_count      = var.worker_max_count
  worker_backlog_target = var.worker_backlog_target
}

module "observability" {
  source         = "./modules/observability"
  name           = local.name
  alarm_email    = var.alarm_email
  queue_names    = module.messaging.queue_names
  dlq_names      = module.messaging.dlq_names
  rds_identifier = module.rds.identifier
  alb_arn_suffix = module.ecs.alb_arn_suffix
}
