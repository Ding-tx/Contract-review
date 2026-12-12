// 极简 API 客户端：统一信封解包、带 JWT、错误转 ApiError。类型来自 openapi-typescript 生成的 schema.d.ts。
import type { components } from "./schema";

export type Contract = components["schemas"]["Contract"];
export type ReviewTask = components["schemas"]["ReviewTask"];
export type Finding = components["schemas"]["Finding"];
export type DocumentData = components["schemas"]["Document"];
export type Block = components["schemas"]["Block"];
export type FeedbackAction = "accept" | "reject" | "edit";

const TOKEN_KEY = "cr_token";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: number,
    message: string,
  ) {
    super(message);
  }
}

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

async function raw(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const resp = await fetch(path, { ...init, headers });
  if (resp.ok) return resp;
  let code = 0;
  let message = `请求失败（HTTP ${resp.status}）`;
  try {
    const body = (await resp.json()) as { code?: number; message?: string };
    code = body.code ?? 0;
    message = body.message ?? message;
  } catch {
    // 非 JSON 错误体（如网关 502）沿用默认提示
  }
  if (resp.status === 401) {
    setToken(null);
    onUnauthorized();
  }
  throw new ApiError(resp.status, code, message);
}

async function json<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await raw(path, init);
  const body = (await resp.json()) as { data: T };
  return body.data;
}

function post<T>(path: string, body: unknown): Promise<T> {
  return json<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export const api = {
  login: (username: string, password: string) =>
    post<{ access_token: string; role: string }>("/api/v1/auth/login", { username, password }),
  listContracts: (page = 1, keyword = "") => {
    const q = new URLSearchParams({ page: String(page), page_size: "20" });
    if (keyword) q.set("keyword", keyword);
    return json<{ items: Contract[]; total: number }>(`/api/v1/contracts?${q}`);
  },
  upload: (file: File, title: string, stance: string) => {
    const form = new FormData();
    form.append("file", file);
    if (title) form.append("title", title);
    form.append("stance", stance);
    return json<Contract>("/api/v1/contracts", { method: "POST", body: form });
  },
  createReview: (contractId: string) =>
    post<ReviewTask>("/api/v1/reviews", { contract_id: contractId }),
  getTask: (taskId: string) => json<ReviewTask>(`/api/v1/reviews/${taskId}`),
  cancel: (taskId: string) => post<ReviewTask>(`/api/v1/reviews/${taskId}/cancel`, {}),
  document: (taskId: string) => json<DocumentData>(`/api/v1/reviews/${taskId}/document`),
  findings: (taskId: string) => json<Finding[]>(`/api/v1/reviews/${taskId}/findings`),
  feedback: (findingId: string, action: FeedbackAction, editedText?: string) =>
    post<null>(`/api/v1/findings/${findingId}/feedback`, {
      action,
      ...(action === "edit" ? { edited_text: editedText } : {}),
    }),
  downloadAnnotated: async (taskId: string): Promise<Blob> =>
    (await raw(`/api/v1/reviews/${taskId}/annotated.docx`)).blob(),
};
