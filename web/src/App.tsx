import { useEffect, useState } from "react";
import { getToken, setToken, setUnauthorizedHandler } from "./api/client";
import Contracts from "./pages/Contracts";
import Login from "./pages/Login";
import Review from "./pages/Review";

// 极简 hash 路由：#/ 合同列表，#/reviews/<task_id> 审查详情。
function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

export default function App() {
  const [authed, setAuthed] = useState(() => Boolean(getToken()));
  const hash = useHash();
  useEffect(() => setUnauthorizedHandler(() => setAuthed(false)), []);

  if (!authed) return <Login onLogin={() => setAuthed(true)} />;
  const match = /^#\/reviews\/([0-9a-f-]{36})$/.exec(hash);
  return (
    <div className="app">
      <header className="topbar">
        <a href="#/" className="brand">
          合同初审助手
        </a>
        <button
          className="link"
          onClick={() => {
            setToken(null);
            setAuthed(false);
          }}
        >
          退出
        </button>
      </header>
      {match ? <Review taskId={match[1]!} /> : <Contracts />}
    </div>
  );
}
