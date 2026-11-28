# Bootstrap: se aplica UNA vez desde tu máquina con tus credenciales.
# Crea el bucket del state remoto, el proveedor OIDC de GitHub, los roles que asumen
# los workflows (plan / apply) y una alarma de presupuesto para cuidar los créditos.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }
  # Primer apply con state local (el bucket todavía no existe). Después se migra al bucket que
  # crea este mismo stack: terraform init -migrate-state -backend-config=backend.tfbackend
  # (ver backend.tfbackend.example; el archivo real no se versiona porque lleva el account ID).
  backend "s3" {
    key          = "bootstrap/terraform.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region
  # Si no se define ninguna cuenta, no se restringe.
  allowed_account_ids = length(compact(var.allowed_account_ids)) > 0 ? compact(var.allowed_account_ids) : null
  default_tags {
    tags = {
      Project   = "f1-var"
      ManagedBy = "terraform-bootstrap"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  repo           = "${var.github_owner}/${var.github_repo}"
  state_bucket   = "f1var-tfstate-${data.aws_caller_identity.current.account_id}"
  github_oidc_id = "token.actions.githubusercontent.com"
}

# ---------- State remoto ----------
resource "aws_s3_bucket" "tfstate" {
  bucket = local.state_bucket
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# ---------- OIDC GitHub Actions ----------
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.github_oidc_id}"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "trust_plan" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.github_oidc_id}:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Solo PRs del propio repo y la rama main (los forks no reciben token OIDC).
    condition {
      test     = "StringLike"
      variable = "${local.github_oidc_id}:sub"
      values = [
        "repo:${local.repo}:pull_request",
        "repo:${local.repo}:ref:refs/heads/main",
      ]
    }
  }
}

data "aws_iam_policy_document" "trust_apply" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.github_oidc_id}:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Solo jobs que corren en el environment protegido (con aprobación manual).
    condition {
      test     = "StringEquals"
      variable = "${local.github_oidc_id}:sub"
      values   = ["repo:${local.repo}:environment:${var.apply_environment}"]
    }
  }
}

data "aws_iam_policy_document" "state_access" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.tfstate.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.tfstate.arn}/*"]
  }
}

resource "aws_iam_role" "plan" {
  name               = "f1var-github-plan"
  assume_role_policy = data.aws_iam_policy_document.trust_plan.json
}

resource "aws_iam_role_policy_attachment" "plan_readonly" {
  role       = aws_iam_role.plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy" "plan_state" {
  name   = "tfstate"
  role   = aws_iam_role.plan.id
  policy = data.aws_iam_policy_document.state_access.json
}

resource "aws_iam_role" "apply" {
  name                 = "f1var-github-apply"
  assume_role_policy   = data.aws_iam_policy_document.trust_apply.json
  max_session_duration = 3600
}

# PowerUser (todo menos IAM) + IAM acotado a recursos con prefijo f1var-.
resource "aws_iam_role_policy_attachment" "apply_poweruser" {
  role       = aws_iam_role.apply.name
  policy_arn = "arn:aws:iam::aws:policy/PowerUserAccess"
}

# ---------- Permissions boundary ----------
# Sin boundary, el rol de apply podía crear un rol f1var-x con AdministratorAccess y asumirlo
# (escalada a admin). Ahora todo rol que cree tiene que llevar este boundary, que fija el techo
# de permisos de las cargas de trabajo: servicios de datos/cómputo sí, IAM/Organizations no.
locals {
  account_id     = data.aws_caller_identity.current.account_id
  boundary_name  = "f1var-workload-boundary"
  boundary_arn   = "arn:aws:iam::${local.account_id}:policy/${local.boundary_name}"
  f1var_roles    = "arn:aws:iam::${local.account_id}:role/f1var-*"
  f1var_policies = "arn:aws:iam::${local.account_id}:policy/f1var-*"
  github_roles   = "arn:aws:iam::${local.account_id}:role/f1var-github-*"
  workload_services = [
    "athena", "cloudwatch", "dynamodb", "ecr", "events", "glue", "kms", "lambda", "logs",
    "s3", "sagemaker", "scheduler", "sns", "sqs", "states", "xray",
  ]
}

data "aws_iam_policy_document" "workload_boundary" {
  statement {
    sid       = "WorkloadServices"
    actions   = [for s in local.workload_services : "${s}:*"]
    resources = ["*"]
  }
  # Los workloads solo pueden pasar roles f1var- (p. ej. Step Functions -> Lambda).
  statement {
    sid       = "PassOnlyF1varRoles"
    actions   = ["iam:PassRole"]
    resources = [local.f1var_roles]
  }
}

resource "aws_iam_policy" "workload_boundary" {
  name        = local.boundary_name
  description = "Techo de permisos para todo rol que cree el rol de apply de F1_var"
  policy      = data.aws_iam_policy_document.workload_boundary.json
}

data "aws_iam_policy_document" "apply_iam" {
  # Crear roles o cambiarles permisos solo si el rol lleva el boundary.
  statement {
    sid = "RoleWritesRequireBoundary"
    actions = [
      "iam:CreateRole",
      "iam:PutRolePermissionsBoundary",
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
      "iam:PutRolePolicy",
      "iam:DeleteRolePolicy",
    ]
    resources = [local.f1var_roles]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [local.boundary_arn]
    }
  }
  statement {
    sid = "RoleManagement"
    actions = [
      "iam:DeleteRole",
      "iam:UpdateRole",
      "iam:UpdateRoleDescription",
      "iam:UpdateAssumeRolePolicy",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:PassRole",
      "iam:GetRole",
      "iam:GetRolePolicy",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies",
      "iam:ListInstanceProfilesForRole",
      "iam:ListRoleTags",
    ]
    resources = [local.f1var_roles]
  }
  statement {
    sid = "ManagedPolicies"
    actions = [
      "iam:CreatePolicy",
      "iam:CreatePolicyVersion",
      "iam:DeletePolicy",
      "iam:DeletePolicyVersion",
      "iam:SetDefaultPolicyVersion",
      "iam:TagPolicy",
      "iam:UntagPolicy",
      "iam:GetPolicy",
      "iam:GetPolicyVersion",
      "iam:ListPolicyVersions",
      "iam:ListPolicyTags",
    ]
    resources = [local.f1var_policies]
  }
  # El boundary, los roles de GitHub y el propio boundary de cada rol quedan fuera de su alcance:
  # si no, podría reescribir el techo o darse permisos a sí mismo.
  statement {
    sid    = "ProtectBoundaryPolicy"
    effect = "Deny"
    actions = [
      "iam:CreatePolicyVersion",
      "iam:DeletePolicy",
      "iam:DeletePolicyVersion",
      "iam:SetDefaultPolicyVersion",
      "iam:TagPolicy",
      "iam:UntagPolicy",
    ]
    resources = [local.boundary_arn]
  }
  statement {
    sid         = "ProtectGithubRoles"
    effect      = "Deny"
    not_actions = ["iam:Get*", "iam:List*"]
    resources   = [local.github_roles]
  }
  statement {
    sid       = "NoBoundaryRemoval"
    effect    = "Deny"
    actions   = ["iam:DeleteRolePermissionsBoundary"]
    resources = ["*"]
  }
  # PowerUserAccess no excluye IAM Identity Center: sin esto, el apply podría crear un
  # permission set de admin (o usuarios en el identity store) y escalar por ahí.
  statement {
    sid       = "NoIdentityCenter"
    effect    = "Deny"
    actions   = ["sso:*", "sso-directory:*", "identitystore:*"]
    resources = ["*"]
  }
  # El registro de auditoría usa Object Lock en modo GOVERNANCE en dev: con este permiso
  # (incluido en PowerUserAccess) el apply podría borrar o acortar registros bloqueados.
  statement {
    sid       = "NoGovernanceBypass"
    effect    = "Deny"
    actions   = ["s3:BypassGovernanceRetention"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "apply_iam" {
  name   = "iam-f1var-prefix"
  role   = aws_iam_role.apply.id
  policy = data.aws_iam_policy_document.apply_iam.json
}

# ---------- Presupuesto ----------
resource "aws_budgets_budget" "monthly" {
  name         = "f1var-monthly"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Con créditos el costo neto puede ser 0: medimos el costo bruto (sin créditos).
  cost_types {
    include_credit = false
  }

  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_email]
    }
  }
}
