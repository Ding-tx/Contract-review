SHELL := /bin/bash
PROFILE ?= infra
S ?=
P ?=
SUBSET ?=
COMPOSE := docker compose -f deploy/docker-compose.yml --env-file .env
# pytest 退出码 5 = 没有收集到测试（空仓库阶段），视为通过
PYTEST := bash -c 'uv run pytest "$$@"; rc=$$?; [ $$rc -eq 5 ] && exit 0 || exit $$rc' --

.PHONY: help setup up down restart logs ps build migrate seed test-fast test lint fmt contract-test eval clean nuke

help:             ## 列出所有命令
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/\t/'

setup:            ## 安装依赖与 git 钩子
	uv sync --all-packages
	uv run pre-commit install

up:               ## make up PROFILE=infra|app|models|observability|all
	@test -f .env || (echo "缺少 .env：先执行 cp .env.example .env" && exit 1)
	uv run python scripts/check_env.py
	$(COMPOSE) --profile $(PROFILE) up -d --build
	uv run python scripts/wait_healthy.py --profile $(PROFILE) --timeout 300

down:             ## 停止所有容器（保留数据卷）
	$(COMPOSE) --profile all down

restart: down up

logs:             ## make logs S=<compose 服务名>
	$(COMPOSE) --profile all logs -f --tail=200 $(S)

ps:
	$(COMPOSE) --profile all ps

build:
	$(COMPOSE) --profile $(PROFILE) build

migrate:          ## make migrate S=<服务目录名>（本机执行，需 infra 已启动）
	cd services/$(S) && uv run alembic upgrade head

seed:             ## make seed S=<服务目录名>（幂等）
	uv run python scripts/seed.py $(S)

test-fast:        ## 单元测试（不依赖 Docker / 模型）
	$(PYTEST) -q -x --no-header -m "not integration and not eval"

test:             ## 单元 + 集成（需要 make up PROFILE=infra）
	$(PYTEST) -q -m "not eval" --cov=packages --cov=services --cov-report=term-missing:skip-covered

lint:             ## ruff + mypy + import-linter
	uv run ruff check .
	uv run ruff format --check .
	@dirs=$$(ls -d packages services 2>/dev/null | tr '\n' ' '); \
	  if [ -n "$$dirs" ]; then uv run mypy $$dirs; else echo "skip mypy（尚无代码）"; fi
	@if [ -d packages/core/src/adp_core ]; then uv run lint-imports; else echo "skip lint-imports（共享包尚未创建）"; fi

fmt:
	uv run ruff check --fix .
	uv run ruff format .

contract-test:    ## 实现与 contracts/ 静态比对
	uv run python scripts/contract_test.py

eval:             ## make eval P=<项目> [SUBSET=<子集>]
	uv run python -m adp_eval_kit.cli run --project $(P) $(if $(SUBSET),--subset $(SUBSET),) --out reports/$(P)

clean:            ## 删除容器与缓存，保留数据卷
	$(COMPOSE) --profile all down --remove-orphans
	find . -name "__pycache__" -type d -prune -exec rm -rf {} +

nuke:             ## 删除数据卷（AI 禁止调用）
	@read -p "将删除所有数据卷，输入 yes 确认: " ans && [ "$$ans" = "yes" ]
	$(COMPOSE) --profile all down -v
