variable "env" {
  description = "Environment name used in resource names: dev, demo or test."
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "demo", "test"], var.env)
    error_message = "env must be dev, demo or test."
  }
}

variable "region" {
  description = "AWS region for every resource (provisional: us-east-1, confirmed at G1)."
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "Named SSO profile used to run Terraform. null = default credential chain."
  type        = string
  default     = null
}

variable "app_origin" {
  description = "Exact browser origin allowed by the S3 CORS rule (must equal APP_ORIGIN)."
  type        = string
  default     = "http://localhost:8080"
  validation {
    condition     = can(regex("^https?://[^/]+$", var.app_origin))
    error_message = "app_origin must be scheme://host[:port] with no path."
  }
}

variable "retention_days" {
  description = "Days before job objects expire (S3 lifecycle). Must equal RETENTION_DAYS."
  type        = number
  default     = 30
}

variable "budget_usd" {
  description = "Monthly AWS Budgets limit in USD."
  type        = number
  default     = 50
}

variable "alert_emails" {
  description = "Emails that receive budget alerts at 50, 80 and 100 %."
  type        = list(string)
  default     = []
}

variable "bedrock_model_arns" {
  description = "Foundation-model and inference-profile ARNs the worker may invoke (from M3's model IDs)."
  type        = list(string)
  default     = []
}

variable "eval_model_arns" {
  description = "Extra Bedrock ARNs only the eval role may invoke (judges, eval embeddings)."
  type        = list(string)
  default     = []
}

variable "sso_principal_arns" {
  description = "IAM Identity Center role ARNs of team members allowed to assume the app roles."
  type        = list(string)
  default     = []
}
