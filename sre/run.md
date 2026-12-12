# How to run document-service

Two ways to run it:

- **Locally**, with Docker Compose and `make`: fast feedback while developing.
- **On GCP**, through GitHub Actions: tests, deploys and load tests run on GitHub runners;
  only the cluster itself is created with Terraform from a workstation.

For the design, the architecture and the load test results, see [solution.md](solution.md).
Commands below run from the `sre/` folder unless stated otherwise.

## Locally

Requirements: Docker (with Compose), Go 1.27+ (unit tests only), Python 3 (load test only).

### Unit tests

```bash
make test
```

### Start the stack

```bash
make up      # builds and starts dummy, document-service, Prometheus and Grafana
make smoke   # 50 requests, fails on any non-200 or unexpected content type
```

| What | URL |
|---|---|
| Service | http://localhost:8080/42 |
| Health | http://localhost:8080/healthz, http://localhost:8080/readyz |
| Prometheus | http://localhost:9090/targets |
| Grafana dashboard | http://localhost:3000 |
| Profiler (pprof) | http://localhost:9091/debug/pprof/ |

Logs and shutdown:

```bash
docker compose logs -f document-service
make down
```

### Local load test

The first run creates a virtualenv in `loadtest/.venv` and installs Locust.

```bash
make load      # headless, about 5 minutes
make load-ui   # interactive, http://localhost:8089
```

The default profile adds 50 users every 30 seconds up to 500. Each response is checked for
status 200 and a body that matches its Content-Type. Results go to `loadtest/results/<timestamp>/`.
Change the profile with `STEP_USERS=25 STEP_SECONDS=60 MAX_USERS=300 make load`.

The service returns `503` once 200 requests are in flight. To find the raw limit instead, run
`MAX_IN_FLIGHT=0 make up` before `make load`.

Laptop numbers are indicative only: Locust, the service and the dummy share the same CPU.
Real capacity tests run on GKE (below).

## On GCP with GitHub Actions

### One-time setup

Requirements: a GCP project with billing, `terraform`, `gcloud` with the
`gke-gcloud-auth-plugin` component, and the `gh` CLI.

```bash
gcloud auth application-default login
cd infra/gcp
cp terraform.tfvars.example terraform.tfvars   # set project_id
terraform init
terraform apply                                # cluster, registry, Prometheus/Grafana, GitHub login (~15 min)
```

Then tell GitHub how to reach the project (none of these values are secrets):

```bash
gh repo set-default <owner>/<repo>
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body "$(terraform output -raw github_workload_identity_provider)"
gh variable set GCP_SERVICE_ACCOUNT --body "$(terraform output -raw github_service_account)"
gh variable set GCP_PROJECT_ID --body <project_id>
gh variable set GCP_REGION --body europe-west1
gh variable set GCP_ZONE --body europe-west1-b
```

GitHub logs in with Workload Identity Federation: no key is stored anywhere, and only
workflows from this repository running on `master` are accepted. A workflow started from
another branch fails at the GCP login step.

### The `document-service` workflow (CI/CD)

| When | What runs |
|---|---|
| Pull request | Unit tests, `helm lint`, `terraform fmt`/`validate`, and an integration test (Compose stack + `make smoke`) |
| Merge to `master` | The same checks, then build and push both images tagged with the commit, deploy with Helm, and `make smoke` against the cluster |
| Deploy fails | Pods not ready in 5 minutes or a failed smoke test: the previous release is restored and the cluster state is printed in the log |
| Cluster being created or updated | The deploy waits up to 10 minutes for it to be `RUNNING` |
| Cluster destroyed | Images are still pushed; the deploy is skipped with a yellow warning on the run |

Always open pull requests against your own repository. With a fork, `gh` otherwise targets
the original repository:

```bash
gh pr create --repo <owner>/<repo> --base master --fill
```

To deploy without a new commit (for example after recreating the cluster): GitHub → Actions →
**document-service** → **Run workflow**, or:

```bash
gh workflow run document-service --ref master
```

Check the result:

```bash
gcloud container clusters get-credentials document-service --zone europe-west1-b --project <project_id>
kubectl -n documents get pods,hpa
```

### The `load-test` workflow

GitHub → Actions → **load-test** → **Run workflow**, or:

```bash
gh workflow run load-test --ref master -f max_users=500 -f step_users=50 -f step_seconds=30
```

Locust runs as a Kubernetes Job on its own `loadtest` node, so it does not compete with the
service for CPU. The run takes about 6 minutes and fails within 3 minutes if the Locust pod
cannot start. Results are attached to the run as the `locust-results` artifact (kept 90 days):

```bash
gh run download <run-id> -n locust-results -D loadtest/gke-results
python3 loadtest/summarize.py loadtest/gke-results/locust-results.txt   # Markdown tables
```

Server-side metrics live in the cluster's Prometheus and are lost when the cluster is
destroyed, so take Grafana screenshots during the run.

### Dashboards and logs on GKE

```bash
make grafana       # http://localhost:3000, read-only, no login. Dashboard: document-service
make prometheus    # http://localhost:9090
```

Both stop when you press Ctrl+C. They use the same local ports as `make up`, so run
`make down` first if the local stack is running.

Logs are in Cloud Logging: GCP Console → Logging → Logs Explorer, query
`resource.labels.namespace_name="documents"`. Successful requests log at `debug`, so the
default view shows retries, failures and shed requests.

### Tear down

From `infra/gcp/`:

```bash
terraform destroy -target=google_container_cluster.main   # between sessions: removes the nodes, keeps registry and GitHub login
terraform destroy                                         # everything Terraform created
```

The next session needs `terraform apply`, `get-credentials` and a **Run workflow** of
`document-service` to deploy the service again.

### Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `kubectl`: `i/o timeout` or `certificate signed by unknown authority` | `kubectl` still points at a deleted cluster. Run `gcloud container clusters get-credentials ...` |
| `terraform destroy` says "No changes" | It ran in the wrong folder. Run it from `infra/gcp/`, or use `terraform -chdir=infra/gcp ...` |
| Load test fails with "Locust could not be scheduled" | The `loadtest` node pool does not exist. Run `terraform apply` |
| Deploy run is green but nothing changed in the cluster | Look for the yellow warning: the cluster was not `RUNNING`. Re-run the workflow |
| Terraform: "Value for undeclared variable" | Remove the unused line from `terraform.tfvars` |
