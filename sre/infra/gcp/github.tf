# Lets GitHub Actions log in to GCP without a stored key (Workload Identity Federation).
# GitHub proves "I am a workflow from var.github_repository on master", and Google lets it act
# as the github-deployer service account. It pushes to the documents registry only, but
# roles/container.developer gives it access to every namespace in the cluster (see solution.md).

resource "google_service_account" "github" {
  account_id   = "github-deployer"
  display_name = "GitHub Actions deployer"
}

resource "google_project_iam_member" "github" {
  for_each = toset([
    "roles/container.developer", # deploy to the cluster with Helm
  ])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.github.email}"
}

# Push images to the documents repository only, not to every repository in the project.
resource "google_artifact_registry_repository_iam_member" "github" {
  repository = google_artifact_registry_repository.images.name
  location   = google_artifact_registry_repository.images.location
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.github.email}"
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"

  depends_on = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
  }
  # Only workflows from this repository, running on master, can log in. Runs from other
  # branches (including manual runs of the load test from a branch) are refused.
  attribute_condition = "assertion.repository == \"${var.github_repository}\" && assertion.ref == \"refs/heads/master\""
}

resource "google_service_account_iam_member" "github" {
  service_account_id = google_service_account.github.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}
