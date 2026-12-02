# GCP side of the project: the BigQuery warehouse.
# Kept in its own folder/state so the AWS stack (../) and GCP stack can be applied independently.
#
#   cd infrastructure/gcp
#   terraform init
#   terraform apply -var="project_id=YOUR_GCP_PROJECT_ID"

terraform {
  required_version = ">= 1.10"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 7.0, < 9.0" # resources used here are stable across 7.x and 8.x
    }
  }
  # Local state is fine for a one-person project. To share it like the AWS stack does,
  # swap this for: backend "gcs" { bucket = "<your-tfstate-bucket>" prefix = "insider-trading" }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
