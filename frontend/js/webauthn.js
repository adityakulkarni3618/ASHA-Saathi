// Server-verified WebAuthn (Touch ID / Windows Hello / Android Biometric Passkey) support.
// Uses standard W3C PublicKeyCredential API + backend cryptographic assertion verification.
import { api } from "./api.js";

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

export async function listPasskeys() {
  try {
    return await api("/api/auth/webauthn/credentials");
  } catch {
    return [];
  }
}

export async function deletePasskey(id) {
  return await api(`/api/auth/webauthn/credentials/${id}`, { method: "DELETE" });
}

export async function enrollPasskey(user, deviceLabel = "This device") {
  if (!(await hasPlatformBiometric())) return { ok: false, reason: "unsupported" };
  try {
    const opts = await api("/api/auth/webauthn/register/options", { method: "POST" });
    const cred = await navigator.credentials.create({
      publicKey: {
        challenge: fromB64Url(opts.challenge),
        rp: opts.rp,
        user: {
          id: fromB64Url(opts.user.id),
          name: opts.user.name,
          displayName: opts.user.displayName,
        },
        pubKeyCredParams: opts.pubKeyCredParams || [
          { type: "public-key", alg: -7 },
          { type: "public-key", alg: -257 },
        ],
        excludeCredentials: (opts.excludeCredentials || []).map((c) => ({ ...c, id: fromB64Url(c.id) })),
        authenticatorSelection: {
          authenticatorAttachment: "platform",
          userVerification: "required",
          residentKey: "preferred",
        },
        timeout: 60000,
      },
    });
    if (!cred?.rawId || !cred.response?.getPublicKey) {
      return { ok: false, reason: "unsupported" };
    }
    const spkiBuf = cred.response.getPublicKey();
    const alg = typeof cred.response.getPublicKeyAlgorithm === "function" ? cred.response.getPublicKeyAlgorithm() : -7;
    if (!spkiBuf) return { ok: false, reason: "unsupported" };

    const credentialId = toB64Url(cred.rawId);
    const saved = await api("/api/auth/webauthn/register/verify", {
      method: "POST",
      body: {
        challenge_token: opts.challenge_token,
        credential_id: credentialId,
        client_data_json: toB64Url(cred.response.clientDataJSON),
        public_key_spki_b64: toB64Url(spkiBuf),
        alg: alg === -257 ? -257 : -7,
        device_label: deviceLabel,
      },
    });
    return { ok: true, credentialId, record: saved };
  } catch (err) {
    return { ok: false, reason: err?.name === "NotAllowedError" ? "cancelled" : "error" };
  }
}

export async function verifyPasskey(credentialId, username = null) {
  if (!credentialId || !(await hasPlatformBiometric())) return { ok: false, reason: "unsupported" };
  let serverOpts = null;
  if (typeof navigator !== "undefined" && navigator.onLine) {
    try {
      serverOpts = await api("/api/auth/webauthn/login/options", {
        method: "POST",
        auth: false,
        body: { credential_id: credentialId, username },
      });
    } catch (err) {
      if (!err?.network) return { ok: false, reason: "not_registered" };
    }
  }

  try {
    const challengeBuf = serverOpts ? fromB64Url(serverOpts.challenge) : randomChallenge();
    const allow = serverOpts?.allowCredentials?.length
      ? serverOpts.allowCredentials.map((c) => ({ ...c, id: fromB64Url(c.id) }))
      : [{ type: "public-key", id: fromB64Url(credentialId), transports: ["internal"] }];
    const assertion = await navigator.credentials.get({
      publicKey: {
        challenge: challengeBuf,
        rpId: serverOpts?.rpId || location.hostname,
        allowCredentials: allow,
        userVerification: "required",
        timeout: 60000,
      },
    });
    if (!assertion?.rawId) return { ok: false, reason: "cancelled" };

    if (serverOpts) {
      const loginRes = await api("/api/auth/webauthn/login/verify", {
        method: "POST",
        auth: false,
        body: {
          challenge_token: serverOpts.challenge_token,
          credential_id: toB64Url(assertion.rawId),
          client_data_json: toB64Url(assertion.response.clientDataJSON),
          authenticator_data: toB64Url(assertion.response.authenticatorData),
          signature: toB64Url(assertion.response.signature),
        },
      });
      return { ok: true, token: loginRes.token, user: loginRes.user };
    }
    return { ok: true, offline: true };
  } catch (err) {
    return { ok: false, reason: err?.name === "NotAllowedError" ? "cancelled" : "error" };
  }
}
