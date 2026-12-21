output "queue_names" {
  value = { for k, q in aws_sqs_queue.main : k => q.name }
}

output "queue_arns" {
  value = { for k, q in aws_sqs_queue.main : k => q.arn }
}

output "dlq_names" {
  value = { for k, q in aws_sqs_queue.dlq : k => q.name }
}

output "event_bus_name" {
  value = aws_cloudwatch_event_bus.this.name
}
