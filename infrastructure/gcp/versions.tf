# terraform apply -var="project_id=YOUR_GCP_PROJECT_ID"

terraform {
  required_version = ">= 1.10"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 7.0, < 9.0" # resources used here are stable across 7.x and 8.x
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
