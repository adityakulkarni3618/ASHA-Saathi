// Background W3C Web Push (VAPID) subscription manager.
import { api } from "./api.js";

function b64uToUint8(b64u) {
  const pad = "=".repeat((4 - (b64u.length % 4)) % 4);
  const bin = atob(b64u.replace(/-/g, "+").replace(/_/g, "/") + pad);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function webPushSupported() {
  return typeof navigator !== "undefined" && "serviceWorker" in navigator && "PushManager" in window;
}

export async function subscribeWebPush() {
  if (!webPushSupported() || typeof Notification === "undefined" || Notification.permission !== "granted") {
    return { ok: false, reason: "unsupported" };
  }
  try {
    const reg = await navigator.serviceWorker.ready;
    if (!reg?.pushManager) return { ok: false, reason: "unsupported" };
    let sub = await reg.pushManager.getSubscription();
    if (!sub) {
      const { public_key } = await api("/api/push/public-key");
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: b64uToUint8(public_key),
      });
    }
    const json = sub.toJSON();
    await api("/api/push/subscribe", {
      method: "POST",
      body: { endpoint: json.endpoint, keys: json.keys },
    });
    return { ok: true, endpoint: json.endpoint };
  } catch {
    return { ok: false, reason: "error" };
  }
}

export async function unsubscribeWebPush() {
  if (!webPushSupported()) return;
  try {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg?.pushManager?.getSubscription();
    if (!sub) return;
    const endpoint = sub.endpoint;
    await sub.unsubscribe().catch(() => {});
    await api("/api/push/unsubscribe", { method: "POST", body: { endpoint } }).catch(() => {});
  } catch {}
}
