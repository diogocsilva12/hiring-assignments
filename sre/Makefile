VENV    := loadtest/.venv
LOCUST  := $(VENV)/bin/locust
HOST    ?= http://localhost:8080
RESULTS := loadtest/results/$(shell date +%Y%m%d-%H%M%S)

# -- Unit tests --
.PHONY: test
test: 
	cd document-service && go vet ./... && go test -race ./...

# -- Local stack --
.PHONY: up
up: 
	docker compose up -d --build
	@echo "service    http://localhost:8080/1"
	@echo "prometheus http://localhost:9090"
	@echo "grafana    http://localhost:3000"

.PHONY: down
down:
	docker compose down
	
# -- Smoke test: send 50 requests and fail on any non-200 or unexpected type --
# A 502 is retried once: the dummy returns three corrupt PDFs in a row for about 0.1% of
# requests, which would otherwise fail about 5% of runs and roll back a healthy deploy.
.PHONY: smoke
smoke:
	@echo "Running smoke test..."
	@for i in $$(seq 1 50); do \
	  out=$$(curl -s -o /dev/null -w '%{http_code} %{content_type}' $(HOST)/$$i); \
	  case "$$out" in "502 "*) echo "retry /$$i after: $$out"; \
	    out=$$(curl -s -o /dev/null -w '%{http_code} %{content_type}' $(HOST)/$$i);; esac; \
	  case "$$out" in "200 image/png"|"200 application/pdf") ;; \
	  *) echo "FAIL /$$i: $$out"; exit 1;; esac; \
	done; echo "smoke OK: 50/50 valid documents"

$(LOCUST): loadtest/requirements.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q -r loadtest/requirements.txt
	@touch $(LOCUST)

# -- Load Test --
.PHONY: load
load: $(LOCUST)
	mkdir -p $(RESULTS)
	$(LOCUST) -f loadtest/locustfile.py --host $(HOST) --headless --processes -1 \
	  --csv $(RESULTS)/stats --csv-full-history --html $(RESULTS)/report.html
	@echo "report: $(RESULTS)/report.html"
	@echo "stats: $(RESULTS)/stats_stats.csv"
	@echo "Load test completed."

.PHONY: load-ui
load-ui: $(LOCUST)
	$(LOCUST) -f loadtest/locustfile.py --host $(HOST) --processes -1

# -- GKE dashboards (needs: gcloud container clusters get-credentials ...) --
.PHONY: grafana
grafana:
	@echo "Grafana on http://localhost:3000 (no login needed, read-only). Ctrl+C to stop."
	kubectl -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80

.PHONY: prometheus
prometheus:
	@echo "Prometheus on http://localhost:9090. Ctrl+C to stop."
	kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090:9090
