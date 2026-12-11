"""检查所有 Settings 字段是否都出现在 .env.example 中（docs/02-工程规范.md §4，CI 执行）。

用法：uv run python scripts/check_env_example.py [--example .env.example]
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from adp_core.settings import all_settings_classes, missing_from_env_example, read_env_file

ROOT = Path(__file__).resolve().parent.parent


def import_service_settings(root: Path = ROOT) -> list[str]:
    """导入 services/*/src/<pkg>/settings.py，使其中的 Settings 子类被发现。"""
    imported: list[str] = []
    for settings_py in sorted(root.glob("services/*/src/*/settings.py")):
        module = f"{settings_py.parent.name}.settings"
        importlib.import_module(module)
        imported.append(module)
    return imported


def main(argv: list[str] | None = None) -> int:
    """入口：有缺失返回 1。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--example", type=Path, default=ROOT / ".env.example")
    args = parser.parse_args(argv)

    import_service_settings()
    missing = missing_from_env_example(all_settings_classes(), read_env_file(args.example))
    if missing:
        print(f"{args.example} 缺少以下配置（Settings 中已声明）：")
        for item in missing:
            print(f"  - {item}")
        return 1
    print(f"{args.example} 覆盖全部 Settings 字段 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
