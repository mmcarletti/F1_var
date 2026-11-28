variable "region" {
  type    = string
  default = "us-east-1"
}

variable "audit_retention_days" {
  description = "Días que cada registro de auditoría queda bloqueado contra borrado/edición"
  type        = number
  default     = 30
}

variable "allowed_account_ids" {
  description = "Cuentas de AWS donde se permite aplicar (protege contra aplicar en otra cuenta)"
  type        = list(string)
  default     = []
}
