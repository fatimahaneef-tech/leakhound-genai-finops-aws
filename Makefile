.PHONY: help install test lint demo shots tf-init tf-plan deploy run-now destroy

TF := terraform -chdir=infra/terraform

help:            ## Show commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

install:         ## Install dev tools
	pip install -r requirements-dev.txt

test:            ## Run 19 tests against a simulated AWS account
	pytest -q

lint:            ## Lint and format check
	ruff check src tests demo && ruff format --check src tests demo

demo:            ## Full run on a simulated account, no AWS needed (writes demo/output/report.html)
	python demo/run_demo.py

tf-init:         ## terraform init with your state bucket (envs/backend.hcl)
	$(TF) init -backend-config=envs/backend.hcl

tf-plan:         ## Plan with envs/dev.tfvars
	$(TF) plan -var-file=envs/dev.tfvars

deploy:          ## Deploy to your AWS account
	$(TF) apply -var-file=envs/dev.tfvars

run-now:         ## Run one scan now instead of waiting for the schedule
	aws lambda invoke --function-name leakhound-scanner --cli-read-timeout 900 out.json && cat out.json

destroy:         ## Remove everything LeakHound created
	$(TF) destroy -var-file=envs/dev.tfvars
