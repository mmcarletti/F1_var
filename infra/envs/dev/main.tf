# Entorno dev: data lake (OpenF1 en Parquet), Athena, tabla de casos y registro de
# auditoría inmutable (S3 Object Lock). Lo aplica GitHub Actions vía OIDC.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
  # bucket/region se pasan con -backend-config en el workflow.
  backend "s3" {
    key          = "envs/dev/terraform.tfstate"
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
      Project     = "f1-var"
      Environment = "dev"
      ManagedBy   = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  prefix = "f1var-dev"
  suffix = data.aws_caller_identity.current.account_id
}

# ---------- Data lake ----------
resource "aws_s3_bucket" "lake" {
  bucket = "${local.prefix}-lake-${local.suffix}"
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    id     = "athena-results-expire"
    status = "Enabled"
    filter {
      prefix = "athena-results/"
    }
    expiration {
      days = 7
    }
  }
}

resource "aws_glue_catalog_database" "f1" {
  name = "f1var_dev"
}

# Candidatos que escribe `f1var detect --lake s3://<lake>`: un Parquet por sesión en
# candidates/year=<año>/. Partition projection: Athena deduce las particiones del path, sin
# crawler (que cobra por hora de DPU) ni MSCK REPAIR.
resource "aws_glue_catalog_table" "candidates" {
  name          = "candidates"
  database_name = aws_glue_catalog_database.f1.name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    classification              = "parquet"
    "projection.enabled"        = "true"
    "projection.year.type"      = "integer"
    "projection.year.range"     = "2023,2035"
    "storage.location.template" = "s3://${aws_s3_bucket.lake.bucket}/candidates/year=$${year}/"
  }

  partition_keys {
    name = "year"
    type = "int"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.lake.bucket}/candidates/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    dynamic "columns" {
      for_each = [
        ["case_id", "string"],
        ["session_key", "bigint"],
        ["circuit", "string"],
        ["type", "string"],
        ["severity", "string"],
        ["driver_number", "bigint"],
        ["lap_number", "bigint"],
        ["date", "timestamp"],
        ["sector", "bigint"],
        ["level", "string"],
        ["evidence", "string"], # JSON: json_extract_scalar(evidence, '$.reduction_pct')
        ["rule_note", "string"],
        ["detector_version", "string"],
        ["generated_at", "timestamp"],
      ]
      content {
        name = columns.value[0]
        type = columns.value[1]
      }
    }
  }
}

resource "aws_athena_workgroup" "f1" {
  name          = local.prefix
  force_destroy = true
  configuration {
    enforce_workgroup_configuration = true
    bytes_scanned_cutoff_per_query  = 10737418240 # 10 GB: corta queries que se van de mambo
    result_configuration {
      output_location = "s3://${aws_s3_bucket.lake.bucket}/athena-results/"
    }
  }
}

# ---------- Casos (candidatos y decisiones) ----------
resource "aws_dynamodb_table" "cases" {
  name         = "${local.prefix}-cases"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "case_id"

  attribute {
    name = "case_id"
    type = "S"
  }
  attribute {
    name = "session_key"
    type = "N"
  }
  attribute {
    name = "created_at"
    type = "S"
  }

  global_secondary_index {
    name            = "by_session"
    hash_key        = "session_key"
    range_key       = "created_at"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }
  stream_enabled   = true
  stream_view_type = "NEW_AND_OLD_IMAGES" # alimenta el registro de auditoría
}

# ---------- Registro de auditoría inmutable (WORM) ----------
resource "aws_s3_bucket" "audit" {
  bucket              = "${local.prefix}-audit-${local.suffix}"
  object_lock_enabled = true
}

resource "aws_s3_bucket_versioning" "audit" {
  bucket = aws_s3_bucket.audit.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_object_lock_configuration" "audit" {
  bucket = aws_s3_bucket.audit.id
  rule {
    default_retention {
      # GOVERNANCE en dev (se puede liberar con permiso especial). En prod: COMPLIANCE.
      mode = "GOVERNANCE"
      days = var.audit_retention_days
    }
  }
}

resource "aws_s3_bucket_public_access_block" "audit" {
  bucket                  = aws_s3_bucket.audit.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
