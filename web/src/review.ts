// 审查页的纯函数（便于单测）：风险标签、任务状态文案、块与意见的对应关系。
import type { Block, Finding, ReviewTask } from "./api/client";

export const TERMINAL: ReadonlySet<ReviewTask["status"]> = new Set([
  "succeeded",
  "failed",
  "cancelled",
]);

export const STATUS_TEXT: Record<ReviewTask["status"], string> = {
  pending: "排队中",
  parsing: "解析中",
  reviewing: "审查中",
  exporting: "生成批注",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

export function riskLabel(f: Pick<Finding, "risk_level" | "verdict">): string {
  const labels: Record<string, string> = { high: "高风险", medium: "中风险", low: "低风险" };
  const level = labels[f.risk_level ?? ""] ?? "提示";
  return f.verdict === "missing" ? `${level}·缺失` : level;
}

export function blockIdsOf(f: Finding): string[] {
  const ids = (f.locator as { block_ids?: unknown } | null | undefined)?.block_ids;
  return Array.isArray(ids) ? ids.filter((x): x is string => typeof x === "string") : [];
}

/** 意见对应的块：优先 locator.block_ids，没有时用 quote 在原文块中查找（如 Agent 未给条款）。 */
export function findingBlocks(f: Finding, blocks: Block[]): string[] {
  const ids = blockIdsOf(f);
  if (ids.length > 0 || !f.quote) return ids;
  const quote = f.quote.replace(/\s+/g, "");
  return blocks.filter((b) => b.text.replace(/\s+/g, "").includes(quote)).map((b) => b.block_id);
}

/** 块 ID → 覆盖该块的意见 ID（按意见顺序）。 */
export function findingsByBlock(findings: Finding[], blocks: Block[] = []): Map<string, string[]> {
  const map = new Map<string, string[]>();
  for (const f of findings) {
    for (const b of findingBlocks(f, blocks)) {
      const list = map.get(b) ?? [];
      list.push(f.id);
      map.set(b, list);
    }
  }
  return map;
}

/** 块的高亮等级：取覆盖它的意见中最高的风险。 */
export function blockLevel(
  blockId: string,
  byBlock: Map<string, string[]>,
  byId: Map<string, Finding>,
): "high" | "medium" | "low" | null {
  const order = { high: 3, medium: 2, low: 1 } as const;
  let best: "high" | "medium" | "low" | null = null;
  for (const id of byBlock.get(blockId) ?? []) {
    const level = byId.get(id)?.risk_level;
    if (level && (!best || order[level] > order[best])) best = level;
  }
  return best;
}
