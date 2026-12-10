# 评测用合同文件

- 全部为**虚构**合同。可基于公开的合同示范文本改写，并人为植入风险点（每份 3–8 个）。
- 命名：`<类型>-<三位序号>[-说明].docx|pdf`，如 `purchase-001.docx`、`sales-amount-mismatch.docx`、`lease-scan-003.pdf`。
- 每份合同配一个 `<case_id>.parsed.json`：真实 MinerU 输出（有 GPU 时）或由 `scripts/make_fake_parsed.py`（CR-06 创建）从 docx 生成的等价结构。
- 扫描件样例：把 docx 打印为 PDF 后转图片再合成 PDF，模拟扫描。
- 评测与验收.md §5 用到的文件必须全部存在：purchase-001.docx、lease-scan-003.pdf、sales-amount-mismatch.docx、一份引用《合同法》的合同、一个加密 docx、一个 35MB pdf（后两者可由测试在运行时生成，不入库）。
