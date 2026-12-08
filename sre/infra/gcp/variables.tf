variable "project_id" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  description = "Region for the image registry."
  type        = string
  default     = "europe-west1"
}

variable "zone" {
  description = "Zone for the cluster."
  type        = string
  default     = "europe-west1-b"
}

variable "github_repository" {
  description = "GitHub repository (owner/name) allowed to deploy through GitHub Actions."
  type        = string
  default     = "diogocsilva12/hiring-assignments"
}

variable "loadtest_machine_type" {
  description = "Machine type of the Locust node. Use e2-standard-2 if the project's CPU quota is too low."
  type        = string
  default     = "e2-standard-4"
}
