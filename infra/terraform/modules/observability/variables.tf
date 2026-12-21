variable "name" {
  type = string
}

variable "alarm_email" {
  type        = string
  default     = ""
  description = "Optional address subscribed to the alarm topic (must confirm the subscription)."
}

variable "queue_names" {
  type        = map(string)
  description = "Main SQS queue names keyed by logical name."
}

variable "dlq_names" {
  type        = map(string)
  description = "Dead-letter queue names keyed by logical name."
}

variable "rds_identifier" {
  type = string
}

variable "alb_arn_suffix" {
  type = string
}

variable "queue_age_threshold_seconds" {
  type    = number
  default = 300
}
