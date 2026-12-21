# FaultLine infrastructure (Terraform)

```
modules/vpc            multi-AZ VPC, public/private subnets, NAT, S3 gateway + SQS/ECR/Logs/Secrets interface endpoints
modules/rds            Postgres 16 (Multi-AZ), tuned parameter group, RDS-managed + rotated Secrets Manager password
modules/redis          ElastiCache Redis 7 replication group (TLS, at-rest encryption, failover)
modules/messaging      EventBridge bus -> SQS (events, agent) with DLQs, redrive policy and queue policies
modules/ecs            ECR, Fargate cluster, ALB (WebSocket-ready), api/web/worker services, SQS-backlog autoscaling
modules/observability  SNS alarm topic, DLQ/queue-age/RDS/ALB alarms, CloudWatch dashboard
```

The web UI (`/`), API (`/api/*`, `/health`) and WebSockets (`/ws/*`) share one ALB hostname.

## First deploy

```bash
cp terraform.tfvars.example terraform.tfvars      # adjust; the example is a cheap dev setup
terraform init && terraform apply -target=module.ecs.aws_ecr_repository.api -target=module.ecs.aws_ecr_repository.web

# build and push images (linux/amd64), then:
terraform apply
$(terraform output -raw migrate_command)          # one-off Fargate task: alembic upgrade head
```

Build args for the web image: `NEXT_PUBLIC_API_URL=""` (same origin) and
`NEXT_PUBLIC_INLINE_AGENT=false` (workers exist in AWS, so don't run the agent in the API).

## Scaling

- **worker**: target-tracking on SQS *backlog per task* (`(events + agent visible) / running tasks`,
  default target 50). Scales out within ~30s, in after 3 minutes.
- **api**: target-tracking on 60% CPU. Stateless; WebSocket fan-out goes through Redis pub/sub.

## Retries

Messages are delivered up to `max_receive_count` (5) times, then land in the DLQ (alarmed). The worker
lengthens the visibility timeout on each failure (10s, 20s, 40s, ... capped at 15 min), which is the
exponential backoff.

## Notes

- Not applied against a real account yet. CI runs `terraform fmt -check` and `terraform validate`.
- State is local by default; see the commented S3 backend in `versions.tf` for shared environments.
- Set `anthropic_secret_arn` to enable real LLM calls; without it the agent uses its rule-based fallback.
