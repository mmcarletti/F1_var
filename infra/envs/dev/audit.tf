# ---------- Lambda auditora: stream de casos -> S3 Object Lock ----------
# Cada cambio de la tabla de casos se escribe, encadenado por hash, en el bucket de auditoría
# (ver src/f1var/audit.py). Corre solo cuando hay eventos: sin cambios, no cuesta nada.

locals {
  audit_function = "${local.prefix}-audit-writer"
  src_dir        = "${path.module}/../../../src/f1var"
}

data "archive_file" "audit" {
  type        = "zip"
  output_path = "${path.module}/.build/audit-writer.zip"

  # Solo stdlib + boto3 (incluido en el runtime): no hace falta empaquetar dependencias.
  source {
    content  = file("${local.src_dir}/__init__.py")
    filename = "f1var/__init__.py"
  }
  source {
    content  = file("${local.src_dir}/audit.py")
    filename = "f1var/audit.py"
  }
}

data "aws_iam_policy_document" "audit_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "audit" {
  name               = local.audit_function
  assume_role_policy = data.aws_iam_policy_document.audit_trust.json
  # Obligatorio: el rol de apply solo puede crear roles con este boundary.
  permissions_boundary = "arn:aws:iam::${local.suffix}:policy/f1var-workload-boundary"
}

data "aws_iam_policy_document" "audit" {
  statement {
    sid = "ReadCasesStream"
    actions = [
      "dynamodb:DescribeStream",
      "dynamodb:GetRecords",
      "dynamodb:GetShardIterator",
    ]
    resources = [aws_dynamodb_table.cases.stream_arn]
  }
  statement {
    sid       = "ListStreams"
    actions   = ["dynamodb:ListStreams"]
    resources = ["*"]
  }
  # Escribe registros y mueve HEAD. Sin DeleteObject ni BypassGovernanceRetention.
  statement {
    sid       = "WriteChain"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.audit.arn}/chain/*"]
  }
  # Sin ListBucket, un HEAD inexistente da AccessDenied en vez de NoSuchKey.
  statement {
    sid       = "ListChain"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.audit.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["chain/*"]
    }
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.audit.arn}:*"]
  }
}

resource "aws_iam_role_policy" "audit" {
  name   = "audit-writer"
  role   = aws_iam_role.audit.id
  policy = data.aws_iam_policy_document.audit.json
}

resource "aws_cloudwatch_log_group" "audit" {
  name              = "/aws/lambda/${local.audit_function}"
  retention_in_days = 30
}

resource "aws_lambda_function" "audit" {
  function_name    = local.audit_function
  role             = aws_iam_role.audit.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "f1var.audit.handler"
  filename         = data.archive_file.audit.output_path
  source_code_hash = data.archive_file.audit.output_base64sha256
  memory_size      = 128
  timeout          = 60

  environment {
    variables = {
      AUDIT_BUCKET = aws_s3_bucket.audit.bucket
    }
  }

  depends_on = [aws_cloudwatch_log_group.audit, aws_iam_role_policy.audit]
}

resource "aws_lambda_event_source_mapping" "audit" {
  event_source_arn  = aws_dynamodb_table.cases.stream_arn
  function_name     = aws_lambda_function.audit.arn
  starting_position = "TRIM_HORIZON"
  batch_size        = 100
  # Un lote que falla se reintenta hasta que el registro vence en el stream (24 h): para una
  # auditoría es preferible frenar a saltearse eventos. No se parte el lote para no desordenar.
  maximum_retry_attempts         = -1
  bisect_batch_on_function_error = false
}
