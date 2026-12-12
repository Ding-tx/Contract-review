import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Contract, type ReviewTask } from "../api/client";
import { STATUS_TEXT, TERMINAL } from "../review";

type Row = { contract: Contract; task: ReviewTask | null };

async function fetchRows(keyword: string): Promise<{ rows: Row[]; total: number }> {
  const page = await api.listContracts(1, keyword);
  const tasks = await Promise.all(
    page.items.map((c) => (c.latest_task_id ? api.getTask(c.latest_task_id) : null)),
  );
  return {
    rows: page.items.map((contract, i) => ({ contract, task: tasks[i] ?? null })),
    total: page.total,
  };
}

export default function Contracts() {
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [keyword, setKeyword] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(() => {
    fetchRows(keyword.trim()).then(
      (page) => {
        setRows(page.rows);
        setTotal(page.total);
        setError("");
      },
      (err: unknown) => setError(err instanceof Error ? err.message : "加载失败"),
    );
  }, [keyword]);

  useEffect(load, [load]);

  const running = rows.some((r) => r.task && !TERMINAL.has(r.task.status));
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, [running, load]);

  async function startReview(contractId: string) {
    try {
      const task = await api.createReview(contractId);
      window.location.hash = `#/reviews/${task.id}`;
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建任务失败");
    }
  }

  return (
    <main className="page">
      <Upload onUploaded={(c) => void startReview(c.id)} />
      <section className="card">
        <div className="toolbar">
          <h2>合同与审查任务（{total}）</h2>
          <input
            placeholder="按标题搜索"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
        </div>
        {error && <p className="error">{error}</p>}
        <table className="list">
          <thead>
            <tr>
              <th>标题</th>
              <th>格式</th>
              <th>上传时间</th>
              <th>审查状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ contract, task }) => (
              <tr key={contract.id}>
                <td>{contract.title}</td>
                <td>{contract.file_type}</td>
                <td>{new Date(contract.created_at).toLocaleString()}</td>
                <td>
                  {task ? (
                    <span className={`status status-${task.status}`}>
                      {STATUS_TEXT[task.status]}
                      {!TERMINAL.has(task.status) && ` ${task.progress}%`}
                    </span>
                  ) : (
                    "未审查"
                  )}
                </td>
                <td className="actions">
                  {task && <a href={`#/reviews/${task.id}`}>查看</a>}
                  {(!task || TERMINAL.has(task.status)) && (
                    <button className="link" onClick={() => void startReview(contract.id)}>
                      {task ? "重新审查" : "开始审查"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </main>
  );
}

function Upload({ onUploaded }: { onUploaded: (c: Contract) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [stance, setStance] = useState("neutral");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      onUploaded(await api.upload(file, title.trim(), stance));
    } catch (err) {
      setError(err instanceof Error ? err.message : "上传失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card upload" onSubmit={submit}>
      <h2>上传合同并审查</h2>
      <input
        type="file"
        accept=".docx,.pdf"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        required
      />
      <input placeholder="标题（可选）" value={title} onChange={(e) => setTitle(e.target.value)} />
      <select value={stance} onChange={(e) => setStance(e.target.value)}>
        <option value="neutral">中立</option>
        <option value="party_a">站甲方</option>
        <option value="party_b">站乙方</option>
      </select>
      <button disabled={busy || !file}>{busy ? "上传中…" : "上传并开始审查"}</button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
