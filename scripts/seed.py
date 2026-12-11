"""导入种子数据：执行 ``deploy/seed/<svc>/seed.py`` 的 ``main()``。

规则见 docs/03-部署规范.md §5：种子导入必须幂等。

用法：uv run python scripts/seed.py <服务目录名>
``main`` 可以是同步或 async 函数；返回非 0 整数视为失败。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_seed(service: str, root: Path = ROOT) -> int:
    """加载并执行种子入口，返回退出码。"""
    entry = root / "deploy" / "seed" / service / "seed.py"
    if not entry.is_file():
        print(f"没有种子入口：{entry.relative_to(root)}（约定 deploy/seed/<svc>/seed.py:main）")
        return 1
    spec = importlib.util.spec_from_file_location(f"adp_seed_{service.replace('-', '_')}", entry)
    if spec is None or spec.loader is None:
        print(f"无法加载 {entry}")
        return 1
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    main = getattr(module, "main", None)
    if not callable(main):
        print(f"{entry.relative_to(root)} 缺少 main()")
        return 1
    result = main()
    if inspect.isawaitable(result):
        result = asyncio.run(result)  # type: ignore[arg-type]
    code = result if isinstance(result, int) else 0
    print(f"种子导入 {service}：{'完成 ✅' if code == 0 else f'失败（{code}）'}")
    return code


def main(argv: list[str] | None = None) -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    return run_seed(args.service, args.root)


if __name__ == "__main__":
    sys.exit(main())
