.PHONY: test-backend test-frontend test-e2e egress docker-smoke phase0

test-backend:
	cd backend && . .venv/bin/activate && pytest -q

test-frontend:
	cd frontend && npx vitest run

test-e2e:
	bash scripts/run_skeleton.sh

egress:
	bash scripts/egress_test.sh

docker-smoke:
	bash scripts/docker_smoke.sh

phase0: test-backend test-frontend test-e2e docker-smoke egress
	@echo "PHASE 0 DoD: all gates green"
