variable "name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type        = list(string)
  description = "Private subnets for the DB subnet group."
}

variable "app_security_group_id" {
  type        = string
  description = "Security group allowed to connect on 5432."
}

variable "instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "allocated_storage" {
  type    = number
  default = 50
}

variable "max_allocated_storage" {
  type        = number
  default     = 200
  description = "Storage autoscaling ceiling in GiB."
}

variable "multi_az" {
  type    = bool
  default = true
}

variable "db_name" {
  type    = string
  default = "faultline"
}

variable "username" {
  type    = string
  default = "faultline"
}

variable "deletion_protection" {
  type    = bool
  default = true
}

variable "skip_final_snapshot" {
  type    = bool
  default = false
}
