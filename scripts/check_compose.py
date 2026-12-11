"""静态检查 compose（docs/03-部署规范.md §3 §8）。

- 自建服务（有 build）必须以非 root 运行：compose 中 ``user`` 不是 root / 0，
  或其 Dockerfile 最后一个 ``USER`` 不是 root；
- 长期服务（restart 不是 "no"）必须有 healthcheck。

用法：uv run python scripts/check_compose.py [--compose deploy/docker-compose.yml]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
_ROOT_USERS = {"", "0", "root", "0:0", "root:root"}


def dockerfile_user(path: Path) -> str:
    """Dockerfile 中最后一个 USER 指令的值（没有则为空串，即 root）。"""
    users = re.findall(r"^\s*USER\s+(\S+)", path.read_text(encoding="utf-8"), flags=re.M)
    return users[-1] if users else ""


def check(compose_path: Path) -> list[str]:
    """返回问题列表。"""
    data: dict[str, Any] = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for name, svc in sorted((data.get("services") or {}).items()):
        build = svc.get("build")
        if build:
            user = str(svc.get("user", "")).strip()
            if user in _ROOT_USERS:
                context = compose_path.parent / (
                    build.get("context", ".") if isinstance(build, dict) else str(build)
                )
                dockerfile = context / (
                    build.get("dockerfile", "Dockerfile")
                    if isinstance(build, dict)
                    else "Dockerfile"
                )
                if not dockerfile.is_file() or dockerfile_user(dockerfile) in _ROOT_USERS:
                    problems.append(
                        f"{name}：自建镜像以 root 运行（compose 与 Dockerfile 都没指定非 root）"
                    )
        restart = str(svc.get("restart", "no"))
        long_running = restart != "no"
        if long_running and not svc.get("healthcheck"):
            problems.append(f"{name}：长期运行服务缺少 healthcheck")
    return problems


def main(argv: list[str] | None = None) -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose", type=Path, default=ROOT / "deploy" / "docker-compose.yml")
    args = parser.parse_args(argv)
    problems = check(args.compose)
    if problems:
        print("compose 检查未通过：")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("compose 检查通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
