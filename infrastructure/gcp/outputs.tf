output "dataset" {
  value = "${var.project_id}.${google_bigquery_dataset.insider.dataset_id}"
}

output "powerbi_service_account" {
  value = google_service_account.powerbi.email
}
