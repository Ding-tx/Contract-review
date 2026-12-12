"""scripts/{wait_healthy,seed,contract_test,check_compose}.py 的单测（纯函数部分 + CLI）。"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"script_{name}", REPO_ROOT / "scripts" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


wait_healthy = _load("wait_healthy")
seed = _load("seed")
contract_test = _load("contract_test")
check_compose = _load("check_compose")


# ---------------------------------------------------------------- wait_healthy

CONFIG = {
    "services": {
        "postgres": {"restart": "unless-stopped", "healthcheck": {"test": ["CMD", "x"]}},
        "minio-init": {"restart": "no"},
        "plain": {"restart": "always"},
    }
}


def test_wait_healthy_all_ready() -> None:
    specs = wait_healthy.specs_from_config(CONFIG)
    rows = [
        {"Service": "postgres", "State": "running", "Health": "healthy"},
        {"Service": "minio-init", "State": "exited", "ExitCode": 0},
        {"Service": "plain", "State": "running", "Health": ""},
    ]
    ready, pending, failed = wait_healthy.evaluate(specs, rows)
    assert (sorted(ready), pending, failed) == (["minio-init", "plain", "postgres"], [], [])


def test_wait_healthy_pending_and_failed() -> None:
    specs = wait_healthy.specs_from_config(CONFIG)
    rows = [
        {"Service": "postgres", "State": "running", "Health": "starting"},
        {"Service": "minio-init", "State": "exited", "ExitCode": 1},
    ]
    ready, pending, failed = wait_healthy.evaluate(specs, rows)
    assert ready == []
    assert sorted(pending) == ["plain", "postgres"]
    assert failed == ["minio-init"]


def test_wait_healthy_long_running_exited_is_failure() -> None:
    specs = wait_healthy.specs_from_config(CONFIG)
    rows = [{"Service": "postgres", "State": "exited", "ExitCode": 0, "Health": ""}]
    assert wait_healthy.evaluate(specs, rows)[2] == ["postgres"]


def test_parse_ps_formats() -> None:
    assert wait_healthy.parse_ps('[{"Service": "a"}]') == [{"Service": "a"}]
    assert wait_healthy.parse_ps('{"Service": "a"}\n{"Service": "b"}\n') == [
        {"Service": "a"},
        {"Service": "b"},
    ]
    assert wait_healthy.parse_ps("") == []


# ---------------------------------------------------------------- seed


def test_seed_runs_sync_and_async_main(tmp_path: Path) -> None:
    d = tmp_path / "deploy" / "seed" / "svc-a"
    d.mkdir(parents=True)
    marker = tmp_path / "done.txt"
    (d / "seed.py").write_text(
        f"def main():\n    open({str(marker)!r}, 'a').write('x')\n", encoding="utf-8"
    )
    assert seed.run_seed("svc-a", tmp_path) == 0
    assert seed.run_seed("svc-a", tmp_path) == 0
    assert marker.read_text() == "xx"

    d2 = tmp_path / "deploy" / "seed" / "svc-b"
    d2.mkdir(parents=True)
    (d2 / "seed.py").write_text("async def main():\n    return 3\n", encoding="utf-8")
    assert seed.run_seed("svc-b", tmp_path) == 3


def test_seed_missing_entry(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert seed.run_seed("nope", tmp_path) == 1
    assert "没有种子入口" in capsys.readouterr().out


# ---------------------------------------------------------------- contract_test

CONTRACT: dict[str, Any] = {
    "paths": {
        "/api/v1/auth/login": {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["username", "password"],
                                "properties": {
                                    "username": {"type": "string"},
                                    "password": {"type": "string"},
                                },
                            }
                        }
                    }
                },
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "allOf": [
                                        {"$ref": "#/components/schemas/Envelope"},
                                        {
                                            "type": "object",
                                            "properties": {
                                                "data": {
                                                    "type": "object",
                                                    "required": ["access_token", "expires_in"],
                                                    "properties": {
                                                        "access_token": {"type": "string"},
                                                        "expires_in": {"type": "integer"},
                                                    },
                                                }
                                            },
                                        },
                                    ]
                                }
                            }
                        }
                    }
                },
            }
        },
        "/api/v1/items": {"get": {"responses": {"200": {"description": "ok"}}}},
    },
    "components": {
        "schemas": {
            "Envelope": {
                "type": "object",
                "required": ["code", "message", "trace_id"],
                "properties": {
                    "code": {"type": "integer"},
                    "message": {"type": "string"},
                    "trace_id": {"type": "string"},
                },
            }
        }
    },
}


def _impl(expires_type: str = "integer", with_items: bool = True) -> dict[str, Any]:
    paths: dict[str, Any] = {
        "/api/v1/auth/login": {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/LoginRequest"}
                        }
                    }
                },
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/LoginEnvelope"}
                            }
                        }
                    }
                },
            }
        },
    }
    if with_items:
        paths["/api/v1/items"] = {"get": {"responses": {"200": {}}}}
    return {
        "paths": paths,
        "components": {
            "schemas": {
                "LoginRequest": {
                    "type": "object",
                    "required": ["username", "password"],
                    "properties": {"username": {"type": "string"}, "password": {"type": "string"}},
                },
                "LoginData": {
                    "type": "object",
                    "properties": {
                        "access_token": {"type": "string"},
                        "expires_in": {"type": expires_type},
                    },
                },
                "LoginEnvelope": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "integer"},
                        "message": {"type": "string"},
                        "trace_id": {"type": "string"},
                        "data": {
                            "anyOf": [{"$ref": "#/components/schemas/LoginData"}, {"type": "null"}]
                        },
                    },
                },
            }
        },
    }


def test_contract_diff_passes_for_matching_impl() -> None:
    assert contract_test.diff_openapi(CONTRACT, _impl()) == []


def test_contract_diff_reports_missing_route_and_type_mismatch() -> None:
    problems = contract_test.diff_openapi(CONTRACT, _impl(expires_type="string", with_items=False))
    assert "GET /api/v1/items：实现中不存在" in problems
    assert any("data.expires_in：类型不一致" in p for p in problems)


def test_contract_diff_reports_missing_required_field() -> None:
    impl = _impl()
    del impl["components"]["schemas"]["LoginEnvelope"]["properties"]["trace_id"]
    problems = contract_test.diff_openapi(CONTRACT, impl)
    assert problems == ["POST /api/v1/auth/login 200 响应.trace_id：实现中缺少（契约 required）"]


def test_contract_test_no_services(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "services").mkdir()
    assert contract_test.main(["--root", str(tmp_path)]) == 0
    assert "无服务" in capsys.readouterr().out


# ---------------------------------------------------------------- check_compose


def test_check_compose_repo_file_passes() -> None:
    assert check_compose.check(REPO_ROOT / "deploy" / "docker-compose.yml") == []


def test_check_compose_detects_root_and_missing_healthcheck(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile.root").write_text("FROM python:3.12-slim\n")
    (tmp_path / "Dockerfile.ok").write_text("FROM python:3.12-slim\nUSER app\n")
    (tmp_path / "compose.yml").write_text(
        json.dumps(
            {
                "services": {
                    "api": {
                        "build": {"context": ".", "dockerfile": "Dockerfile.root"},
                        "restart": "always",
                        "healthcheck": {"test": ["CMD", "true"]},
                    },
                    "worker": {
                        "build": {"context": ".", "dockerfile": "Dockerfile.ok"},
                        "restart": "unless-stopped",
                    },
                    "job": {
                        "build": {"context": ".", "dockerfile": "Dockerfile.root"},
                        "user": "10001",
                        "restart": "no",
                    },
                }
            }
        )
    )
    problems = check_compose.check(tmp_path / "compose.yml")
    assert problems == [
        "api：自建镜像以 root 运行（compose 与 Dockerfile 都没指定非 root）",
        "worker：长期运行服务缺少 healthcheck",
    ]


def test_contract_compare_handles_self_referencing_schema() -> None:
    node = {
        "type": "object",
        "required": ["id", "children"],
        "properties": {
            "id": {"type": "string"},
            "children": {"type": "array", "items": {"$ref": "#/components/schemas/Node"}},
        },
    }
    doc = {"components": {"schemas": {"Node": node}}}
    ref = {"$ref": "#/components/schemas/Node"}
    assert contract_test.compare_schema("n", ref, ref, doc, doc) == []
    broken = {
        "components": {"schemas": {"Node": {**node, "properties": {"id": {"type": "integer"}}}}}
    }
    problems = contract_test.compare_schema("n", ref, ref, doc, broken)
    assert any("children" in p for p in problems) and any("类型不一致" in p for p in problems)
