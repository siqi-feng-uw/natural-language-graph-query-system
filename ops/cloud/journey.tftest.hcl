mock_provider "google" {}

variables {
  project = "journey-test-only"
  region  = "northamerica-northeast1"
  secret_ids = {
    LLM_API_KEY      = "journey-model"
    GEOAPIFY_API_KEY = "journey-map"
  }
}

run "bootstrap" {
  command = plan
  assert {
    condition     = length(google_cloud_run_v2_service.journey) == 0 && length(google_secret_manager_secret_iam_member.read) == 0 && output.registry == "northamerica-northeast1-docker.pkg.dev/journey-test-only/journey-evaluation"
    error_message = "Bootstrap must not grant secret access or start a service."
  }
}

run "service" {
  command = plan
  variables {
    image      = "northamerica-northeast1-docker.pkg.dev/journey-test-only/journey-evaluation/api@sha256:${sha256("a")}"
    public_url = "https://journey-test.run.app"
    model      = "test-only"
  }
  assert {
    condition     = length(google_secret_manager_secret_iam_member.read) == 2 && length(google_cloud_run_v2_service.journey) == 1 && google_cloud_run_v2_service.journey[0].template[0].scaling[0].min_instance_count == 0 && google_cloud_run_v2_service.journey[0].template[0].scaling[0].max_instance_count == 1
    error_message = "Require two secret grants and zero to one instances."
  }
  assert {
    condition     = google_cloud_run_v2_service.journey[0].template[0].containers[0].startup_probe[0].http_get[0].path == "/healthz" && google_cloud_run_v2_service.journey[0].deletion_protection == false
    error_message = "The test service must be removable and use the health probe."
  }
}

run "reject_tag" {
  command = plan
  variables { image = "registry/app:latest" }
  expect_failures = [var.image]
}

run "reject_missing_secret" {
  command = plan
  variables {
    image      = "registry/app@sha256:${sha256("b")}"
    public_url = "https://journey-test.run.app"
    model      = "test-only"
    secret_ids = { LLM_API_KEY = "journey-model" }
  }
  expect_failures = [google_cloud_run_v2_service.journey]
}

run "reject_unrelated_access" {
  command = plan
  variables { secret_ids = { OTHER = "unrelated" } }
  expect_failures = [var.secret_ids]
}

run "reject_non_origin_url" {
  command = plan
  variables {
    image      = "registry/app@sha256:${sha256("c")}"
    public_url = "https://journey-test.run.app/path"
    model      = "test-only"
  }
  expect_failures = [google_cloud_run_v2_service.journey]
}
