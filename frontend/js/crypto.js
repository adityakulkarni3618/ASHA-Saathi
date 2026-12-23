// At-rest AES-GCM encryption for offline IndexedDB health records (shared-phone privacy).
// Without a PIN, a non-extractable device CryptoKey encrypts `women` and `queue` rows so casual
// storage dumps don't expose plaintext. With an ASHA's 4-digit Lock PIN enabled, the key is
// derived via PBKDF2 (100k iterations, SHA-256), cleared from RAM on idle/lock, and never stored.
import { kvGet, kvSet, kvDel, registerVaultCodec, rawReadAll, rawReplaceAll } from "./db.js";

const subtle = typeof crypto !== "undefined" ? crypto.subtle : null;
const enc = new TextEncoder();
const dec = new TextDecoder();

let activeKey = null;
let pinEnabled = false;
let locked = false;

const b64 = (buf) => {
  const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  return btoa(s);
};
const unb64 = (str) => Uint8Array.from(atob(str), (c) => c.charCodeAt(0));

async function ensureDeviceKey() {
  if (!subtle) return null;
  let k = await kvGet("vault_device_key");
  if (!k) {
    k = await subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
    await kvSet("vault_device_key", k);
  }
  return k;
}

async function derivePinKey(pin, saltB64) {
  const base = await subtle.importKey("raw", enc.encode(String(pin)), "PBKDF2", false, ["deriveKey"]);
  return subtle.deriveKey(
    { name: "PBKDF2", salt: unb64(saltB64), iterations: 100000, hash: "SHA-256" },
    base,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
}

async function encryptPayload(key, obj) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await subtle.encrypt({ name: "AES-GCM", iv }, key, enc.encode(JSON.stringify(obj)));
  return { iv: b64(iv), ct: b64(ct) };
}

async function decryptPayload(key, row) {
  const pt = await subtle.decrypt({ name: "AES-GCM", iv: unb64(row.iv) }, key, unb64(row.ct));
  return JSON.parse(dec.decode(pt));
}

const codec = {
  async seal(store, item) {
    if (!subtle || !activeKey || !item) return item;
    const { iv, ct } = await encryptPayload(activeKey, item);
    if (store === "women") return { code: item.code, __enc: 1, iv, ct };
    if (store === "queue") return { id: item.id, seq: item.seq, __enc: 1, iv, ct };
    return item;
  },
  async unseal(_store, item) {
    if (!item || !item.__enc) return item;
    if (!subtle || !activeKey) throw new Error("VAULT_LOCKED");
    return decryptPayload(activeKey, item);
  },
};

export async function initVault() {
  if (!subtle) return;
  registerVaultCodec(codec);
  const meta = await kvGet("vault_pin");
  if (meta?.salt && meta?.check) {
    pinEnabled = true;
    locked = true;
    activeKey = null;
  } else {
    pinEnabled = false;
    locked = false;
    activeKey = await ensureDeviceKey();
  }
}

export const hasPinEnabled = () => pinEnabled;
export const isVaultLocked = () => locked;

export function lockVault() {
  if (!pinEnabled) return false;
  activeKey = null;
  locked = true;
  return true;
}

export async function unlockWithPin(pin) {
  const meta = await kvGet("vault_pin");
  if (!meta) { locked = false; activeKey = await ensureDeviceKey(); return true; }
  try {
    const key = await derivePinKey(pin, meta.salt);
    const res = await decryptPayload(key, meta.check);
    if (res?.ok !== "ASHA-SAATHI-VAULT") return false;
    activeKey = key;
    locked = false;
    return true;
  } catch {
    return false;
  }
}

async function reencryptAll(newKey, nextPinMeta = null) {
  const womenRaw = await rawReadAll("women");
  const queueRaw = await rawReadAll("queue");
  const womenPlain = [];
  for (const w of womenRaw) womenPlain.push(w.__enc && activeKey ? await decryptPayload(activeKey, w) : w);
  const queuePlain = [];
  for (const q of queueRaw) queuePlain.push(q.__enc && activeKey ? await decryptPayload(activeKey, q) : q);

  activeKey = newKey;
  if (nextPinMeta) {
    await kvSet("vault_pin", nextPinMeta);
    await kvDel("vault_device_key");
    pinEnabled = true;
  } else {
    await kvDel("vault_pin");
    pinEnabled = false;
  }
  locked = false;

  const womenSealed = [];
  for (const w of womenPlain) womenSealed.push(await codec.seal("women", w));
  const queueSealed = [];
  for (const q of queuePlain) queueSealed.push(await codec.seal("queue", q));
  await rawReplaceAll("women", womenSealed);
  await rawReplaceAll("queue", queueSealed);
}

export async function enablePin(pin) {
  if (!subtle) throw new Error("WebCrypto unavailable");
  const salt = b64(crypto.getRandomValues(new Uint8Array(16)));
  const pinKey = await derivePinKey(pin, salt);
  const check = await encryptPayload(pinKey, { ok: "ASHA-SAATHI-VAULT" });
  await reencryptAll(pinKey, { salt, check });
}

export async function disablePin() {
  if (!subtle) return;
  const devKey = await ensureDeviceKey();
  await reencryptAll(devKey, null);
}

export async function resetVaultState() {
  pinEnabled = false;
  locked = false;
  activeKey = await ensureDeviceKey();
}
