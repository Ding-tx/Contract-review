# 评测用合同文件

- 全部为**虚构**合同。可基于公开的合同示范文本改写，并人为植入风险点（每份 3–8 个）。
- 命名：`<类型>-<三位序号>[-说明].docx|pdf`，如 `purchase-001.docx`、`sales-amount-mismatch.docx`、`lease-scan-003.pdf`。
- 每份合同配一个 `<case_id>.parsed.json`：真实 MinerU 输出（有 GPU 时）或由 `scripts/make_fake_parsed.py`（CR-06 创建）从 docx 生成的等价结构。
- 扫描件样例：把 docx 打印为 PDF 后转图片再合成 PDF，模拟扫描。
- 评测与验收.md §5 用到的文件必须全部存在：purchase-001.docx、lease-scan-003.pdf、sales-amount-mismatch.docx、一份引用《合同法》的合同、一个加密 docx、一个 35MB pdf（后两者可由测试在运行时生成，不入库）。

## 当前样例（CR-07 / CR-09 生成）

本目录下 24 份合同全部由 `scripts/make_eval_contracts.py` 从 `../corpus/templates.yaml`（8 类合同模板及风险变体）和 `../corpus/cases.yaml`（每份样例的编号体系、格式、植入的风险）生成，**不要手改**，改模板或样例配置后重新生成：

```bash
uv run python scripts/make_eval_contracts.py            # 全量（pdf 需要本机 soffice、pdftoppm、pdfunite）
uv run python scripts/make_eval_contracts.py --no-pdf   # 只重写 docx 与数据集
uv run python scripts/make_eval_contracts.py --only purchase-001
```

- 8 类 × 3 份：purchase、sales、tech_service、lease、labor_outsourcing、nda、loan_guarantee、other。
- 18 份 docx、6 份 pdf（`lease-scan-003`、`labor_outsourcing-002` 为栅格化扫描件）。
- 6 种编号体系：第一条（款不编号）/ 第一条 +（一）/ 第1条 + 1）/ 1. + 1.1 / 一、+（一）/ 第一章 + 第一条。
- docx 的 parsed.json 加入了 MinerU 式噪声（拆段、全半角混用、丢空格）；pdf 的 parsed.json 每页带页眉、页脚、页码，扫描件的页眉页脚不标类型。
- 评测与验收 §5：UC1 `purchase-001.docx`、UC2 `lease-scan-003.pdf`、UC3 `sales-amount-mismatch.docx`、UC4 引用《合同法》的是 `purchase-002.docx` / `purchase-003.docx`。加密 docx 与 35MB pdf 由测试运行时生成。

生成器同时重写 `../segmentation.jsonl`（条款边界金标准按文档结构直接给出，不依赖切分实现）、`../classify.jsonl` 和 `../findings.jsonl`。findings 金标准由 AI 起草，`"reviewed": false`；人工审核通过的样例改为 `true`，评测报告按 `reviewed` 分组。重新生成时，`reviewed: true` 的记录原样保留，不会被覆盖；如果改动了已审核样例的模板，需要人工重新核对它的金标准。
