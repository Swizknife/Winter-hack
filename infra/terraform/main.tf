terraform {
  required_version = ">= 1.7"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }
  # State stays local for the MVP demo (one operator: M4). Never commit *.tfstate.
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile

  default_tags {
    tags = {
      Project   = "andaaz-se"
      Env       = var.env
      ManagedBy = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  name       = "andaaz-${var.env}"
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  # Bucket names are global, so the account id keeps them unique.
  bucket_name = "andaaz-${var.env}-${local.account_id}"
  # Who may assume the app roles: the team's SSO roles, or (fallback) principals in this account.
  role_principals = length(var.sso_principal_arns) > 0 ? var.sso_principal_arns : ["arn:${local.partition}:iam::${local.account_id}:root"]
}
