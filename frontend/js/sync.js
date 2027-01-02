// Offline-first data layer. Every change is written to the phone first, then replayed to the
// server with a client-generated UUID until acknowledged. The server treats a repeated UUID as
// "already done", so retries after a dropped connection can never duplicate or lose a request.
import { api, ApiError, getSession } from "./api.js";
import { queueAll, queuePut, queueDel, womenAll, womanPut, womanGet, womanDel, womenReplace, kvGet, kvSet } from "./db.js";
import { isVaultLocked } from "./crypto.js";
import { assess } from "./risk.js";

export const bus = new EventTarget();
const emit = () => bus.dispatchEvent(new Event("change"));
export const state = { online: navigator.onLine, syncing: false, pending: 0, failed: 0, lastSync: null };
let seq = Date.now();
let timer = null;

export const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => { const r = (Math.random() * 16) | 0; return (c === "x" ? r : (r & 3) | 8).toString(16); }));
const ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";
export function newCode() {
  const a = new Uint8Array(8);
  crypto.getRandomValues(a);
  return [...a].map((n) => ALPHABET[n % ALPHABET.length]).join("");
}
export const prettyCode = (c) => (c ? c.slice(0, 4) + "-" + c.slice(4) : "");

function nextVisitDue(nowIso, level, uncertain, weeks, visitType = "anc", postpartumDays = null) {
  const days = level === "high" || uncertain ? 1 : visitType === "pnc" ? (postpartumDays != null && postpartumDays <= 7 ? 3 : 7) : level === "watch" || (weeks != null && weeks >= 36) ? 7 : weeks != null && weeks >= 28 ? 14 : 28;
  return new Date(new Date(nowIso).getTime() + days * 86400000).toISOString();
}

export async function refreshCounts() {
  if (isVaultLocked()) return;
  const q = await queueAll();
  state.pending = q.filter((i) => i.status === "pending").length;
  state.failed = q.filter((i) => i.status === "failed").length;
  state.lastSync = (await kvGet("lastSync")) || null;
  emit();
}

function registerBackgroundSync() {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
  navigator.serviceWorker.ready
    .then((reg) => reg?.sync?.register?.("asha-sync-queue"))
    .catch(() => {});
}

async function enqueue(op, local = null) {
  await queuePut({ id: op.client_uuid, seq: ++seq, op, local, status: "pending", error: null, tries: 0, created: Date.now() });
  await refreshCounts();
  registerBackgroundSync();
  syncSoon();
}

// ---- local mutations ---------------------------------------------------------------------------
export async function registerWoman({ display_name, age, village_id, villageName, phone, family_phone, abha_ref, gravida, high_risk_history, blood_group, consent }) {
  const op = { op: "create_woman", client_uuid: uuid(), code: newCode(), display_name, age, village_id: village_id || null, phone: phone || null, family_phone: family_phone || null, abha_ref: abha_ref || null,
    gravida: gravida || null, high_risk_history: !!high_risk_history, blood_group: blood_group || null, consent };
  await womanPut({ code: op.code, client_uuid: op.client_uuid, display_name, age, village: villageName || null, village_id: op.village_id, has_phone: !!phone, has_family_phone: !!family_phone,
    gravida: op.gravida, high_risk_history: op.high_risk_history, blood_group: op.blood_group, rh_negative: Boolean(op.blood_group && op.blood_group.endsWith("-")), baby_weights: [], immunisations: [],
    consent_language: consent.language, last_level: null, last_uncertain: false, last_visit_at: null, next_visit_due: null, overdue_days: null, status: "Registered", visits: [], local: true });
  await enqueue(op);
  return op;
}

export async function recordVisit(code, v) {
  const woman = await womanGet(code);
  const now = new Date().toISOString();
  const visit_type = v.visit_type === "pnc" ? "pnc" : "anc";
  const postpartum_days = v.postpartum_days ?? null;
  const ifa_given = v.ifa_given ?? null;
  const td_dose = v.td_dose || null;
  const calcium_given = !!v.calcium_given;
  const birth_doses_given = v.birth_doses_given || [];
  const temp_c = v.temp_c ?? null;
  const pulse = v.pulse ?? null;
  const spo2 = v.spo2 ?? null;
  const urine_protein = v.urine_protein || null;
  const baby_temp_c = visit_type === "pnc" ? (v.baby_temp_c ?? null) : null;
  const baby_resp_rate = visit_type === "pnc" ? (v.baby_resp_rate ?? null) : null;
  const kmc_started = visit_type === "pnc" && !!v.kmc_started;
  const jaundice_seen = visit_type === "pnc" && !!v.jaundice_seen;
  const baby_weight_kg = visit_type === "pnc" && v.baby_weight_kg != null ? v.baby_weight_kg : null;
  const immunisations_given = visit_type === "pnc" ? (v.immunisations_given || []) : [];
  const attachment_b64 = v.attachment_b64 || null;
  const notes = String(v.notes || "").trim().slice(0, 500);
  const risk = assess({
    age: woman.age, weeks: v.weeks, bp_sys: v.bp_sys, bp_dia: v.bp_dia, hb: v.hb, symptoms: v.symptoms,
    entered_via: v.entered_via, readback_confirmed: v.readback_confirmed, visit_type, postpartum_days,
    temp_c, pulse, spo2, urine_protein, baby_temp_c, baby_resp_rate, jaundice_seen,
  });
  const op = {
    op: "create_visit", client_uuid: uuid(), woman_code: code, visit_date: now, captured_at: now, visit_type, postpartum_days,
    weeks: v.weeks ?? null, bp_sys: v.bp_sys ?? null, bp_dia: v.bp_dia ?? null, hb: v.hb ?? null,
    temp_c, pulse, spo2, urine_protein, baby_temp_c, baby_resp_rate, kmc_started, jaundice_seen,
    baby_weight_kg, immunisations_given, attachment_b64,
    symptoms: v.symptoms || [], ifa_given, td_dose, calcium_given, birth_doses_given, notes,
    entered_via: v.entered_via || "app", readback_confirmed: v.readback_confirmed ?? true, assisted: !!v.assisted,
  };
  const local = {
    client_uuid: op.client_uuid, visit_date: now, visit_type, postpartum_days, weeks: op.weeks, bp_sys: op.bp_sys, bp_dia: op.bp_dia, hb: op.hb,
    temp_c, pulse, spo2, urine_protein, baby_temp_c, baby_resp_rate, kmc_started, jaundice_seen,
    baby_weight_kg, immunisations_given, attachment_b64,
    symptoms: op.symptoms, ifa_given, td_dose, calcium_given, birth_doses_given, notes, risk, referral: null, state: "queued",
  };
  woman.visits = [local, ...woman.visits];
  if (ifa_given) woman.ifa_tablets = (woman.ifa_tablets || 0) + ifa_given;
  if (td_dose) woman.td_status = td_dose;
  if (birth_doses_given.length) woman.birth_doses = [...new Set([...(woman.birth_doses || []), ...birth_doses_given])].sort();
  if (baby_weight_kg != null) {
    woman.baby_weights = [...(woman.baby_weights || []), { date: now, day: postpartum_days, kg: baby_weight_kg }].slice(-20);
  }
  if (immunisations_given.length) woman.immunisations = [...new Set([...(woman.immunisations || []), ...immunisations_given])].sort();
  if (visit_type === "anc" && op.weeks && !woman.edd_date) {
    woman.edd_date = new Date(Date.now() + Math.max(0, 40 - op.weeks) * 7 * 86400000).toISOString();
  }
  woman.last_level = risk.level; woman.last_uncertain = risk.uncertain; woman.last_visit_at = now;
  woman.next_visit_due = nextVisitDue(now, risk.level, risk.uncertain, op.weeks, visit_type, postpartum_days);
  woman.missed_reason = null; woman.missed_at = null;
  woman.overdue_days = null;
  woman.status = risk.needs_officer ? "Under review" : "Received";
  await womanPut(woman);
  await enqueue(op, local);
  return { op, risk, local };
}

export async function updateBirthPlan(code, { edd_date = null, birth_plan }) {
  const woman = await womanGet(code);
  const op = { op: "update_birth_plan", client_uuid: uuid(), woman_code: code, edd_date, birth_plan };
  if (woman) {
    if (edd_date) woman.edd_date = edd_date;
    woman.birth_plan = birth_plan;
    await womanPut(woman);
  }
  await enqueue(op);
  return op;
}

export async function logMissedVisit(code, { missed_reason, next_visit_due = null }) {
  const woman = await womanGet(code);
  const due = next_visit_due || new Date(Date.now() + 3 * 86400000).toISOString();
  const op = { op: "log_missed_visit", client_uuid: uuid(), woman_code: code, missed_reason, next_visit_due: due };
  if (woman) {
    woman.missed_reason = missed_reason;
    woman.missed_at = new Date().toISOString();
    woman.next_visit_due = due;
    woman.overdue_days = null;
    await womanPut(woman);
  }
  await enqueue(op);
  return op;
}

export async function withdrawWoman(code) {
  await enqueue({ op: "withdraw_consent", client_uuid: uuid(), woman_code: code, via: "asha" });
  await womanDel(code); // gone from this phone at once; the server erases when it gets the request
  // drop anything still queued for her: no point sending data she has taken back
  for (const item of await queueAll()) if (item.op.op !== "withdraw_consent" && (item.op.code === code || item.op.woman_code === code)) await queueDel(item.id);
  await refreshCounts();
}

export async function recordDelivery(code, { delivery_date, delivery_outcome, birth_weight_kg }) {
  const woman = await womanGet(code);
  const dt = delivery_date || new Date().toISOString();
  const bw = birth_weight_kg ?? null;
  const op = { op: "record_delivery", client_uuid: uuid(), woman_code: code, delivery_date: dt, delivery_outcome: delivery_outcome || "live_birth", birth_weight_kg: bw };
  if (woman) {
    woman.delivery_date = dt;
    woman.delivery_outcome = op.delivery_outcome;
    woman.birth_weight_kg = bw;
    const dueDays = bw != null && bw < 2.0 ? 1 : 3;
    woman.next_visit_due = new Date(Date.now() + dueDays * 86400000).toISOString();
    await womanPut(woman);
  }
  await enqueue(op);
  return op;
}

// ---- replay ------------------------------------------------------------------------------------
export function syncSoon(ms = 300) { clearTimeout(timer); timer = setTimeout(syncNow, ms); }

let syncingRun = null;
export function syncNow() {
  if (!navigator.onLine || !getSession() || isVaultLocked()) return Promise.resolve();
  return (syncingRun ||= doSyncLoop().finally(() => { syncingRun = null; }));
}

async function doSyncLoop() {
  state.syncing = true; emit();
  try {
    while (navigator.onLine && getSession()) {
      const items = (await queueAll()).filter((i) => i.status === "pending");
      if (!items.length) { await refreshFromServer(); break; }
      const batch = items.slice(0, 200);
      const res = await api("/api/sync", { method: "POST", body: { ops: batch.map((i) => i.op) } });
      for (const r of res.results) {
        const item = batch.find((i) => i.id === r.client_uuid);
        if (!item) continue;
        if (r.status === "ok" || r.status === "duplicate") {
          await queueDel(item.id);
          if (item.op.op === "create_woman" && r.data?.code_changed) await renameCode(item.op.code, r.data.code);
        } else {
          item.status = "failed"; item.error = r.detail || r.error; item.errorCode = r.error; item.tries++;
          await queuePut(item);
        }
      }
      await kvSet("lastSync", new Date().toISOString());
      const remaining = (await queueAll()).filter((i) => i.status === "pending");
      if (!remaining.length || batch.length === remaining.length && res.results.every((r) => r.status === "error")) {
        await refreshFromServer();
        break;
      }
    }
  } catch (e) {
    if (!(e instanceof ApiError) || !e.network) console.warn("sync failed", e);
    schedule();
  } finally {
    state.syncing = false;
    await refreshCounts();
  }
}

async function renameCode(oldCode, newCode_) {
  const w = await womanGet(oldCode);
  if (w) { await womanDel(oldCode); w.code = newCode_; await womanPut(w); }
  for (const item of await queueAll()) if (item.op.woman_code === oldCode) { item.op.woman_code = newCode_; await queuePut(item); }
}

function schedule() {
  clearTimeout(timer);
  const lowData = typeof document !== "undefined" && document.documentElement?.dataset?.lowdata === "1";
  timer = setTimeout(syncNow, lowData ? 60000 : 30000);
} // keep trying while anything is waiting

export async function retryFailed() {
  for (const i of await queueAll()) if (i.status === "failed") { i.status = "pending"; i.error = null; await queuePut(i); }
  await refreshCounts();
  syncSoon(0);
}

export async function importQueueBackup(items) {
  if (!Array.isArray(items)) throw new Error("bad_backup");
  const existing = new Set((await queueAll()).map((x) => x.id));
  let restored = 0;
  for (const row of items) {
    if (!row || typeof row.id !== "string" || !row.op || typeof row.op.op !== "string" || !row.op.client_uuid) continue;
    if (existing.has(row.id)) continue;
    await queuePut({
      id: row.id,
      seq: ++seq,
      op: row.op,
      local: row.local || null,
      status: "pending",
      error: null,
      tries: 0,
      created: row.created || Date.now(),
    });
    existing.add(row.id);
    restored++;
  }
  await refreshCounts();
  if (restored > 0) syncSoon();
  return restored;
}
export async function dismissItem(id) {
  const items = await queueAll();
  const item = items.find((i) => i.id === id);
  if (item?.op.op === "create_woman") await womanDel(item.op.code);
  await queueDel(id);
  await refreshCounts();
}

// Pull the authoritative list from the server and layer anything still waiting on top of it.
let refreshing = null;
export function refreshFromServer() {
  // one refresh at a time; concurrent callers share the same run
  return (refreshing ||= doRefresh().finally(() => { refreshing = null; }));
}
async function doRefresh() {
  if (!navigator.onLine || !getSession() || getSession().user.role !== "asha" || isVaultLocked()) { await refreshCounts(); return; }
  try {
    const existing = await womenAll();
    const lastBoot = existing.length ? await kvGet("lastBootstrapAt") : null;
    const url = lastBoot ? `/api/bootstrap?since=${encodeURIComponent(lastBoot)}` : "/api/bootstrap";
    const data = await api(url);
    await kvSet("villages", data.villages);
    if (data.phc) await kvSet("phcInfo", data.phc);
    const queue = await queueAll();
    const withdrawing = new Set(queue.filter((i) => i.op.op === "withdraw_consent").map((i) => i.op.woman_code));
    const deltaWomen = data.women.filter((w) => !withdrawing.has(w.code)).map((w) => ({ ...w, local: false, visits: w.visits.map((v) => ({ ...v, state: "sent" })) }));
    let serverWomen;
    if (data.incremental && Array.isArray(data.active_codes)) {
      const activeSet = new Set(data.active_codes);
      const mergedMap = new Map();
      for (const w of existing) {
        if (!w.local && activeSet.has(w.code) && !withdrawing.has(w.code)) mergedMap.set(w.code, w);
      }
      for (const w of deltaWomen) mergedMap.set(w.code, w);
      serverWomen = [...mergedMap.values()].sort((a, b) => (a.display_name || "").localeCompare(b.display_name || ""));
    } else {
      serverWomen = deltaWomen;
    }
    const byUuid = new Map(serverWomen.map((w) => [w.client_uuid, w]));
    const byCode = new Map(serverWomen.map((w) => [w.code, w]));
    const local = new Map(existing.map((w) => [w.code, w]));
    for (const item of queue) {
      if (item.op.op === "create_woman" && !byUuid.has(item.op.client_uuid) && local.has(item.op.code)) serverWomen.push(local.get(item.op.code));
    }
    for (const item of queue) {
      if (item.op.op === "record_delivery") {
        const w = byCode.get(item.op.woman_code) || serverWomen.find((x) => x.code === item.op.woman_code);
        if (w) {
          w.delivery_date = item.op.delivery_date;
          w.delivery_outcome = item.op.delivery_outcome;
          w.birth_weight_kg = item.op.birth_weight_kg;
        }
      }
      if (item.op.op !== "create_visit" || !item.local) continue;
      const w = byCode.get(item.op.woman_code) || serverWomen.find((x) => x.code === item.op.woman_code);
      if (w && !w.visits.some((v) => v.client_uuid === item.id)) {
        w.visits = [item.local, ...w.visits];
        w.last_level = item.local.risk.level; w.last_uncertain = item.local.risk.uncertain; w.last_visit_at = item.local.visit_date;
        w.status = item.local.risk.needs_officer ? "Under review" : "Received";
      }
    }
    await womenReplace(serverWomen);
    if (data.server_time) await kvSet("lastBootstrapAt", data.server_time);
    bus.dispatchEvent(new Event("data"));
    await kvSet("lastSync", new Date().toISOString());
  } catch (e) {
    if (!(e instanceof ApiError && e.network)) console.warn("refresh failed", e);
  }
  await refreshCounts();
}

let syncStarted = false;
export function startSync() {
  if (syncStarted) return;
  syncStarted = true;
  window.addEventListener("online", () => { state.online = true; emit(); syncSoon(500); });
  window.addEventListener("offline", () => { state.online = false; emit(); });
  setInterval(() => {
    const lowData = typeof document !== "undefined" && document.documentElement?.dataset?.lowdata === "1";
    if (state.pending && navigator.onLine && (!lowData || Date.now() % 60000 < 30000)) syncNow();
  }, 30000);
  refreshCounts();
  syncSoon(200);
}
