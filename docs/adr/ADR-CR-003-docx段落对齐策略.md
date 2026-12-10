# ADR-CR-003 docx 来源以 python-docx 段落为定位基准，MinerU 主要负责 PDF 与表格

- 状态：已接受 · 适用范围：contract-review

## 背景
批注必须加在原 docx 的正确位置。MinerU 的输出面向阅读顺序与 markdown，不保留 docx 段落索引。

## 决策
docx：以 python-docx 读出的段落为主序列，MinerU 结果按文本相似度对齐，仅用于补充表格结构；对齐失败率 > 5% 时完全不用 MinerU 段落。PDF：以 MinerU 为准，导出时生成新 docx。

## 后果
docx 批注定位准确；需要维护两条解析路径，normalize 层必须输出统一 Block。
