"""等待 compose 服务就绪（docs/03-部署规范.md §3）。

长期服务（restart 不是 "no"）需要 healthy（没有 healthcheck 时需要 running）；一次性服务
（restart: "no"）需要以退出码 0 结束。一次性服务非 0 退出立即失败；超时（默认 300 秒）
打印未就绪服务最后 50 行日志并退出 1。

用法：uv run python scripts/wait_healthy.py --profile infra [--timeout 300]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "-f", str(ROOT / "deploy/docker-compose.yml")]


@dataclass(frozen=True)
class ServiceSpec:
    """compose 中一个服务的就绪要求。"""

    name: str
    one_shot: bool
    has_healthcheck: bool


def specs_from_config(config: dict[str, Any]) -> list[ServiceSpec]:
    """从 ``docker compose config --format json`` 的结果得到就绪要求。"""
    specs = []
    for name, svc in sorted(config.get("services", {}).items()):
        restart = str(svc.get("restart", "no"))
        hc = svc.get("healthcheck") or {}
        specs.append(
            ServiceSpec(
                name=name,
                one_shot=restart == "no" and not hc,
                has_healthcheck=bool(hc) and not hc.get("disable", False),
            )
        )
    return specs


def evaluate(
    specs: list[ServiceSpec], rows: list[dict[str, Any]]
) -> tuple[list[str], list[str], list[str]]:
    """根据 ``docker compose ps -a --format json`` 的行，返回 (就绪, 等待中, 失败)。"""
    by_service = {str(r.get("Service")): r for r in rows}
    ready: list[str] = []
    pending: list[str] = []
    failed: list[str] = []
    for spec in specs:
        row = by_service.get(spec.name)
        if row is None:
            pending.append(spec.name)
            continue
        state = str(row.get("State", "")).lower()
        health = str(row.get("Health", "")).lower()
        if spec.one_shot:
            if state == "exited":
                (ready if int(row.get("ExitCode", 1)) == 0 else failed).append(spec.name)
            else:
                pending.append(spec.name)
        elif state in ("exited", "dead"):
            failed.append(spec.name)
        elif spec.has_healthcheck:
            if health == "healthy":
                ready.append(spec.name)
            elif health == "unhealthy":
                pending.append(spec.name)  # 可能仍在重试，超时后判定
            else:
                pending.append(spec.name)
        else:
            (ready if state == "running" else pending).append(spec.name)
    return ready, pending, failed


def parse_ps(output: str) -> list[dict[str, Any]]:
    """兼容 compose 输出 JSON 数组或每行一个对象。"""
    text = output.strip()
    if not text:
        return []
    if text.startswith("["):
        rows: list[dict[str, Any]] = json.loads(text)
        return rows
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _compose(args: list[str], env_file: Path, profile: str) -> str:
    cmd = [*COMPOSE, "--env-file", str(env_file), "--profile", profile, *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def main(argv: list[str] | None = None) -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="infra")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--interval", type=float, default=3)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args(argv)

    specs = specs_from_config(
        json.loads(_compose(["config", "--format", "json"], args.env_file, args.profile))
    )
    deadline = time.monotonic() + args.timeout
    pending: list[str] = [s.name for s in specs]
    failed: list[str] = []
    while time.monotonic() < deadline:
        rows = parse_ps(_compose(["ps", "-a", "--format", "json"], args.env_file, args.profile))
        ready, pending, failed = evaluate(specs, rows)
        print(f"就绪 {len(ready)}/{len(specs)}：等待 {pending or '无'}")
        if failed or not pending:
            break
        time.sleep(args.interval)

    bad = failed or pending
    if not bad:
        print(f"profile={args.profile} 全部就绪 ✅")
        return 0
    reason = "失败" if failed else f"{args.timeout:.0f} 秒内未就绪"
    print(f"以下服务{reason}：{', '.join(bad)}")
    for name in bad:
        print(f"----- {name} 最后 50 行日志 -----")
        logs = subprocess.run(
            [
                *COMPOSE,
                "--env-file",
                str(args.env_file),
                "--profile",
                args.profile,
                "logs",
                "--no-color",
                "--tail",
                "50",
                name,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        print(logs.stdout + logs.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
