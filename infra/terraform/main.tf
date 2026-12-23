terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

variable "localstack_endpoint" {
  description = "Where LocalStack listens. This configuration only ever talks to LocalStack."
  type        = string
  default     = "http://localhost:4566"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

provider "aws" {
  region                      = var.region
  access_key                  = "test"
  secret_key                  = "test"
  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = false

  endpoints {
    apigateway = var.localstack_endpoint
    iam        = var.localstack_endpoint
    lambda     = var.localstack_endpoint
    logs       = var.localstack_endpoint
    s3         = var.localstack_endpoint
    sts        = var.localstack_endpoint
  }

  default_tags {
    tags = { project = "aria" }
  }
}

output "submissions_url" {
  value = "${var.localstack_endpoint}/restapis/${aws_api_gateway_rest_api.intake.id}/${aws_api_gateway_stage.v1.stage_name}/_user_request_/submissions"
}

output "bucket" {
  value = aws_s3_bucket.submissions.bucket
}
