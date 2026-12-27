// Thin typed client for the PRAANA API. Tokens are held in memory + sessionStorage (cleared on sign-out).
export const API = (process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000/api/v1").replace(/\/$/, "");
export const IS_DEV = (process.env.NEXT_PUBLIC_ENV || "development") !== "production";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

function safeStore(): Storage | null {
  try { return window.sessionStorage; } catch { return null; }
}

export function getToken(kind: "patient" | "staff"): string | null {
  return safeStore()?.getItem(`praana_${kind}_token`) ?? null;
}
export function setToken(kind: "patient" | "staff", t: string | null) {
  const s = safeStore();
  if (!s) return;
  if (t) s.setItem(`praana_${kind}_token`, t); else s.removeItem(`praana_${kind}_token`);
}

export async function call<T = any>(path: string, opts: { method?: string; body?: unknown; token?: string | null; query?: Record<string, string> } = {}): Promise<T> {
  const q = opts.query ? "?" + new URLSearchParams(opts.query).toString() : "";
  let res: Response;
  try {
    res = await fetch(`${API}${path}${q}`, {
      method: opts.method || (opts.body ? "POST" : "GET"),
      headers: { "Content-Type": "application/json", ...(opts.token ? { Authorization: `Bearer ${opts.token}` } : {}) },
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    // Network failure, blocked CORS, or a sleeping free-tier server. Status 0 lets callers queue offline work.
    throw new ApiError(0, `Cannot reach the PRAANA server at ${API}. If it was idle it may take up to a minute to wake – please try again.`);
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.json();
}

// Offline queue for check-ins (idempotent via client_id) – flushed when connectivity returns.
const QKEY = "praana_offline_queue";
export function queueOffline(item: { path: string; body: any }) {
  try {
    const q = JSON.parse(localStorage.getItem(QKEY) || "[]");
    q.push(item);
    localStorage.setItem(QKEY, JSON.stringify(q));
  } catch {}
}
export async function flushOffline(token: string | null) {
  let q: any[] = [];
  try { q = JSON.parse(localStorage.getItem(QKEY) || "[]"); } catch { return 0; }
  const left: any[] = [];
  for (const it of q) {
    try { await call(it.path, { body: it.body, token }); } catch { left.push(it); }
  }
  try { localStorage.setItem(QKEY, JSON.stringify(left)); } catch {}
  return q.length - left.length;
}

export const fmt = (d?: string | null) => (d ? new Date(d).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
export const fmtDate = (d?: string | null) => (d ? new Date(d).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—");
