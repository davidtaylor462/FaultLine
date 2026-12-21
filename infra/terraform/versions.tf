terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }

  # For shared environments, store state remotely. Supply the bucket/table at init time:
  #   terraform init -backend-config="bucket=..." -backend-config="dynamodb_table=..."
  # backend "s3" {
  #   key    = "faultline/terraform.tfstate"
  #   region = "us-east-1"
  # }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
