// Off-main-thread AES-GCM & PBKDF2 crypto worker for low-end Android phones.
const subtle = self.crypto?.subtle;
const enc = new TextEncoder();
const dec = new TextDecoder();

const b64 = (buf) => {
  const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  return btoa(s);
};
const unb64 = (str) => Uint8Array.from(atob(str), (c) => c.charCodeAt(0));

self.addEventListener("message", async (e) => {
  const { id, cmd, key, pin, saltB64, obj, row } = e.data || {};
  try {
    if (!subtle) throw new Error("WebCrypto unavailable");
    if (cmd === "encrypt") {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const ct = await subtle.encrypt({ name: "AES-GCM", iv }, key, enc.encode(JSON.stringify(obj)));
      self.postMessage({ id, ok: true, result: { iv: b64(iv), ct: b64(ct) } });
    } else if (cmd === "decrypt") {
      const pt = await subtle.decrypt({ name: "AES-GCM", iv: unb64(row.iv) }, key, unb64(row.ct));
      self.postMessage({ id, ok: true, result: JSON.parse(dec.decode(pt)) });
    } else if (cmd === "derivePin") {
      const base = await subtle.importKey("raw", enc.encode(String(pin)), "PBKDF2", false, ["deriveKey"]);
      const derived = await subtle.deriveKey(
        { name: "PBKDF2", salt: unb64(saltB64), iterations: 100000, hash: "SHA-256" },
        base,
        { name: "AES-GCM", length: 256 },
        false,
        ["encrypt", "decrypt"],
      );
      self.postMessage({ id, ok: true, result: derived });
    } else {
      throw new Error("Unknown crypto cmd");
    }
  } catch (err) {
    self.postMessage({ id, ok: false, error: err?.message || "crypto_error" });
  }
});
