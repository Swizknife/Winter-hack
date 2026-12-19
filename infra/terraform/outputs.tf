# Copy these into .env (names only are committed; values stay local).
output "RECIPE_BUCKET" {
  value = aws_s3_bucket.recipes.bucket
}

output "JOBS_TABLE" {
  value = aws_dynamodb_table.jobs.name
}

output "JOBS_QUEUE_URL" {
  value = aws_sqs_queue.jobs.url
}

output "JOBS_DLQ_URL" {
  value = aws_sqs_queue.jobs_dlq.url
}

output "api_role_arn" {
  value = aws_iam_role.api.arn
}

output "worker_role_arn" {
  value = aws_iam_role.worker.arn
}

output "eval_role_arn" {
  value = aws_iam_role.eval.arn
}
