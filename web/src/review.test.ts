import { describe, expect, it } from "vitest";
import type { Finding } from "./api/client";
import { blockIdsOf, blockLevel, findingBlocks, findingsByBlock, riskLabel } from "./review";

function finding(id: string, level: Finding["risk_level"], blocks: unknown): Finding {
  return {
    id,
    source: "checklist",
    verdict: "risk",
    risk_level: level,
    title: "t",
    reason: "r",
    clause_ids: [],
    citation_status: "verified",
    law_refs: [],
    locator: blocks === undefined ? null : { block_ids: blocks },
  } as Finding;
}

describe("review helpers", () => {
  it("labels risk and missing", () => {
    expect(riskLabel({ risk_level: "high", verdict: "risk" })).toBe("高风险");
    expect(riskLabel({ risk_level: "medium", verdict: "missing" })).toBe("中风险·缺失");
    expect(riskLabel({ risk_level: null, verdict: "risk" })).toBe("提示");
  });

  it("reads block ids defensively", () => {
    expect(blockIdsOf(finding("a", "low", ["b-1", 3]))).toEqual(["b-1"]);
    expect(blockIdsOf(finding("a", "low", undefined))).toEqual([]);
    expect(blockIdsOf(finding("a", "low", "b-1"))).toEqual([]);
  });

  it("maps blocks to findings and picks the highest level", () => {
    const fs = [finding("f1", "low", ["b-1", "b-2"]), finding("f2", "high", ["b-2"])];
    const byBlock = findingsByBlock(fs);
    expect(byBlock.get("b-2")).toEqual(["f1", "f2"]);
    const byId = new Map(fs.map((f) => [f.id, f]));
    expect(blockLevel("b-1", byBlock, byId)).toBe("low");
    expect(blockLevel("b-2", byBlock, byId)).toBe("high");
    expect(blockLevel("b-9", byBlock, byId)).toBeNull();
  });

  it("falls back to quote search when locator is empty", () => {
    const blocks = [
      { block_id: "b-1", type: "paragraph", text: "甲方 逾期 付款", page: 1 },
      { block_id: "b-2", type: "paragraph", text: "其他", page: 1 },
    ] as const;
    const f = { ...finding("f", "high", []), quote: "逾期付款" } as Finding;
    expect(findingBlocks(f, [...blocks])).toEqual(["b-1"]);
    expect(findingsByBlock([f], [...blocks]).get("b-1")).toEqual(["f"]);
    expect(findingBlocks(finding("g", "low", ["b-2"]), [...blocks])).toEqual(["b-2"]);
  });
});
