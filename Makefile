.PHONY: test-backend test-frontend test-e2e golden egress docker-smoke phase0 diagnose-clustering test-benchmarks bench-clustering bench-pipeline bench-models

test-backend:
	cd backend && . .venv/bin/activate && pytest -q

test-frontend:
	cd frontend && pnpm exec vitest run

test-e2e:
	bash scripts/run_skeleton.sh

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
