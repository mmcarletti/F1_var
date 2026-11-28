variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_owner" {
  type    = string
  default = "mmcarletti"
}

variable "github_repo" {
  type    = string
  default = "F1_var"
}

variable "apply_environment" {
  description = "Environment de GitHub (con revisores obligatorios) habilitado para hacer apply"
  type        = string
  default     = "dev"
}

variable "monthly_budget_usd" {
  type    = string
  default = "50"
}

variable "budget_email" {
  description = "Mail que recibe las alertas de presupuesto"
  type        = string
}

variable "allowed_account_ids" {
  description = "Cuentas de AWS donde se permite aplicar (protege contra aplicar en otra cuenta)"
  type        = list(string)
  default     = []
}
