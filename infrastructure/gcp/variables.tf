variable "project_id" {
  description = "GCP project that holds the warehouse"
  type        = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "location" {
  description = "BigQuery dataset location. US multi-region = free-tier friendly and close to SEC data."
  type        = string
  default     = "US"
}

variable "dataset_id" {
  type    = string
  default = "insider_trading"
}
