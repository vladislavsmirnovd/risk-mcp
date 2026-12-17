PY := .venv/bin/python
INSPECTOR := npx -y @modelcontextprotocol/inspector
.DEFAULT_GOAL := help
.PHONY: help setup artifacts serve-stdio serve-http inspect inspect-check test ask eval ablation score demo docker-build docker-run

help:
	@echo "setup         submodules, Python 3.11 venv, pinned dependencies"
	@echo "artifacts     check or copy the data and models built by the source projects"
	@echo "              CREDIT=/path FX=/path COMPLAINTS=/path  copy from existing checkouts"
	@echo "serve-stdio   MCP server over stdio (Claude Desktop, Claude Code)"
	@echo "serve-http    MCP server over Streamable HTTP, http://localhost:8000/mcp"
	@echo "inspect       open the MCP Inspector on the stdio server"
	@echo "inspect-check list tools, resources and prompts with the Inspector CLI over both transports"
	@echo "test          pytest"
	@echo "ask           ask the agent: make ask Q='What is the bad rate of grade C loans?' MODEL=qwen2.5:7b"
	@echo "eval          run the benchmark on every model in config.yaml, then score it"
	@echo "ablation      rerun the best local model with one-line tool descriptions, then score"
	@echo "score         rebuild the result tables from the saved traces"
	@echo "demo          record docs/demo.gif from a live agent run"
	@echo "docker-run    build the image and serve HTTP on port 8000"

setup:
	git submodule update --init
	@if command -v uv >/dev/null 2>&1; then \
		test -x $(PY) || uv venv --python 3.11 .venv; uv pip install --python $(PY) -r requirements.txt -e .; \
	else \
		test -x $(PY) || python3.11 -m venv .venv; $(PY) -m pip install -r requirements.txt -e .; \
	fi

artifacts:
	$(PY) scripts/copy_artifacts.py $(if $(CREDIT),--credit "$(CREDIT)") $(if $(FX),--fx "$(FX)") $(if $(COMPLAINTS),--complaints "$(COMPLAINTS)")

serve-stdio:
	@$(PY) -m risk_mcp.server

serve-http:
	$(PY) -m risk_mcp.server --transport http

inspect:
	$(INSPECTOR) $(PY) -m risk_mcp.server

inspect-check:
	INSPECTOR="$(INSPECTOR)" bash scripts/inspect_check.sh

test:
	$(PY) -m pytest

Q ?= What was the bad rate of grade C loans issued in 2014?
MODEL ?= qwen2.5:7b
ask:
	$(PY) -m risk_mcp.agent "$(Q)" --model $(MODEL)

eval:
	$(PY) eval/run_eval.py
	$(PY) eval/score.py

ablation:
	$(PY) eval/run_eval.py --ablation
	$(PY) eval/score.py

score:
	$(PY) eval/score.py

demo:
	$(PY) scripts/record_demo.py

docker-build:
	docker build -t risk-mcp .

docker-run: docker-build
	docker run --rm -p 127.0.0.1:8000:8000 risk-mcp
