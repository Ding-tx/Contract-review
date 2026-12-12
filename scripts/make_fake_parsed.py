"""从 docx 生成 MinerU content_list 格式的 ``<case_id>.parsed.json``（CR-06）。

用法：``uv run python scripts/make_fake_parsed.py evals/contract-review/files/<case_id>.docx``
默认写到 docx 同目录；``--out`` 指定输出文件（只处理一个输入时）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from contract_review.infra.docx_content import docx_to_content_list


def write_parsed(docx: Path, out: Path | None = None) -> Path:
    """生成并写出 parsed.json，返回输出路径。"""
    target = out or docx.with_name(f"{docx.stem}.parsed.json")
    items = docx_to_content_list(docx.read_bytes())
    target.write_text(json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docx", nargs="+", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.out and len(args.docx) > 1:
        parser.error("--out 只能用于单个输入")
    for path in args.docx:
        if path.suffix.lower() != ".docx":
            print(f"跳过非 docx：{path}", file=sys.stderr)
            continue
        print(write_parsed(path, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
