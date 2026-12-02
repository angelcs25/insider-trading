resource "google_project_service" "bigquery" {
  service            = "bigquery.googleapis.com"
  disable_on_destroy = false
}

resource "google_bigquery_dataset" "insider" {
  dataset_id  = var.dataset_id
  location    = var.location
  description = "SEC Form 4 insider trades. Loaded by scripts/load_bigquery.py, reported in Power BI."

  delete_contents_on_destroy = false

  labels = {
    project    = "insider-trading"
    managed-by = "terraform"
  }

  depends_on = [google_project_service.bigquery]
}

# Read-only account for scheduled Power BI refresh. No key in Terraform state.
resource "google_service_account" "powerbi" {
  account_id   = "powerbi-reader"
  display_name = "Power BI read-only (insider_trading)"
}

resource "google_bigquery_dataset_iam_member" "powerbi_read" {
  dataset_id = google_bigquery_dataset.insider.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.powerbi.email}"
}

resource "google_project_iam_member" "powerbi_jobs" {
  project = var.project_id
  role    = "roles/bigquery.jobUser" # needed to run the SELECTs Power BI sends
  member  = "serviceAccount:${google_service_account.powerbi.email}"
}
