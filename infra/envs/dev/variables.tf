variable "region" {
  type    = string
  default = "us-east-1"
}

variable "audit_retention_days" {
  description = "Días que cada registro de auditoría queda bloqueado contra borrado/edición"
  type        = number
  default     = 30
}
