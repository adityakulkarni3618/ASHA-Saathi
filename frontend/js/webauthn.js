// Platform WebAuthn (Touch ID / Windows Hello / Android Biometric Passkey) support.
// Uses standard W3C PublicKeyCredential API with zero external libraries.

function toB64Url(buf) {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromB64Url(str) {
  const pad = str.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (str.length % 4)) % 4);
  const bin = atob(pad);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}

function randomChallenge() {
  const buf = new Uint8Array(32);
  crypto.getRandomValues(buf);
  return buf;
}

export async function hasPlatformBiometric() {
  if (typeof window === "undefined" || !window.PublicKeyCredential?.isUserVerifyingPlatformAuthenticatorAvailable) {
    return false;
  }
  try {
    return await window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
  } catch {
    return false;
  }
}

export async function enrollPasskey(user) {
  if (!(await hasPlatformBiometric())) return { ok: false, reason: "unsupported" };
  try {
    const uid = new TextEncoder().encode(String(user?.id || user?.username || "asha"));
    const cred = await navigator.credentials.create({
      publicKey: {
        challenge: randomChallenge(),
        rp: { name: "ASHA Saathi", id: location.hostname },
        user: {
          id: uid,
          name: user?.username || "worker",
          displayName: user?.full_name || user?.username || "ASHA Worker",
        },
        pubKeyCredParams: [
          { type: "public-key", alg: -7 },   // ES256
          { type: "public-key", alg: -257 }, // RS256 fallback for Windows Hello
        ],
        authenticatorSelection: {
          authenticatorAttachment: "platform",
          userVerification: "required",
          residentKey: "preferred",
        },
        timeout: 60000,
      },
    });
    if (!cred?.rawId) return { ok: false, reason: "cancelled" };
    return { ok: true, credentialId: toB64Url(cred.rawId) };
  } catch (err) {
    return { ok: false, reason: err?.name === "NotAllowedError" ? "cancelled" : "error" };
  }
}

export async function verifyPasskey(credentialId) {
  if (!credentialId || !(await hasPlatformBiometric())) return { ok: false, reason: "unsupported" };
  try {
    const assertion = await navigator.credentials.get({
      publicKey: {
        challenge: randomChallenge(),
        rpId: location.hostname,
        allowCredentials: [{ type: "public-key", id: fromB64Url(credentialId), transports: ["internal"] }],
        userVerification: "required",
        timeout: 60000,
      },
    });
    return assertion?.rawId ? { ok: true } : { ok: false, reason: "cancelled" };
  } catch (err) {
    return { ok: false, reason: err?.name === "NotAllowedError" ? "cancelled" : "error" };
  }
}
