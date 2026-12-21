variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "public_subnet_ids" {
  type = list(string)
}

variable "private_subnet_ids" {
  type = list(string)
}

variable "alb_security_group_id" {
  type = string
}

variable "app_security_group_id" {
  type = string
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "certificate_arn" {
  type        = string
  default     = ""
  description = "ACM certificate. When set, HTTPS is served on 443 and HTTP redirects to it."
}

variable "db_host" {
  type = string
}

variable "db_name" {
  type = string
}

variable "db_secret_arn" {
  type        = string
  description = "Secrets Manager secret holding the DB username/password JSON."
}

variable "redis_endpoint" {
  type = string
}

variable "queue_names" {
  type        = map(string)
  description = "SQS queue names keyed by logical name (events, agent)."
}

variable "queue_arns" {
  type = map(string)
}

variable "anthropic_secret_arn" {
  type        = string
  default     = ""
  description = "Optional secret holding ANTHROPIC_API_KEY. Without it the agent uses the rule-based fallback."
}

variable "otel_endpoint" {
  type        = string
  default     = ""
  description = "Optional OTLP/HTTP traces endpoint."
}

variable "api_desired_count" {
  type    = number
  default = 2
}

variable "api_max_count" {
  type    = number
  default = 8
}

variable "web_desired_count" {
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
  type        = number
  default     = 50
  description = "Target SQS messages waiting per running worker task."
}

variable "log_retention_days" {
  type    = number
  default = 30
}
