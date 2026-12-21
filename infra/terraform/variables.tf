variable "project" {
  type    = string
  default = "faultline"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "vpc_cidr" {
  type    = string
  default = "10.0.0.0/16"
}

variable "az_count" {
  type    = number
  default = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "Use 2 or 3 availability zones (RDS Multi-AZ and ElastiCache failover need at least 2)."
  }
}

variable "single_nat_gateway" {
  type        = bool
  default     = true
  description = "One NAT gateway for the whole VPC. Set false in production for per-AZ resilience."
}

# ---- data stores ---------------------------------------------------------------------------------
variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "db_multi_az" {
  type    = bool
  default = true
}

variable "db_deletion_protection" {
  type    = bool
  default = true
}

variable "db_skip_final_snapshot" {
  type    = bool
  default = false
}

variable "redis_node_type" {
  type    = string
  default = "cache.t4g.small"
}

variable "redis_num_cache_clusters" {
  type    = number
  default = 2
}

# ---- application ---------------------------------------------------------------------------------
variable "image_tag" {
  type        = string
  default     = "latest"
  description = "Tag of the api and web images in ECR."
}

variable "certificate_arn" {
  type        = string
  default     = ""
  description = "ACM certificate for HTTPS. Empty serves plain HTTP only (dev)."
}

variable "anthropic_secret_arn" {
  type        = string
  default     = ""
  description = "Secret containing ANTHROPIC_API_KEY. Empty runs the agent on its rule-based fallback."
}

variable "otel_endpoint" {
  type    = string
  default = ""
}

variable "api_desired_count" {
  type    = number
  default = 2
}

variable "worker_min_count" {
  type    = number
  default = 1
}

variable "worker_max_count" {
  type    = number
  default = 10
}

variable "worker_backlog_target" {
  type    = number
  default = 50
}

variable "alarm_email" {
  type    = string
  default = ""
}
