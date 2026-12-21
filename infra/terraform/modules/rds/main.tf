resource "aws_db_subnet_group" "this" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "this" {
  name_prefix = "${var.name}-rds-"
  description = "Postgres access from the application tier only"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.name}-rds" }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "postgres_from_app" {
  security_group_id            = aws_security_group.this.id
  referenced_security_group_id = var.app_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# Tuned for an OLTP + pgvector workload. DBInstanceClassMemory is bytes; Postgres page-based
# settings are in 8 KiB units, so memory/32768 = 25% of RAM and memory*3/32768 = 75%.
resource "aws_db_parameter_group" "this" {
  name_prefix = "${var.name}-pg16-"
  family      = "postgres16"
  description = "FaultLine Postgres 16 tuning (pgvector HNSW + partitioned time series)"

  parameter {
    name         = "shared_buffers"
    value        = "{DBInstanceClassMemory/32768}"
    apply_method = "pending-reboot"
  }

  parameter {
    name  = "effective_cache_size"
    value = "{DBInstanceClassMemory*3/32768}"
  }

  # HNSW index builds are memory hungry; give maintenance operations room and parallelism.
  parameter {
    name  = "maintenance_work_mem"
    value = "524288"
  }

  parameter {
    name  = "max_parallel_maintenance_workers"
    value = "4"
  }

  parameter {
    name  = "work_mem"
    value = "16384"
  }

  parameter {
    name  = "random_page_cost"
    value = "1.1"
  }

  # Leaked "idle in transaction" sessions are what exhaust the pool in the N+1 incident scenario.
  parameter {
    name  = "idle_in_transaction_session_timeout"
    value = "60000"
  }

  parameter {
    name  = "log_min_duration_statement"
    value = "500"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_db_instance" "this" {
  identifier     = var.name
  engine         = "postgres"
  engine_version = "16"
  instance_class = var.instance_class

  db_name  = var.db_name
  username = var.username
  # RDS generates the password, stores it in Secrets Manager and rotates it (default: 7 days).
  manage_master_user_password = true

  allocated_storage     = var.allocated_storage
  max_allocated_storage = var.max_allocated_storage
  storage_type          = "gp3"
  storage_encrypted     = true

  multi_az               = var.multi_az
  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.this.id]
  parameter_group_name   = aws_db_parameter_group.this.name
  publicly_accessible    = false

  backup_retention_period      = 7
  copy_tags_to_snapshot        = true
  deletion_protection          = var.deletion_protection
  skip_final_snapshot          = var.skip_final_snapshot
  final_snapshot_identifier    = var.skip_final_snapshot ? null : "${var.name}-final"
  performance_insights_enabled = true
  auto_minor_version_upgrade   = true
}
