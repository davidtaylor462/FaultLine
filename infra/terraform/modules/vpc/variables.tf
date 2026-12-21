variable "name" {
  type        = string
  description = "Name prefix for all resources."
}

variable "cidr" {
  type        = string
  description = "VPC CIDR block."
}

variable "azs" {
  type        = list(string)
  description = "Availability zones; one public and one private subnet is created in each."
}

variable "region" {
  type        = string
  description = "AWS region (used to build VPC endpoint service names)."
}

variable "single_nat_gateway" {
  type        = bool
  default     = true
  description = "One shared NAT gateway (cheaper) instead of one per AZ (resilient)."
}
