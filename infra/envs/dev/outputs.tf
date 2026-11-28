output "lake_bucket" {
  value = aws_s3_bucket.lake.bucket
}

output "audit_bucket" {
  value = aws_s3_bucket.audit.bucket
}

output "cases_table" {
  value = aws_dynamodb_table.cases.name
}

output "athena_workgroup" {
  value = aws_athena_workgroup.f1.name
}

output "audit_function" {
  value = aws_lambda_function.audit.function_name
}
