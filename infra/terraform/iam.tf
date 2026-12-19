# Least-privilege roles (SECURITY.md §3). Team members assume them through their SSO profile.

locals {
  jobs_objects     = "${aws_s3_bucket.recipes.arn}/jobs/*"
  eval_objects     = "${aws_s3_bucket.recipes.arn}/eval/*"
  table_arns       = [aws_dynamodb_table.jobs.arn, "${aws_dynamodb_table.jobs.arn}/index/GSI1"]
  transcribe_jobs  = "arn:${local.partition}:transcribe:${var.region}:${local.account_id}:transcription-job/*"
  transcribe_vocab = "arn:${local.partition}:transcribe:${var.region}:${local.account_id}:vocabulary/andaaz-*"
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "AWS"
      identifiers = local.role_principals
    }
  }
}

# ---------- shared statements ----------
data "aws_iam_policy_document" "s3_jobs" {
  statement {
    sid       = "JobObjects"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
    resources = [local.jobs_objects]
  }
  statement {
    sid       = "ListJobsPrefix"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.recipes.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["jobs/*"]
    }
  }
}

# ---------- andaaz-api ----------
data "aws_iam_policy_document" "api" {
  source_policy_documents = [data.aws_iam_policy_document.s3_jobs.json]

  statement {
    sid = "JobsTable"
    actions = [
      "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
      "dynamodb:Query", "dynamodb:BatchWriteItem", "dynamodb:TransactWriteItems",
      "dynamodb:ConditionCheckItem", "dynamodb:DescribeTable",
    ]
    resources = local.table_arns
  }
  statement {
    sid       = "Enqueue"
    actions   = ["sqs:SendMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.jobs.arn]
  }
  statement {
    sid       = "DeleteTranscribeJob"
    actions   = ["transcribe:DeleteTranscriptionJob"]
    resources = [local.transcribe_jobs]
  }
}

resource "aws_iam_role" "api" {
  name                 = "${local.name}-api"
  assume_role_policy   = data.aws_iam_policy_document.assume.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "api" {
  name   = "andaaz-api"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

# ---------- andaaz-worker ----------
data "aws_iam_policy_document" "worker" {
  source_policy_documents = [data.aws_iam_policy_document.s3_jobs.json]

  statement {
    sid = "JobsTable"
    actions = [
      "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query",
      "dynamodb:TransactWriteItems", "dynamodb:ConditionCheckItem", "dynamodb:DescribeTable",
    ]
    resources = local.table_arns
  }
  statement {
    sid = "ConsumeJobs"
    actions = [
      "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [aws_sqs_queue.jobs.arn]
  }
  statement {
    sid       = "Transcribe"
    actions   = ["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob"]
    resources = [local.transcribe_jobs]
  }
  statement {
    sid       = "TranscribeVocabulary"
    actions   = ["transcribe:GetVocabulary"]
    resources = [local.transcribe_vocab]
  }

  # Converse / ConverseStream are authorized by the InvokeModel actions.
  dynamic "statement" {
    for_each = length(var.bedrock_model_arns) > 0 ? [1] : []
    content {
      sid       = "BedrockConfiguredModels"
      actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
      resources = var.bedrock_model_arns
    }
  }
}

resource "aws_iam_role" "worker" {
  name                 = "${local.name}-worker"
  assume_role_policy   = data.aws_iam_policy_document.assume.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "worker" {
  name   = "andaaz-worker"
  role   = aws_iam_role.worker.id
  policy = data.aws_iam_policy_document.worker.json
}

# ---------- andaaz-eval ----------
data "aws_iam_policy_document" "eval" {
  source_policy_documents = [data.aws_iam_policy_document.worker.json]

  statement {
    sid       = "EvalObjects"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
    resources = [local.eval_objects]
  }
  statement {
    sid       = "ListEvalPrefix"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.recipes.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["eval/*"]
    }
  }

  dynamic "statement" {
    for_each = length(var.eval_model_arns) > 0 ? [1] : []
    content {
      sid       = "BedrockEvalModels"
      actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
      resources = var.eval_model_arns
    }
  }
}

resource "aws_iam_role" "eval" {
  name                 = "${local.name}-eval"
  assume_role_policy   = data.aws_iam_policy_document.assume.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "eval" {
  name   = "andaaz-eval"
  role   = aws_iam_role.eval.id
  policy = data.aws_iam_policy_document.eval.json
}
