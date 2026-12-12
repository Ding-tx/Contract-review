import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  type DocumentData,
  type FeedbackAction,
  type Finding,
  type ReviewTask,
} from "../api/client";
import {
  findingBlocks,
  blockLevel,
  findingsByBlock,
  riskLabel,
  STATUS_TEXT,
  TERMINAL,
} from "../review";

type Level = "all" | "high" | "medium" | "low";

type LoadedState = { task: ReviewTask; doc: DocumentData | null; findings: Finding[] | null };

async function fetchState(taskId: string, hasDoc: boolean): Promise<LoadedState> {
  const task = await api.getTask(taskId);
  let doc: DocumentData | null = null;
  if (!hasDoc && task.status !== "pending" && task.status !== "parsing") {
    try {
      doc = await api.document(taskId);
    } catch (err) {
      if (!(err instanceof ApiError && err.code === 30006)) throw err; // 尚未解析完成
    }
  }
  const findings = task.status === "succeeded" ? await api.findings(taskId) : null;
  return { task, doc, findings };
}

export default function Review({ taskId }: { taskId: string }) {
  const [task, setTask] = useState<ReviewTask | null>(null);
  const [doc, setDoc] = useState<DocumentData | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [level, setLevel] = useState<Level>("all");
  const [error, setError] = useState("");

  const hasDoc = doc !== null;
  const refresh = useCallback(() => {
    fetchState(taskId, hasDoc).then(
      (state) => {
        setTask(state.task);
        if (state.doc) setDoc(state.doc);
        if (state.findings) setFindings(state.findings);
        setError("");
      },
      (err: unknown) => setError(err instanceof Error ? err.message : "加载失败"),
    );
  }, [taskId, hasDoc]);

  useEffect(refresh, [refresh]);

  const running = task !== null && !TERMINAL.has(task.status);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(refresh, 2000);
    return () => window.clearInterval(timer);
  }, [running, refresh]);

  const byId = useMemo(() => new Map(findings.map((f) => [f.id, f])), [findings]);
  const blocks = useMemo(() => doc?.blocks ?? [], [doc]);
  const byBlock = useMemo(() => findingsByBlock(findings, blocks), [findings, blocks]);
  const shown = findings.filter((f) => level === "all" || f.risk_level === level);
  const selectedFinding = selected ? byId.get(selected) : undefined;
  const selectedBlocks = new Set(selectedFinding ? findingBlocks(selectedFinding, blocks) : []);

  function select(id: string, from: "left" | "right") {
    setSelected(id);
    const target =
      from === "right"
        ? document.getElementById(`blk-${findingBlocks(byId.get(id)!, blocks)[0] ?? ""}`)
        : document.getElementById(`fd-${id}`);
    target?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  async function sendFeedback(id: string, action: FeedbackAction, text?: string) {
    try {
      await api.feedback(id, action, text);
      setFindings((fs) => fs.map((f) => (f.id === id ? { ...f, feedback: action } : f)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交失败");
    }
  }

  async function download() {
    try {
      const blob = await api.downloadAnnotated(taskId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `annotated-${taskId}.docx`; // 部分 Chromium 会把非 ASCII 文件名替换为 "download"
      document.body.appendChild(a);
      a.click();
      window.setTimeout(() => {
        a.remove();
        URL.revokeObjectURL(url);
      }, 1000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "下载失败");
    }
  }

  async function cancel() {
    try {
      setTask(await api.cancel(taskId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "取消失败");
    }
  }

  return (
    <main className="review">
      <div className="toolbar">
        <a href="#/">← 返回列表</a>
        {task && (
          <span className={`status status-${task.status}`}>
            {STATUS_TEXT[task.status]}
            {running && ` ${task.progress}%`}
          </span>
        )}
        {task?.status === "failed" && <span className="error">{task.error_message}</span>}
        <span className="spacer" />
        {running && (
          <button className="secondary" onClick={() => void cancel()}>
            取消审查
          </button>
        )}
        {task?.status === "succeeded" && (
          <button onClick={() => void download()}>下载批注版 Word</button>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="split">
        <section className="pane original" aria-label="合同原文">
          {!doc && <p className="muted">{running ? "解析中，稍候显示原文…" : "暂无原文"}</p>}
          {doc?.blocks
            .filter((b) => b.type !== "header" && b.type !== "footer")
            .map((b) => {
              const hit = blockLevel(b.block_id, byBlock, byId);
              const cls = [
                "block",
                `block-${b.type}`,
                hit ? `hit hit-${hit}` : "",
                selectedBlocks.has(b.block_id) ? "selected" : "",
              ].join(" ");
              const first = byBlock.get(b.block_id)?.[0];
              return (
                <p
                  key={b.block_id}
                  id={`blk-${b.block_id}`}
                  className={cls}
                  onClick={first ? () => select(first, "left") : undefined}
                >
                  {b.text}
                </p>
              );
            })}
        </section>
        <section className="pane findings" aria-label="审查意见">
          <div className="filters">
            {(["all", "high", "medium", "low"] as const).map((l) => (
              <button
                key={l}
                className={level === l ? "chip active" : "chip"}
                onClick={() => setLevel(l)}
              >
                {{ all: "全部", high: "高", medium: "中", low: "低" }[l]}
                {l !== "all" && ` ${findings.filter((f) => f.risk_level === l).length}`}
              </button>
            ))}
          </div>
          {task?.status === "succeeded" && shown.length === 0 && (
            <p className="muted">没有符合条件的意见</p>
          )}
          {running && <p className="muted">审查完成后显示意见</p>}
          {shown.map((f) => (
            <FindingCard
              key={f.id}
              finding={f}
              active={f.id === selected}
              onSelect={() => select(f.id, "right")}
              onFeedback={(action, text) => void sendFeedback(f.id, action, text)}
            />
          ))}
        </section>
      </div>
    </main>
  );
}

function FindingCard({
  finding: f,
  active,
  onSelect,
  onFeedback,
}: {
  finding: Finding;
  active: boolean;
  onSelect: () => void;
  onFeedback: (action: FeedbackAction, text?: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(f.suggestion ?? "");
  return (
    <article
      id={`fd-${f.id}`}
      className={`finding level-${f.risk_level ?? "none"}${active ? " active" : ""}`}
      onClick={onSelect}
    >
      <header>
        <span className={`badge badge-${f.risk_level ?? "none"}`}>{riskLabel(f)}</span>
        <strong>{f.title}</strong>
        {f.feedback && (
          <span className="fb">
            已{{ accept: "采纳", reject: "驳回", edit: "修改" }[f.feedback]}
          </span>
        )}
      </header>
      {f.quote && <blockquote>{f.quote}</blockquote>}
      <p>{f.reason}</p>
      {f.suggestion && <p className="suggestion">建议：{f.suggestion}</p>}
      {(f.law_refs ?? []).length > 0 && (
        <p className="laws">
          依据：
          {(f.law_refs ?? []).map((r) => r.title).join("；")}
          {f.citation_status === "law_unverified" && <em>（法规依据待人工确认）</em>}
        </p>
      )}
      <div className="actions" onClick={(e) => e.stopPropagation()}>
        <button className="small" onClick={() => onFeedback("accept")}>
          采纳
        </button>
        <button className="small secondary" onClick={() => onFeedback("reject")}>
          驳回
        </button>
        <button className="small secondary" onClick={() => setEditing((v) => !v)}>
          修改
        </button>
      </div>
      {editing && (
        <div className="edit" onClick={(e) => e.stopPropagation()}>
          <textarea value={text} maxLength={5000} onChange={(e) => setText(e.target.value)} />
          <button
            className="small"
            disabled={!text.trim()}
            onClick={() => {
              onFeedback("edit", text.trim());
              setEditing(false);
            }}
          >
            保存修改
          </button>
        </div>
      )}
    </article>
  );
}
