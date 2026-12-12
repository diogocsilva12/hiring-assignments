# document-service: SRE assignment solution

Around the service:

- **Local:** Docker Compose with Prometheus and Grafana, plus a Locust load test.
- **Cloud:** Terraform creates a GKE cluster on GCP with Prometheus and Grafana.
- **CI/CD:** GitHub Actions tests every pull request and deploys every merge to the cluster.

The assignment brief is in [README.md](README.md). How to run locally is in [run.md](run.md).

## Repository map

| Path | What it is |
|---|---|
| `document-service/` | The Go service, its unit tests and Dockerfile |
| `dummy-pdf-or-png/` | The upstream service provided with the assignment |
| `deploy/helm/document-service/` | Helm chart: the service, the dummy, monitoring config and Grafana dashboard |
| `infra/gcp/` | Terraform, Prometheus/Grafana, GitHub login |
| `../.github/workflows/document-service.yml` | CI/CD|
| `../.github/workflows/load-test.yml` | Manual load test that runs Locust inside the cluster |
| `loadtest/` | Locust test (stepped load) and the Kubernetes Job that runs it on GKE |
| `compose.yaml`, `monitoring/`, `Makefile` | Local stack and shortcuts |

## Architecture

```mermaid
flowchart LR
  dev[Developer] -->|push / PR| gh[GitHub Actions]
  dev -->|terraform apply| tf[Terraform]

  tf -->|creates| ar[(Artifact Registry)]
  tf -->|creates cluster, installs| monitoring
  gh -->|build + push images| ar
  gh -->|helm upgrade| documents

  subgraph gke[GKE cluster]
    subgraph documents[namespace: documents]
      svc[document-service x2] -->|GET /| dummy[dummy-pdf-or-png]
    end
    subgraph monitoring[namespace: monitoring]
      prom[Prometheus] -->|scrape :9090/metrics| svc
      graf[Grafana] --> prom
    end
  end

  svc -->|JSON logs on stdout| logging[Cloud Logging]
```

**Ownership:** Terraform owns the platform (network, registry, cluster, Prometheus, Grafana,
GitHub login). GitHub Actions owns application releases. The service's own monitoring config
(ServiceMonitor and Grafana dashboard) ships inside its Helm chart, so a new service brings its
own dashboard without changing Terraform.

## The service

| Endpoint | Behaviour |
|---|---|
| `GET /{id}` | `id` must be a positive integer (else `400`). Returns the document with the right `Content-Type`. |
| `GET /healthz` | Liveness: the process is up. |
| `GET /readyz` | Readiness: `503` while shutting down. It does not check the dummy, so a dummy outage does not take every pod out of the Service at once. |
| `:9090/metrics` | Prometheus metrics (internal port, not exposed publicly). |
| `:9090/debug/pprof/` | Go profiler, same internal port. |

**Fail safe:** the type is detected from the bytes, and a PDF whose `startxref` offset does not
point at its cross-reference table (the dummy's corrupt file, served for about 10% of calls)
is rejected. Each request makes up to 3 upstream attempts (2 retries) with jittered backoff.
If all 3 fail the client gets `502`, and if the 5 s request timeout expires first it gets
`504`. Above 200
concurrent requests it answers `503` instead of queueing. It shuts down gracefully and runs as
a non-root, read-only container.

**Observability:** Prometheus metrics (`document_service_*`) for requests, latency and upstream
attempts by result; JSON logs for retries and failures.

Settings are environment variables with defaults in `document-service/config.go`.

## Run locally

See [run.md](run.md). In short:

```bash
make test    # unit tests
make up      # dummy + service + Prometheus + Grafana (http://localhost:3000)
make smoke   # 50 requests, all must be valid documents
make load    # stepped Locust load test
make down
```

## Deploy to GCP

Step-by-step instructions, including the GitHub Actions workflows and troubleshooting, are in
[run.md](run.md#on-gcp-with-github-actions). In short:

Requirements: a GCP project with billing, `terraform`, `gcloud` with the
`gke-gcloud-auth-plugin` component, and `gcloud auth application-default login`.

```bash
cd infra/gcp
cp terraform.tfvars.example terraform.tfvars   # set project_id
terraform init
terraform apply                                # cluster, registry, Prometheus/Grafana (~15 min)
```

Once, connect GitHub to the project (values are not secrets):

```bash
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body "$(terraform output -raw github_workload_identity_provider)"
gh variable set GCP_SERVICE_ACCOUNT --body "$(terraform output -raw github_service_account)"
gh variable set GCP_PROJECT_ID --body <project_id>
gh variable set GCP_REGION --body europe-west1
gh variable set GCP_ZONE --body europe-west1-b
```

Then deploy the service: merge to `master`, or GitHub → Actions → **document-service** →
**Run workflow**.

```bash
gcloud container clusters get-credentials document-service --zone europe-west1-b --project <project_id>
kubectl -n documents get pods
make grafana       # http://localhost:3000, read-only, no login
make prometheus    # http://localhost:9090
```

Logs: GCP Console → Logging → Logs Explorer, query
`resource.labels.namespace_name="documents"`.

**Tear down:**

```bash
terraform destroy -target=google_container_cluster.main   # between sessions: removes what costs money
terraform destroy                                         # everything Terraform created
```

## CI/CD

| Trigger | What runs |
|---|---|
| Pull request | `go vet`, `go test -race`, `helm lint`, `terraform fmt -check`, `terraform validate`, and an integration test: the Compose stack plus `make smoke` |
| Merge to `master` | The same checks, then build and push both images tagged with the commit, `helm upgrade` on GKE, and `make smoke` against the deployed service |
| Failed deploy | Pods not ready in 5 minutes, or a failed smoke test: the previous release is restored automatically and the cluster state is printed in the log |
| Cluster being created or updated | The deploy waits up to 10 minutes for it to be `RUNNING` |
| Cluster destroyed | Images are still pushed; the deploy is skipped with a warning on the run |
| Manual: `load-test` | Runs Locust as a Job on the dedicated node and uploads the results; fails within 3 minutes if the pod cannot start |

GitHub logs in to GCP with **Workload Identity Federation**: no key is stored in GitHub, and only
workflows from this repository running on `master` can use the `github-deployer` service
account. It can push images to the `documents` registry only, and has
`roles/container.developer` on the cluster, which gives it full access to namespaced objects
(including Secrets) in every namespace, not only `documents`. Project, region and zone are
repository variables, so they are defined once for both workflows. Dependabot opens weekly PRs
for Go modules, Action versions and the Locust version in `loadtest/requirements.txt`; the
Locust image tag in `loadtest/job.yaml` is kept in step by hand.

Terraform runs from a workstation. In a team it would run from CI instead (plan on the pull
request, apply after approval, as Atlantis does), which needs a remote state bucket and a CI
identity allowed to manage the infrastructure.

## Load testing

The Locust test adds users in steps (default: 50 users every 30 s, up to 500), sends requests
back to back, and checks that every body matches its `Content-Type`.

Tables are generated with `python3 loadtest/summarize.py <results>`: one row per load step,
median of the per-second samples after the step has settled.

### Laptop (Docker Compose)

Service and dummy limited to 1 CPU each. Indicative only: Locust shares the same CPU [M1 Air Chiplet].

| Users | Requests/s | Failures/s | p50 | p95 | p99 |
|---|---|---|---|---|---|
| 50 | 1,307 | 2 | 17 ms | 74 ms | 210 ms |
| 100 | 2,165 | 2 | 40 ms | 100 ms | 150 ms |
| 150 | 1,991 | 2 | 58 ms | 150 ms | 300 ms |
| 200 | 2,410 | 2 | 72 ms | 175 ms | 260 ms |
| 250 | 2,311 | 91 | 96 ms | 245 ms | 360 ms |
| 300 | 2,407 | 211 | 110 ms | 250 ms | 440 ms |
| 350 | 2,622 | 494 | 110 ms | 280 ms | 2,400 ms |
| 400 | 2,142 | 480 | 150 ms | 345 ms | 3,200 ms |
| 450 | 2,638 | 984 | 130 ms | 430 ms | 2,400 ms |
| 500 | 865 | 388 | 400 ms | 2,900 ms | 3,600 ms |

Total: 629,068 requests, 83,248 failed (13.2%): 82,700 × `503` (shedding), 524 × `502`,
24 × `504`.

- Throughput stops growing at about 100 users (2,200 to 2,400 requests/s on 1 CPU). Past that,
  more users only add latency.
- From 250 users the service sheds load with fast `503`s instead of queueing.
- From 350 users dummy timeouts push p99 into seconds, and at 500 users the laptop setup
  collapses (Locust, service and dummy all compete for the same CPU).
- Profiling showed the service was CPU-bound (about 0.5 ms CPU per request against 0.2 ms for
  the dummy). Logging successes at `debug` and sizing the read buffer from `Content-Length`
  cut allocated bytes per upstream fetch by 39%.

### GKE, run 1: Locust sharing the application nodes

Runs 1 and 2 measured fixed capacity: autoscaling off, 2 service pods and 1 dummy. Because of
their results, the chart now defaults to an HPA (2 to 4 service pods) and 2 dummy replicas.

2 service pods and 1 dummy pod, each limited to 0.5 CPU, on 2 × `e2-standard-2`. Raw results:
[`loadtest/gke-results/run-1-shared-node.txt`](loadtest/gke-results/run-1-shared-node.txt).

| Users | Requests/s | Failures/s | p50 | p95 | p99 |
|---|---|---|---|---|---|
| 50 | 1,263 | 1 | 28 ms | 72 ms | 110 ms |
| 100 | 1,300 | 1 | 55 ms | 125 ms | 190 ms |
| 150 | 1,300 | 1 | 79 ms | 160 ms | 230 ms |
| 200 | 1,251 | 1 | 100 ms | 210 ms | 300 ms |
| 250 | 1,275 | 2 | 120 ms | 245 ms | 335 ms |
| 300 | 1,219 | 1 | 140 ms | 280 ms | 370 ms |
| 350 | 1,199 | 1 | 160 ms | 325 ms | 450 ms |
| 400 | 1,208 | 1 | 190 ms | 360 ms | 460 ms |
| 450 | 1,260 | 1 | 200 ms | 355 ms | 450 ms |
| 500 | 1,203 | 1 | 230 ms | 385 ms | 510 ms |

Total: 372,857 requests, 347 failed (0.09%), all `502` (three corrupt PDFs in a row, as
expected). No `503` or `504`.

Throughput was flat at about 1,250 requests/s from 50 users on. 
From Prometheus metrics, the service pods were CPU-bound at 0.5 CPU each, and the dummy was not the bottleneck. The second limit was the node running Locust, which was at 100% CPU. The service never received enough concurrent requests to shed load:

| Measurement during the test | Value |
|---|---|
| CPU of the node running Locust, one service pod and the dummy | 100% |
| CPU used by Locust | 1.04 cores |
| Service pod on the other node | 0.44 cores, throttled at its 0.5 CPU limit in 60% of periods |
| Dummy | 0.29 cores, not throttled |
| Maximum requests in flight per service pod | 89 (shedding starts at 200) |
| p99 latency measured by the service / by Locust | 223 ms / 510 ms |

**Conclusion:** this run mostly measured the load generator. Locust filled the node it shared
with the service and the dummy, so requests waited on the client side (about 300 ms of the p99
was spent outside the service), and the service never received enough concurrent requests to
shed load. The second limit was one service pod reaching its 0.5 CPU limit. The dummy was not
the bottleneck.

![Grafana during run 1](loadtest/gke-results/run-1-service-dashboard.png)

### GKE, run 2: Locust on its own node

Same service setup, but Locust runs on a dedicated `loadtest` node pool (`e2-standard-4`,
tainted so nothing else runs there). Raw results:
[`loadtest/gke-results/run-2-dedicated-node.txt`](loadtest/gke-results/run-2-dedicated-node.txt).

| Users | Requests/s | Failures/s | p50 | p95 | p99 |
|---|---|---|---|---|---|
| 50 | 2,151 | 2 | 11 ms | 76 ms | 110 ms |
| 100 | 2,011 | 3 | 46 ms | 110 ms | 180 ms |
| 150 | 2,054 | 2 | 66 ms | 160 ms | 220 ms |
| 200 | 2,078 | 3 | 91 ms | 200 ms | 285 ms |
| 250 | 2,162 | 2 | 100 ms | 210 ms | 310 ms |
| 300 | 2,100 | 3 | 120 ms | 275 ms | 380 ms |
| 350 | 2,170 | 2 | 145 ms | 300 ms | 410 ms |
| 400 | 2,148 | 5 | 180 ms | 340 ms | 460 ms |
| 450 | 2,143 | 30 | 200 ms | 390 ms | 530 ms |
| 500 | 2,184 | 116 | 210 ms | 420 ms | 590 ms |

Total: 636,850 requests, 5,870 failed (0.9%): 5,205 × `503` (load shedding) and 665 × `502`
(0.10%, three corrupt PDFs in a row). No `504`, no upstream timeouts.

| Measurement during the test | Run 1 | Run 2 |
|---|---|---|
| Throughput | ~1,250 requests/s | ~2,100 requests/s |
| Busiest node CPU | 100% | 75% |
| CPU used by Locust | 1.04 cores (shared node) | 1.49 cores (own 4-vCPU node) |
| Service pods | 0.35 and 0.44 cores | 0.49 cores each, throttled in 92% and 98% of periods |
| Dummy | 0.29 cores, not throttled | 0.48 cores, throttled in 65% of periods |
| Maximum requests in flight per pod | 89 | 200 (the shedding limit) |
| p99 at 500 users, service / Locust | 223 ms / 510 ms | 488 ms / 590 ms |

**Conclusion:** with the load generator out of the way, the service is the bottleneck, as it
should be in a capacity test:

- **Capacity:** about 2,100 requests/s for 2 pods with 0.5 CPU each, so about 2,100 requests/s
  per CPU (about 0.47 ms of CPU per request). This matches the laptop measurement of 2,200 to
  2,400 requests/s per CPU.
- **Where it breaks:** throughput is already at its ceiling with 50 users, because the pods hit
  their CPU limit. From there, more users only add queueing: p50 grows from 11 ms to 210 ms.
- **How it breaks:** at about 450 users each pod reaches 200 requests in flight and starts
  answering fast `503`s with `Retry-After`. p99 stays under 600 ms and nothing times out, which
  is the intended fail-safe behaviour.
- **Next bottleneck:** the dummy is close to its own CPU limit (throttled in 65% of periods).
  Scaling the service alone would soon be limited by the dummy, so both need to scale together.

![Grafana during run 2](loadtest/gke-results/run-2-service-dashboard.png)

CPU by namespace during run 2 (the `monitoring` namespace used about 0.1 cores):

![CPU by namespace during run 2](loadtest/gke-results/run-2-cpu-by-namespace.png)

The dedicated `loadtest` node pool next to the application nodes:

![GKE node pools](loadtest/gke-results/run-2-node-pools.png)


## Decisions and trade-offs

- **Cloud Logging for logs:** built into GKE, nothing extra to run. Loki would put logs next to
  metrics in Grafana, at the cost of two more components.
- **kube-prometheus-stack for metrics:** the standard way to run Prometheus and Grafana on
  Kubernetes; the operator lets the chart declare its own scrape config.
- **Zonal cluster, 2 small nodes, local Terraform state:** cheapest setup that works, kept
  simple on purpose.
- **Readiness does not depend on the dummy:** otherwise one upstream problem would remove every
  pod from the Service and turn errors into a full outage.
- **Load shedding at 200 in flight:** started as a guess from laptop numbers. GKE run 2 shows it
  works (fast `503`s from about 450 users, no timeouts). With about 1,050 requests/s per pod and
  a latency target of 100 ms, Little's law suggests about 100 in flight per pod, which would
  shed earlier and keep latency lower.
- **Locust on its own node:** the first GKE run measured the load generator, not the service.
  A dedicated, tainted node pool keeps the test honest.

## What I would improve for production

- Terraform state in a GCS bucket with locking, and `terraform plan` on pull requests in CI. Just like an Atlantis setup, but simpler.
- Alerting rules (error rate, latency SLO burn rate) and Alertmanager routing.
- A retry budget, so retries cannot amplify load when the dummy is overloaded.
- Least privilege for the deployer: a Kubernetes Role and RoleBinding limited to the
  `documents` namespace, with only `roles/container.clusterViewer` in IAM to fetch credentials.
- Tuning `MAX_IN_FLIGHT`, CPU limits and the HPA from measured GKE capacity, and scaling the
  dummy with the service.
- A staging environment and image vulnerability scanning in CI.
- Metrics stored outside the cluster (Google Managed Prometheus), so they outlive it; today
  they are lost when the cluster is destroyed.
