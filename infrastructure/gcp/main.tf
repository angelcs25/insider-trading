# Turn on the BigQuery API for the project (a fresh project has it off).
resource "google_project_service" "bigquery" {
  service            = "bigquery.googleapis.com"
  disable_on_destroy = false
}

resource "google_bigquery_dataset" "insider" {
  dataset_id  = var.dataset_id
  location    = var.location
  description = "SEC Form 4 insider trades. Loaded by scripts/load_bigquery.py, reported in Power BI."

  # Never let `terraform destroy` silently delete two years of data.
  delete_contents_on_destroy = false

  labels = {
    project    = "insider-trading"
    managed-by = "terraform"
  }

  depends_on = [google_project_service.bigquery]
}

# A read-only identity for Power BI. Locally you can sign in with your own Google account;
# this account is for when the report is published to the Power BI SERVICE and refreshes
# on a schedule without you logged in. Least privilege: it can read THIS dataset and run
# queries, nothing else. No key is created here (keys in Terraform state = leaked keys);
# create one in the console only if you actually publish.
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
