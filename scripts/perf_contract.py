"""端到端性能测试（CR-24，PRD AC1）：并发提交审查任务，统计完成时间 P50 / P95。

默认以 ``evals/contract-review/files/purchase-001.docx`` 为底稿，在"其他"条款前插入虚构的
补充条款并分页，生成约 20 页的样例（每个任务追加随机编号，避免上传去重）；
经 API 登录 → 上传 → 创建任务 → 轮询至结束，耗时从上传开始计到任务进入终态。

用法（需 ``make up PROFILE=app`` 且已配置模型端点）::

    uv run python scripts/perf_contract.py --base-url http://localhost:8101 \\
        --username admin --password '<ADP_BOOTSTRAP_ADMIN_PASSWORD>' [--tasks 5] [--pages 20]

输出 JSON 报告（P50 / P95 / 每个任务的状态与耗时）；任一任务未成功或 P95 超过
``--p95-limit``（默认 300 秒，AC1）时退出码为 1。结果连同环境（GPU 型号或 remote 端点）写入
docs/PROGRESS.md。
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
from docx import Document
from docx.enum.text import WD_BREAK

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = ROOT / "evals" / "contract-review" / "files" / "purchase-001.docx"
TERMINAL = {"succeeded", "failed", "cancelled"}
_DIGITS = "零一二三四五六七八九"
_TOPICS = [
    "质量保证",
    "包装与运输",
    "验收标准与程序",
    "知识产权",
    "保密义务",
    "不可抗力",
    "通知与送达",
    "售后服务",
    "发票与税费",
    "合同变更",
    "合同解除",
    "转让与分包",
    "廉洁条款",
    "数据与信息安全",
    "保险",
    "安全生产与环保",
    "履约保证",
    "检验与复检",
    "所有权与风险转移",
    "反商业贿赂",
]
# 虚构的通用条款句式，只用于撑起篇幅（不含真实当事人信息）。
_SENTENCES = [
    "双方应本着诚实信用原则履行本条约定的各项义务，任何一方不得以口头承诺变更书面约定。",
    "一方需要另一方配合的，应提前五个工作日书面通知，另一方无正当理由不得拒绝。",
    "因一方违反本条约定给另一方造成损失的，违约方应赔偿守约方因此遭受的直接损失。",
    "本条所称工作日不含国家法定节假日，期限届满日为节假日的顺延至其后第一个工作日。",
    "双方确认本条约定的标准为最低要求，国家标准或行业标准高于本条约定的，从其规定。",
    "履行过程中形成的往来函件、会议纪要经双方授权代表签字后，作为本合同的组成部分。",
    "任何一方发现可能影响履行的情况，应在知悉后两个工作日内告知另一方并提出处理方案。",
    "本条约定的义务不因合同终止而免除，相关条款在合同终止后继续有效直至义务履行完毕。",
]


def _cn(n: int) -> str:
    """1 到 99 的中文数字（十一、二十、三十五）。"""
    tens, ones = divmod(n, 10)
    if tens == 0:
        return _DIGITS[ones]
    head = "" if tens == 1 else _DIGITS[tens]
    return head + "十" + (_DIGITS[ones] if ones else "")


def make_sample(pages: int = 20, base: Path = DEFAULT_BASE, marker: str = "") -> bytes:
    """在"其他"条款前插入 ``pages - 2`` 条分页的补充条款，"其他"条款顺延编号。

    LibreOffice 渲染约 ``pages`` 页（底稿约 1.5 页）。
    """
    doc = Document(str(base))
    paragraphs = doc.paragraphs
    anchor = next(p for p in paragraphs if p.text.strip().endswith("其他"))
    first_no = sum(1 for p in paragraphs if p.text.startswith("第") and "条" in p.text[:5])
    for i in range(pages - 2):
        no = first_no + i
        heading = anchor.insert_paragraph_before(f"第{_cn(no)}条 {_TOPICS[i % len(_TOPICS)]}")
        heading.style = anchor.style
        for j in range(4):
            body = " ".join(_SENTENCES[(i + j + k) % len(_SENTENCES)] for k in range(6))
            anchor.insert_paragraph_before(f"{j + 1}. {body}")
        last = anchor.insert_paragraph_before("本条未尽事宜，按本合同其他条款及相关法律规定执行。")
        last.add_run().add_break(WD_BREAK.PAGE)
    total = first_no + pages - 2
    for run in anchor.runs:
        run.text = ""
    if anchor.runs:
        anchor.runs[0].text = f"第{_cn(total)}条 其他"
    else:
        anchor.add_run(f"第{_cn(total)}条 其他")
    if marker:
        doc.add_paragraph(f"备注：性能测试编号 {marker}")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def percentile(values: list[float], pct: float) -> float:
    """最近秩法百分位（P95 取第 ceil(0.95 n) 个）。"""
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass
class TaskResult:
    """单个任务的结果。"""

    index: int
    task_id: str | None
    status: str
    seconds: float
    error_code: int | None = None


async def _run_one(
    client: httpx.AsyncClient,
    index: int,
    sample: bytes,
    *,
    poll_s: float,
    timeout_s: float,
    sleep: Callable[[float], Awaitable[None]],
    clock: Callable[[], float],
) -> TaskResult:
    started = clock()
    up = await client.post("/api/v1/contracts", files={"file": (f"perf-{index}.docx", sample)})
    up.raise_for_status()
    contract_id = up.json()["data"]["id"]
    created = await client.post("/api/v1/reviews", json={"contract_id": contract_id})
    created.raise_for_status()
    task_id = created.json()["data"]["id"]
    while True:
        task = (await client.get(f"/api/v1/reviews/{task_id}")).json()["data"]
        elapsed = clock() - started
        if task["status"] in TERMINAL:
            return TaskResult(index, task_id, task["status"], elapsed, task.get("error_code"))
        if elapsed > timeout_s:
            return TaskResult(index, task_id, "timeout", elapsed)
        await sleep(poll_s)


async def run(
    base_url: str,
    username: str,
    password: str,
    *,
    tasks: int = 5,
    pages: int = 20,
    poll_s: float = 2.0,
    timeout_s: float = 900.0,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """并发提交 ``tasks`` 个任务，返回报告。``transport`` / ``sleep`` / ``clock`` 供测试注入。"""
    async with httpx.AsyncClient(base_url=base_url, timeout=60, transport=transport) as client:
        login = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
        login.raise_for_status()
        client.headers["Authorization"] = f"Bearer {login.json()['data']['access_token']}"
        samples = [make_sample(pages, marker=uuid.uuid4().hex) for _ in range(tasks)]
        results = await asyncio.gather(
            *(
                _run_one(client, i, s, poll_s=poll_s, timeout_s=timeout_s, sleep=sleep, clock=clock)
                for i, s in enumerate(samples)
            )
        )
    durations = [r.seconds for r in results]
    return {
        "tasks": tasks,
        "pages": pages,
        "sample_bytes": len(samples[0]) if samples else 0,
        "succeeded": sum(r.status == "succeeded" for r in results),
        "p50_s": round(percentile(durations, 50), 1),
        "p95_s": round(percentile(durations, 95), 1),
        "max_s": round(max(durations), 1) if durations else math.nan,
        "results": [asdict(r) for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    """CLI 入口。"""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--base-url", default="http://localhost:8101")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--tasks", type=int, default=5)
    parser.add_argument("--pages", type=int, default=20)
    parser.add_argument("--poll", type=float, default=2.0, help="轮询间隔（秒）")
    parser.add_argument("--timeout", type=float, default=900.0, help="单任务超时（秒）")
    parser.add_argument("--p95-limit", type=float, default=300.0, help="AC1 阈值（秒）")
    parser.add_argument("--save-sample", type=Path, help="只生成样例 docx 到该路径并退出")
    args = parser.parse_args(argv)
    if args.save_sample:
        args.save_sample.write_bytes(make_sample(args.pages))
        print(f"已生成 {args.save_sample}")
        return 0
    report = asyncio.run(
        run(
            args.base_url,
            args.username,
            args.password,
            tasks=args.tasks,
            pages=args.pages,
            poll_s=args.poll,
            timeout_s=args.timeout,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = report["succeeded"] == args.tasks and report["p95_s"] <= args.p95_limit
    print("AC1 ✅" if ok else "AC1 ❌（有任务未成功或 P95 超过阈值）", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
