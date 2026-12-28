SHELL := /bin/bash

.PHONY: deploy foreground stop status test skills

deploy:
	./deploy.sh --skills

foreground:
	./deploy.sh --foreground

stop:
	./deploy.sh --stop

status:
	./deploy.sh --status

skills:
	./install-skills.sh --all

test:
	./.venv/bin/python -m pytest tests
