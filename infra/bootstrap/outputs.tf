output "state_bucket" {
  description = "Cargar en GitHub como variable TF_STATE_BUCKET"
  value       = aws_s3_bucket.tfstate.bucket
}

output "plan_role_arn" {
  description = "Cargar en GitHub como variable AWS_PLAN_ROLE_ARN"
  value       = aws_iam_role.plan.arn
}

output "apply_role_arn" {
  description = "Cargar en GitHub como variable AWS_APPLY_ROLE_ARN (environment dev)"
  value       = aws_iam_role.apply.arn
}

output "workload_boundary_arn" {
  description = "Permissions boundary obligatorio para todo rol f1var-* que cree Terraform"
  value       = aws_iam_policy.workload_boundary.arn
}
