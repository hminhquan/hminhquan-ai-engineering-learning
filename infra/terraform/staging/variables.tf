variable "digest" {
  type = string
  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.digest))
    error_message = "Supply an existing ECR digest."
  }
}
variable "master" {
  type      = string
  sensitive = true
  ephemeral = true
}
variable "settings" {
  type      = string
  sensitive = true
  ephemeral = true
}
variable "revision" { default = 1 }

variable "reserve_concurrency" {
  type        = bool
  description = "Enable only when at least 107 unreserved Lambda executions are available before initial deployment."
  default     = false
}
