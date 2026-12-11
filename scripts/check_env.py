"""启动前检查 .env：ENV=prod 且仍有 change-me 占位值时退出码 1（docs/03-部署规范.md §6）。

用法：uv run python scripts/check_env.py [--env-file .env]
与 docker compose 一致，同名的 shell 环境变量优先于 .env 中的值。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from adp_core.settings import INSECURE_PLACEHOLDER, insecure_prod_values, read_env_file


def main(argv: list[str] | None = None) -> int:
    """入口：prod 下存在占位值返回 1。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args(argv)

    if not args.env_file.exists():
        print(f"缺少 {args.env_file}：先执行 cp .env.example .env")
        return 1
    env = read_env_file(args.env_file)
    for key in [*env, "ENV"]:
        if key in os.environ:
            env[key] = os.environ[key]

    bad = insecure_prod_values(env)
    if bad:
        print(f"ENV=prod 时以下变量仍含占位值 {INSECURE_PLACEHOLDER!r}，拒绝启动：")
        for key in bad:
            print(f"  - {key}")
        return 1
    print(f"环境检查通过（ENV={env.get('ENV', '') or '未设置'}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
