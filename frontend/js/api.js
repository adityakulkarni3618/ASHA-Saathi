import { kvGet, kvSet, kvDel } from "./db.js";

let session = null; // { token, user }
export const getSession = () => session;
export async function loadSession() { session = (await kvGet("session")) || null; return session; }
export async function saveSession(s) { session = s; await kvSet("session", s); }
export async function clearSession() { session = null; await kvDel("session"); }

export class ApiError extends Error {
  constructor(message, status, network = false) { super(message); this.status = status; this.network = network; }
}
export const events = new EventTarget();

export async function api(path, { method = "GET", body, auth = true, timeout = 20000, raw = false } = {}) {
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const headers = { Accept: raw ? "*/*" : "application/json" };
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (auth && session) headers.Authorization = "Bearer " + session.token;
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  let res;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      signal: ctl.signal,
    });
  } catch {
    throw new ApiError("network", 0, true);
  } finally {
    clearTimeout(timer);
  }
  if (raw) {
    if (!res.ok) throw new ApiError(res.statusText, res.status);
    return res;
  }
  let data = null;
  try { data = await res.json(); } catch {}
  if (!res.ok) {
    if (res.status === 401 && auth) events.dispatchEvent(new Event("unauthorized"));
    const msg = (data && (typeof data.detail === "string" ? data.detail : null)) || res.statusText;
    throw new ApiError(msg, res.status);
  }
  return data;
}
