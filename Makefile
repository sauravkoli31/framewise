.PHONY: test-backend test-frontend test-e2e test-docker-config golden egress docker-smoke phase0 diagnose-clustering test-benchmarks bench-clustering bench-pipeline bench-models dev api worker web build-web export-openapi

test-backend:
	cd backend && . .venv/bin/activate && pytest -q

export-openapi:   # regenerate the committed root openapi.json from the live app schema
	cd backend && . .venv/bin/activate && python scripts/export_openapi.py

test-frontend:
	cd frontend && pnpm exec vitest run

test-e2e:
	bash scripts/run_skeleton.sh

test-docker-config:
	python3 scripts/test_docker_storage_config.py

golden:
	bash scripts/run_golden_path.sh

egress:
	bash scripts/egress_test.sh

docker-smoke:
	bash scripts/docker_smoke.sh

phase0: test-backend test-frontend test-e2e docker-smoke egress
	@echo "PHASE 0 DoD: all gates green"

diagnose-clustering:
	cd backend && . .venv/bin/activate && python -m framewise.faces.diagnostics

test-benchmarks:
	cd benchmarks && . ../backend/.venv/bin/activate && pytest -q

bench-clustering:
	cd benchmarks && . ../backend/.venv/bin/activate && python run_clustering.py

bench-pipeline:   # usage: make bench-pipeline VIDEO=/path/to/video.mov
	cd benchmarks && . ../backend/.venv/bin/activate && python run_pipeline.py $(VIDEO)

bench-models:   # usage: make bench-models MODELS=buffalo_l,buffalo_s DEVICES=cpu,gpu VIDEO=/path.mov LFW=1 LABELED_DIR=/dir ADAFACE_CKPT=/path.ckpt
	cd benchmarks && . ../backend/.venv/bin/activate && python run_models.py \
	  --models "$(or $(MODELS),buffalo_l,buffalo_s)" \
	  --devices "$(or $(DEVICES),cpu,gpu)" \
	  $(if $(VIDEO),--video $(VIDEO),) \
	  $(if $(LFW),--lfw,) \
	  $(if $(LABELED_DIR),--labeled-dir $(LABELED_DIR),) \
	  $(if $(ADAFACE_CKPT),--adaface-ckpt $(ADAFACE_CKPT),)

# --- Local dev: run the app -------------------------------------------------
# Quick start:  make dev   (API + worker + frontend together; Ctrl+C stops all)
# Or run each in its own terminal: make api / make worker / make web
# Backend targets load backend/.env (FRAMEWISE_DATABASE_URL, data dir, ML config).
# Override host/port:  make api API_HOST=0.0.0.0 API_PORT=8000
API_HOST ?= 127.0.0.1
API_PORT ?= 8000

api:   # backend API server (FastAPI/uvicorn) — also serves the built SPA at :8000
	cd backend && . .venv/bin/activate && set -a && . ./.env && set +a && \
	  python -m uvicorn framewise.api.app:create_app --factory --host $(API_HOST) --port $(API_PORT)

worker:   # background job worker (scan/probe/sample/detect/embed/recluster)
	cd backend && . .venv/bin/activate && set -a && . ./.env && set +a && \
	  python -m framewise.worker

web:   # frontend dev server (Vite, http://localhost:5173, proxies /api -> :8000)
	cd frontend && pnpm dev

build-web:   # production build of the SPA into frontend/dist (served by `make api` at :8000)
	cd frontend && pnpm build

dev:   # run API + worker + frontend concurrently; Ctrl+C stops all three
	@echo "Starting API (:$(API_PORT)) + worker + frontend (:5173) — Ctrl+C stops all"
	@trap 'kill 0' INT TERM EXIT; \
	  $(MAKE) api & \
	  $(MAKE) worker & \
	  $(MAKE) web & \
	  wait
