variable "name" {
  type = string
}

variable "max_receive_count" {
  type        = number
  default     = 5
  description = "Deliveries before a message moves to the dead-letter queue."
}
