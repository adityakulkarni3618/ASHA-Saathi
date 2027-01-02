// PHC officer / admin views. English only: officers work in English; ASHAs see Marathi/Hindi.
import { api, getSession } from "./api.js";
import { h, clear, riskTile, reasonList, toast, confirmDialog, fmtDateTime, fmtAgo, fmtDate, initTabGlide, withProgress, vitalsSparkline, programChartSvg, slaGaugeSvg } from "./ui.js?v=33";
import { symptomName } from "./i18n.js";
import { subscribeWebPush, unsubscribeWebPush } from "./push.js";

const timers = [];
const cleanups = [];
export const stopTimers = () => {
  while (timers.length) clearInterval(timers.pop());
  while (cleanups.length) { try { cleanups.pop()(); } catch {} }
};
const every = (fn, ms) => timers.push(setInterval(fn, ms));

let audioCtx = null;
function playAlertChime(critical = false) {
  if (localStorage.getItem("officer_sound") === "off") return;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return;
  try {
    audioCtx ||= new AC();
    if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
    const freqs = critical ? [880, 1046.5, 880] : [659.25, 880];
    freqs.forEach((f, idx) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = critical ? "triangle" : "sine";
      osc.frequency.value = f;
      const t0 = audioCtx.currentTime + idx * 0.16;
      gain.gain.setValueAtTime(0.001, t0);
      gain.gain.exponentialRampToValueAtTime(0.14, t0 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.14);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start(t0);
      osc.stop(t0 + 0.15);
    });
  } catch {}
}

function startQueueStream(onSnapshot, onState) {
  const s = getSession();
  if (!s?.token || typeof AbortController === "undefined") return;
  let active = true;
  let ctl = null;

  const connect = async () => {
    while (active) {
      ctl = new AbortController();
      try {
        const res = await fetch("/api/referrals/stream", {
          headers: { Authorization: "Bearer " + s.token, Accept: "text/event-stream" },
          signal: ctl.signal,
        });
        if (!res.ok || !res.body) throw new Error("stream");
        onState(true);
        const reader = res.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        while (active) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const frames = buf.split("\n\n");
          buf = frames.pop() || "";
          for (const frame of frames) {
            const dataLine = frame.split("\n").find((l) => l.startsWith("data:"));
            if (!dataLine) continue;
            try { onSnapshot(JSON.parse(dataLine.slice(5).trim())); } catch {}
          }
        }
      } catch {
        onState(false);
      }
      if (active) await new Promise((r) => setTimeout(r, 4000));
    }
  };
  connect();
  cleanups.push(() => { active = false; ctl?.abort(); });
}

const OUTCOME_LABELS = {
  awaiting_arrival: "Awaiting arrival",
  arrived: "Arrived at PHC",
  treated_phc: "Treated at PHC",
  referred_fru: "Referred to FRU",
  delivered: "Delivered",
  lost_to_followup: "Lost to follow-up",
};
const TRANSPORT_LABELS = {
  none: "Not requested",
  requested: "108 Requested",
  assigned: "Ambulance Assigned",
  en_route: "En Route",
  arrived: "Arrived at Hospital",
};

function liveMinutesLeft(c) {
  if (!c.due_at) return c.minutes_left;
  return Math.floor((new Date(c.due_at).getTime() - Date.now()) / 60000);
}

function slaBadge(c) {
  if (c.status !== "pending") return null;
  const m = liveMinutesLeft(c);
  const cls = c.escalated || m < 0 ? "sla sla-over" : m <= 10 ? "sla sla-soon" : "sla";
  return h("span", { class: cls, dataset: { due: c.due_at || "", esc: c.escalated ? "1" : "0" } },
    c.escalated || m < 0 ? `Overdue ${Math.abs(m)} min · escalated` : `${m} min left`);
}

function trendBadge(tr) {
  if (!tr) return null;
  const parts = [];
  if (tr.bp_sys_delta != null) parts.push(`BP ${tr.prev_bp} (${tr.bp_sys_delta >= 0 ? "+" : ""}${tr.bp_sys_delta}/${tr.bp_dia_delta >= 0 ? "+" : ""}${tr.bp_dia_delta})`);
  if (tr.hb_delta != null) parts.push(`Hb ${tr.prev_hb} (${tr.hb_delta >= 0 ? "+" : ""}${tr.hb_delta})`);
  if (!parts.length) return null;
  return h("p", { class: "note small" }, `Change since ${fmtDate(tr.prev_visit_date)}: ${parts.join(" · ")}`);
}

function trendSparkline(v, history) {
  const pts = [
    ...history.slice().reverse().map((x) => ({
      sys: x.bp ? Number(String(x.bp).split("/")[0]) : null,
      hb: x.hb,
    })),
    { sys: v.bp_sys, hb: v.hb },
  ];
  return vitalsSparkline(pts);
}

function readings(v) {
  const stage = v.visit_type === "pnc" ? ["Postnatal days", v.postpartum_days ?? "–"] : ["Weeks pregnant", v.weeks ?? "–"];
  const prevParts = [
    v.ifa_given ? `IFA ${v.ifa_given} tabs` : null,
    v.calcium_given ? "Calcium" : null,
    v.td_dose ? v.td_dose.toUpperCase() : null,
    v.birth_doses_given?.length ? `Newborn: ${v.birth_doses_given.join(", ").toUpperCase()}` : null,
  ].filter(Boolean);
  const rows = [["Visit type", v.visit_type === "pnc" ? "PNC (Postnatal)" : "ANC (Pregnancy)"], stage, ["Blood pressure", v.bp_sys ? `${v.bp_sys}/${v.bp_dia}` : "not measured"], ["Haemoglobin", v.hb ?? "not measured"],
    ["Danger signs", v.symptoms.length ? v.symptoms.map((s) => symptomName(s, "en")).join(", ") : "none"]];
  if (v.temp_c != null) rows.push(["Temperature", `${v.temp_c} °C`]);
  if (v.pulse != null) rows.push(["Pulse", `${v.pulse} bpm`]);
  if (v.spo2 != null) rows.push(["SpO₂", `${v.spo2}%`]);
  if (v.urine_protein) rows.push(["Urine protein", v.urine_protein]);
  if (v.visit_type === "pnc" && (v.baby_temp_c != null || v.baby_resp_rate != null || v.baby_weight_kg != null || v.kmc_started || v.jaundice_seen || v.immunisations_given?.length)) {
    const nb = [
      v.baby_weight_kg != null ? `${v.baby_weight_kg} kg` : null,
      v.baby_temp_c != null ? `Temp ${v.baby_temp_c}°C` : null,
      v.baby_resp_rate != null ? `RR ${v.baby_resp_rate}/min` : null,
      v.kmc_started ? "KMC started" : null,
      v.jaundice_seen ? "Jaundice seen" : null,
      v.immunisations_given?.length ? `Imm: ${v.immunisations_given.join(", ").toUpperCase()}` : null,
    ].filter(Boolean);
    rows.push(["Newborn check", nb.join(" · ")]);
  }
  if (prevParts.length) rows.push(["Preventive care", prevParts.join(" · ")]);
  if (v.notes) rows.push(["ASHA notes", v.notes]);
  rows.push(["Entered via", v.entered_via + (v.assisted ? " (assisted)" : "")], ["Visit", fmtDateTime(v.visit_date)]);
  return h("dl", { class: "readings" }, rows.map(([k, val]) => [h("dt", null, k), h("dd", null, String(val))]));
}

async function downloadCsv(path, filename) {
  try {
    const res = await api(path, { raw: true });
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.append(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
  } catch (e) {
    toast(e.message || "Export failed", "err");
  }
}

function caseDetail(c, refresh, customPresets = []) {
  const v = c.visit, risk = v.risk;
  const presets = [
    ...customPresets.filter(Boolean),
    "Come to PHC today with MCP card.",
    "Repeat BP after 2 hrs rest.",
    "Start IFA & recheck Hb in 7 days.",
    "Refer directly to FRU / District Hospital.",
  ];
  const note = h("textarea", { class: "input", rows: 3, maxlength: 500, placeholder: "Note (required if you do not refer)", "aria-label": "Decision note" });
  const err = h("p", { class: "error", role: "alert" });
  const decide = async (decision) => {
    err.textContent = "";
    if (decision === "reject" && note.value.trim().length < 3) { err.textContent = "Please write a short reason for not referring."; return; }
    const ok = await confirmDialog({
      title: decision === "approve" ? "Approve referral?" : "Do not refer?",
      body: decision === "approve" ? "The woman and her ASHA will be told to go to the PHC. This sends the referral to the facility." : "The woman and her ASHA will be told no referral is needed now.",
      confirmLabel: decision === "approve" ? "Approve referral" : "Do not refer", danger: decision === "reject" });
    if (!ok) return;
    try { await api(`/api/referrals/${c.id}/decision`, { method: "POST", body: { decision, note: note.value } }); toast(decision === "approve" ? "Referral approved" : "Recorded: no referral", "ok"); refresh(); }
    catch (e) { err.textContent = e.message; if (e.status === 409) refresh(); }
  };

  let outcomeBox = null;
  if (c.status === "approved") {
    const outSel = h("select", { class: "input" },
      ["arrived", "treated_phc", "referred_fru", "delivered", "lost_to_followup"].map((o) =>
        h("option", { value: o, selected: c.outcome === o }, OUTCOME_LABELS[o])));
    const outNote = h("input", { class: "input", placeholder: "Optional outcome note (e.g. admitted / discharged)", value: c.outcome_note || "", maxlength: 500 });
    outcomeBox = h("section", { class: "decision" },
      h("h3", null, "Referral outcome"),
      h("p", { class: "muted small" }, `Current: ${OUTCOME_LABELS[c.outcome || "awaiting_arrival"]}${c.outcome_at ? " · " + fmtDateTime(c.outcome_at) : ""}`),
      h("div", { class: "row" }, outSel, outNote),
      h("button", { class: "btn btn-secondary", onclick: (e) => withProgress(e.currentTarget, async () => {
        try {
          await api(`/api/referrals/${c.id}/outcome`, { method: "POST", body: { outcome: outSel.value, note: outNote.value } });
          toast("Outcome saved", "ok"); refresh();
        } catch (err) { toast(err.message, "err"); }
      }) }, "Save outcome"));
  }

  let transportBox = null;
  if (c.status === "approved" || risk.critical) {
    const ambIn = h("input", { class: "input", placeholder: "108 / Ambulance vehicle ID (optional)", value: c.ambulance_ref || "", maxlength: 80 });
    transportBox = h("section", { class: "decision" },
      h("h3", null, "Ambulance / 108 Transport"),
      h("p", { class: "muted small" }, `Stage: ${TRANSPORT_LABELS[c.transport_status || "none"] || c.transport_status}${c.ambulance_ref ? " · " + c.ambulance_ref : ""}`),
      ambIn,
      h("div", { class: "transport-bar" }, ["requested", "assigned", "en_route", "arrived"].map((st) =>
        h("button", {
          type: "button",
          class: "chip-toggle",
          "aria-pressed": (c.transport_status || "none") === st ? "true" : "false",
          onclick: async () => {
            try {
              await api(`/api/referrals/${c.id}/transport`, { method: "POST", body: { transport_status: st, ambulance_ref: ambIn.value } });
              toast("Transport stage updated", "ok");
              refresh();
            } catch (e) { toast(e.message, "err"); }
          },
        }, TRANSPORT_LABELS[st]))));
  }

  let teleBox = null;
  if (c.status !== "rejected") {
    teleBox = h("section", { class: "decision" },
      h("h3", null, "Teleconsult & FRU Arrival Pass"),
      h("div", { class: "row" },
        c.teleconsult_url ? h("a", { class: "btn btn-secondary", href: c.teleconsult_url, target: "_blank", rel: "noopener noreferrer" }, "🎥 Join Teleconsult") : null,
        h("button", { type: "button", class: "btn btn-quiet", onclick: async () => {
          try {
            await api(`/api/referrals/${c.id}/teleconsult`, { method: "POST", body: {} });
            toast("Teleconsult room ready", "ok");
            refresh();
          } catch (e) { toast(e.message, "err"); }
        } }, c.teleconsult_url ? "↻ New Video Link" : "🎥 Generate Teleconsult Link"),
        c.fru_token ? h("button", { type: "button", class: "btn btn-quiet", onclick: async () => {
          const url = `${location.origin}/#/fru-pass/${c.fru_token}`;
          try { await navigator.clipboard?.writeText(url); toast("Scoped FRU Pass URL copied", "ok"); } catch { toast(url, "ok"); }
        } }, "🔗 Copy FRU Arrival Pass") : null));
  }

  return h("article", { class: "case" },
    h("header", { class: "case-head" },
      h("div", null, h("h2", null, c.woman.display_name),
        h("p", { class: "muted" }, [
          `${c.woman.age} yrs`, c.woman.village || "village n/a", `ASHA ${c.woman.asha}`,
          c.woman.gravida ? `G${c.woman.gravida}` : null, c.woman.high_risk_history ? "HRP history" : null,
          c.woman.blood_group ? (c.woman.rh_negative ? `${c.woman.blood_group} (Rh− Anti-D)` : c.woman.blood_group) : null,
          c.woman.delivery_date ? `Delivered${c.woman.birth_weight_kg ? ` (${c.woman.birth_weight_kg} kg)` : ""}` : null,
          `code ${c.woman.code}`,
        ].filter(Boolean).join(" · "))),
      slaBadge(c)),
    riskTile(risk, { big: true }),
    trendBadge(c.trend),
    trendSparkline(v, c.history),
    h("section", null, h("h3", null, "Why the system flagged this"), reasonList(risk.reasons, "en"),
      h("p", { class: "muted small" }, `Score ${risk.score}/100 · confidence ${risk.confidence}% · engine ${risk.version}`)),
    h("section", null, h("h3", null, "This visit"), readings(v),
      v.attachment_b64 ? h("div", { style: "margin-top:.55rem" }, h("p", { class: "muted small", style: "margin:0 0 .25rem" }, "MCP / Lab Slip Attachment"), h("img", { class: "attach-thumb", src: v.attachment_b64, alt: "MCP/Lab Slip" })) : null),
    c.history.length ? h("section", null, h("h3", null, "Earlier visits"), h("table", { class: "table" }, h("thead", null, h("tr", null, ["Date", "Level", "BP", "Hb"].map((x) => h("th", null, x)))),
      h("tbody", null, c.history.map((x) => h("tr", null, h("td", null, fmtDateTime(x.visit_date)), h("td", null, x.level), h("td", null, x.bp || "–"), h("td", null, x.hb ?? "–")))))) : null,
    c.status === "pending"
      ? h("section", { class: "decision" }, h("h3", null, "Your decision"),
          h("div", { class: "chips", style: "margin-bottom:.5rem" },
            presets.map((preset) =>
              h("button", { type: "button", class: "chip-toggle", onclick: () => { note.value = preset; } }, preset))),
          note, err,
          h("div", { class: "row" }, h("button", { class: "btn btn-primary", onclick: () => decide("approve") }, "Approve referral"), h("button", { class: "btn btn-secondary", onclick: () => decide("reject") }, "Do not refer")),
          h("p", { class: "muted small" }, "Nothing is sent to the facility until you approve."))
      : h("section", null, h("h3", null, c.status === "approved" ? "Referral approved" : "Reviewed, not referred"), h("p", null, c.decision_note || "–"),
          h("p", { class: "muted small" }, `${fmtDateTime(c.decided_at)}${c.external_ref ? " · ref " + c.external_ref : ""}`),
          c.status === "approved" ? h("button", { class: "btn btn-quiet no-print", onclick: () => window.print() }, "Print referral slip") : null),
    transportBox,
    teleBox,
    outcomeBox);
}

export async function fruDesk(ctx) {
  const root = h("section", { class: "page wide" });
  const list = h("div", { class: "stack" }), detail = h("div", { class: "detail" });
  let cases = [], sel = null, query = "";
  const draw = () => {
    const m = cases.filter((c) => !query || (c.woman.display_name + " " + c.woman.code + " " + (c.external_ref || "")).toLowerCase().includes(query.toLowerCase().replace(/-/g, "")));
    clear(list);
    if (!m.length) { list.append(h("p", { class: "empty" }, "No incoming approved referrals for FRU/receiving desk.")); clear(detail); return; }
    if (!sel || !m.find((c) => c.id === sel)) sel = m[0].id;
    m.forEach((c) => {
      const tr = c.transport_status || "none";
      const card = h("div", { class: "card case-card" + (sel === c.id ? " on" : ""), onclick: () => { sel = c.id; draw(); } },
        h("div", { class: "case-row" }, h("strong", null, c.woman.display_name), h("span", { class: "chip ok" }, TRANSPORT_LABELS[tr] || tr)),
        h("span", { class: "muted small" }, [c.woman.village || "n/a", c.external_ref || c.woman.code, OUTCOME_LABELS[c.outcome || "awaiting_arrival"]].join(" · ")),
        (!c.outcome || c.outcome === "awaiting_arrival") ? h("button", {
          type: "button",
          class: "btn btn-secondary",
          style: "margin-top:.35rem;min-height:36px",
          onclick: async (ev) => {
            ev.stopPropagation();
            try {
              await api(`/api/referrals/${c.id}/transport`, { method: "POST", body: { transport_status: "arrived", ambulance_ref: c.ambulance_ref || "" } });
              toast("Patient checked in as Arrived", "ok");
              await load();
            } catch (e) { toast(e.message, "err"); }
          },
        }, "Check In Arrived") : null);
      list.append(card);
    });
    const cur = m.find((c) => c.id === sel);
    clear(detail);
    if (cur) detail.append(caseDetail(cur, load));
  };
  const load = async () => { cases = await api("/api/referrals/fru"); draw(); };
  await load();
  root.append(
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, "CHC / FRU Receiving Desk"),
      h("button", { type: "button", class: "btn btn-quiet", onclick: (e) => withProgress(e.currentTarget, load) }, "↻ Refresh")),
    h("p", { class: "muted" }, "Incoming approved referrals sorted by active ambulance transit stage. Verify code on arrival and log hospital outcomes."),
    h("input", { type: "search", class: "input search-expand", placeholder: "Search incoming woman / code / referral ref", oninput: (e) => { query = e.target.value; draw(); } }),
    h("div", { class: "split" }, list, detail));
  return root;
}

export async function queue(ctx, status = "pending") {
  const root = h("section", { class: "page wide" });
  const list = h("div", { class: "stack" }), detail = h("div", { class: "detail" });
  let cases = [], sel = null, filter = "all", query = "", vilFilter = "", dutyInfo = null;

  const filtered = () => cases.filter((c) => {
    if (filter === "critical" && !c.visit.risk.critical) return false;
    if (filter === "escalated" && !c.escalated) return false;
    if (vilFilter && (c.woman.village || "") !== vilFilter) return false;
    if (query) {
      const hay = `${c.woman.display_name} ${c.woman.code} ${c.woman.village || ""} ${c.woman.asha || ""}`.toLowerCase();
      if (!hay.includes(query.toLowerCase().trim())) return false;
    }
    return true;
  });

  const draw = () => {
    clear(list);
    const items = filtered();
    if (!items.length) list.append(h("p", { class: "empty" }, status === "pending" ? "No matching cases waiting." : "Nothing here yet."));
    items.forEach((c) => list.append(h("button", { class: "card case-card" + (sel === c.id ? " on" : ""), onclick: () => { sel = c.id; draw(); show(); } },
      h("span", { class: "case-main" }, h("strong", null, c.woman.display_name),
        h("span", { class: "muted small" }, `${c.woman.village || ""} · ${c.visit.risk.reasons.find((r) => r.points > 0)?.code.replace(/_/g, " ") || "needs review"}`),
        c.status === "approved" && c.outcome ? h("span", { class: "chip" }, OUTCOME_LABELS[c.outcome] || c.outcome) : null),
      h("span", { class: "case-side" }, riskTile(c.visit.risk), slaBadge(c)))));
  };
  const show = () => { clear(detail); const c = cases.find((x) => x.id === sel); if (c) detail.append(caseDetail(c, load, dutyInfo?.custom_advice || [])); else detail.append(h("p", { class: "empty" }, "Select a case to review.")); };
  async function load() {
    try {
      const [rows, duty] = await Promise.all([
        api("/api/referrals?status=" + status),
        api("/api/phc/duty").catch(() => null),
      ]);
      cases = rows;
      if (duty) { dutyInfo = duty; syncDutyBtn(); }
    } catch (e) { toast(e.message, "err"); return; }
    const vis = filtered();
    const curVil = vilSel.value;
    const uniqVils = [...new Set(cases.map((c) => c.woman.village).filter(Boolean))].sort();
    clear(vilSel).append(h("option", { value: "" }, "All villages"), uniqVils.map((v) => h("option", { value: v, selected: v === curVil }, v)));
    if (!vis.some((c) => c.id === sel)) sel = vis[0]?.id ?? null;
    draw(); show();
  }

  const vilSel = h("select", { class: "input", style: "max-width:170px", "aria-label": "Filter by village", onchange: (e) => { vilFilter = e.target.value; draw(); } },
    h("option", { value: "" }, "All villages"));
  const searchIn = h("input", { type: "search", class: "input search-expand officer-search", placeholder: "Filter by name, code, village, or ASHA", oninput: (e) => { query = e.target.value; draw(); } });
  const filterRow = status === "pending" ? initTabGlide(h("div", { class: "seg" }, [["all", "All"], ["critical", "Critical"], ["escalated", "Escalated"]].map(([k, lbl]) => {
    const b = h("button", { class: "seg-btn" + (filter === k ? " on" : ""), onclick: () => {
      filter = k; filterRow.querySelectorAll(".seg-btn").forEach((x) => x.classList.remove("on")); b.classList.add("on"); draw();
    } }, lbl);
    return b;
  }))) : null;

  const liveChip = status === "pending" ? h("span", { class: "chip" }, "Connecting…") : null;
  let soundOn = localStorage.getItem("officer_sound") !== "off";
  const soundBtn = status === "pending" ? h("button", {
    type: "button",
    class: "btn btn-quiet",
    onclick: () => {
      soundOn = !soundOn;
      localStorage.setItem("officer_sound", soundOn ? "on" : "off");
      soundBtn.textContent = soundOn ? "🔔 Sound: On" : "🔇 Sound: Off";
      if (soundOn) playAlertChime(false);
    },
  }, soundOn ? "🔔 Sound: On" : "🔇 Sound: Off") : null;

  const notifyEnabled = () => typeof Notification !== "undefined" && Notification.permission === "granted" && localStorage.getItem("officer_notify") !== "off";
  const notifyBtn = status === "pending" && typeof Notification !== "undefined" ? h("button", {
    type: "button",
    class: "btn btn-quiet",
    onclick: async () => {
      if (Notification.permission === "default") await Notification.requestPermission().catch(() => {});
      const on = Notification.permission === "granted" && localStorage.getItem("officer_notify") === "off"
        ? (localStorage.setItem("officer_notify", "on"), true)
        : Notification.permission === "granted" ? (localStorage.setItem("officer_notify", "off"), false) : false;
      notifyBtn.textContent = notifyEnabled() ? "🚨 Alerts: On" : "🔕 Alerts: Off";
      if (Notification.permission === "denied") {
        toast("Browser notifications blocked in site settings", "err");
      } else if (on) {
        const pushRes = await subscribeWebPush();
        toast(pushRes.ok ? "Background push & desktop alerts enabled" : "Critical desktop notifications enabled", "ok");
      } else {
        await unsubscribeWebPush();
      }
    },
  }, notifyEnabled() ? "🚨 Alerts: On" : "🔕 Alerts: Off") : null;

  const handoverBtn = status !== "rejected" ? h("button", { class: "btn btn-secondary", onclick: () => downloadCsv("/api/admin/export/handover.csv", "asha-saathi-shift-handover.csv") }, "Shift Handover CSV") : null;
  const dutyBtn = status === "pending" ? h("button", {
    type: "button",
    class: "btn btn-quiet btn-duty-toggle",
    onclick: () => withProgress(dutyBtn, async () => {
      const next = dutyInfo?.duty_status === "away_fru" ? "on_duty" : "away_fru";
      const note = next === "away_fru" ? "Doctor away — escalating urgent cases to FRU / coordinator" : "";
      try {
        dutyInfo = await api("/api/phc/duty", { method: "PATCH", body: { duty_status: next, duty_note: note } });
        syncDutyBtn();
        toast(next === "away_fru" ? "Marked Away: auto-escalating new referrals" : "Marked MO On Duty", next === "away_fru" ? "err" : "ok");
      } catch (e) { toast(e.message, "err"); }
    }),
  }, "🩺 MO On Duty") : null;
  function syncDutyBtn() {
    if (!dutyBtn || !dutyInfo) return;
    const away = dutyInfo.duty_status === "away_fru";
    dutyBtn.textContent = away ? "🚑 Away · FRU" : "🩺 MO On Duty";
    dutyBtn.className = "btn btn-duty-toggle " + (away ? "btn-danger" : "btn-quiet");
  }

  root.append(
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("div", { class: "row", style: "align-items:center;margin:0" },
        h("h1", null, status === "pending" ? "Review queue" : status === "approved" ? "Referred" : "Reviewed, not referred"),
        liveChip),
      h("div", { class: "row", style: "margin:0" },
        dutyBtn,
        status === "pending" ? soundBtn : null,
        notifyBtn,
        handoverBtn,
        status !== "pending" ? h("button", { class: "btn btn-secondary", onclick: () => downloadCsv("/api/admin/export/referrals.csv", "asha-saathi-referrals.csv") }, "Export CSV") : null)),
    h("div", { class: "row" }, searchIn, vilSel, filterRow),
    h("div", { class: "split" }, list, detail),
  );
  await load();
  if (status === "pending") {
    let prevSnap = {
      pending: cases.length,
      critical: cases.filter((c) => c.visit.risk.critical).length,
      escalated: cases.filter((c) => c.escalated).length,
      latest_id: cases.reduce((m, c) => Math.max(m, c.id), 0),
    };
    startQueueStream(
      (snap) => {
        const isNewCritical = snap.critical > prevSnap.critical && snap.latest_id >= prevSnap.latest_id;
        const isNewCase = snap.latest_id > prevSnap.latest_id || snap.pending > prevSnap.pending;
        const isNewEsc = snap.escalated > prevSnap.escalated;
        const changed = JSON.stringify(snap) !== JSON.stringify(prevSnap);
        prevSnap = snap;
        if (!changed) return;
        if (isNewCase || isNewCritical) {
          playAlertChime(isNewCritical);
          toast(isNewCritical ? "CRITICAL referral arrived!" : "New case waiting in review queue", isNewCritical ? "err" : "ok");
          if (isNewCritical && notifyEnabled()) {
            const title = "ASHA Saathi: CRITICAL Referral";
            const opts = { body: "Immediate PHC review required in queue.", tag: "asha-critical", icon: "/icons/icon-192.png" };
            if (navigator.serviceWorker?.ready) {
              navigator.serviceWorker.ready.then((reg) => reg.showNotification(title, opts)).catch(() => { try { new Notification(title, opts); } catch {} });
            } else {
              try { new Notification(title, opts); } catch {}
            }
          }
        } else if (isNewEsc) {
          playAlertChime(false);
          toast("Referral escalated (SLA overdue)", "err");
        }
        const keep = detail.querySelector("textarea")?.value;
        if (!keep) load();
      },
      (ok) => {
        if (!liveChip) return;
        liveChip.textContent = ok ? "● Live" : "Reconnecting…";
        liveChip.className = ok ? "chip ok" : "chip chip-due";
      },
    );
    every(() => { const keep = detail.querySelector("textarea")?.value; if (!keep) load(); }, 20000);
    every(() => {
      document.querySelectorAll(".sla[data-due]").forEach((el) => {
        const due = el.dataset.due;
        if (!due) return;
        const m = Math.floor((new Date(due).getTime() - Date.now()) / 60000);
        const esc = el.dataset.esc === "1";
        el.className = esc || m < 0 ? "sla sla-over" : m <= 10 ? "sla sla-soon" : "sla";
        el.textContent = esc || m < 0 ? `Overdue ${Math.abs(m)} min · escalated` : `${m} min left`;
      });
    }, 15000);
  }
  return root;
}

export async function watchlist(ctx) {
  const [w, roster] = await Promise.all([api("/api/watchlist"), api("/api/phc/ashas")]);
  const ashas = roster.ashas || [];
  const villages = roster.villages || [];
  const fromSel = h("select", { class: "input" }, ashas.map((a) => h("option", { value: a.id }, `${a.full_name} (${a.username})${a.active ? "" : " [Disabled]"}`)));
  const toSel = h("select", { class: "input" }, ashas.filter((a) => a.active).map((a) => h("option", { value: a.id }, `${a.full_name} (${a.username})`)));
  const vilSel = h("select", { class: "input" }, h("option", { value: "" }, "All villages"), villages.map((v) => h("option", { value: v.id }, v.name)));
  return h("section", { class: "page wide" },
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, "Watchlist"),
      ctx ? h("button", { type: "button", class: "btn btn-secondary", onclick: (e) => withProgress(e.currentTarget, () => ctx.render()) }, "↻ Refresh") : null),
    h("p", { class: "muted" }, "At 'Watch' level: not in the review queue, but due for a revisit within 7 days."),
    w.length ? h("table", { class: "table" }, h("thead", null, h("tr", null, ["Name", "Village", "Age", "Last visit", "Next due", "Code"].map((x) => h("th", null, x)))),
      h("tbody", null, w.map((x) => h("tr", null, h("td", null, x.display_name), h("td", null, x.village || "–"), h("td", null, x.age), h("td", null, fmtAgo(x.last_visit_at)),
        h("td", { class: x.overdue_days ? "error" : "" }, x.overdue_days ? `Overdue ${x.overdue_days}d` : fmtDate(x.next_visit_due)), h("td", null, x.code))))) : h("p", { class: "empty" }, "No one on the watchlist."),
    ashas.length >= 2 ? h("div", { class: "card", style: "flex-direction:column;align-items:stretch;margin-top:1rem" },
      h("h2", { style: "margin:0 0 .35rem" }, "ASHA Leave / Village Reassignment"),
      h("p", { class: "muted small", style: "margin:0 0 .5rem" }, "Temporarily transfer women (all or one village) to a covering ASHA with audit logging."),
      h("div", { class: "row" }, fromSel, toSel, vilSel, h("button", { type: "button", class: "btn btn-secondary", onclick: async () => {
        try {
          const r = await api("/api/admin/reassign", { method: "POST", body: {
            from_asha_id: Number(fromSel.value), to_asha_id: Number(toSel.value),
            village_id: vilSel.value ? Number(vilSel.value) : null,
          } });
          toast(`Reassigned ${r.reassigned} women`, "ok");
          ctx.render();
        } catch (e) { toast(e.message, "err"); }
      } }, "Reassign Cohort"))) : null);
}

export async function auditView() {
  const actSel = h("select", { class: "input" }, [
    ["", "All actions"], ["visit_recorded", "visit_recorded"], ["referral_opened", "referral_opened"],
    ["referral_approved", "referral_approved"], ["referral_rejected", "referral_rejected"],
    ["referral_escalated", "referral_escalated"], ["referral_outcome", "referral_outcome"],
    ["consent_withdrawn", "consent_withdrawn"], ["login_failed", "login_failed"],
  ].map(([k, lbl]) => h("option", { value: k }, lbl)));
  const roleSel = h("select", { class: "input" }, [
    ["", "All roles"], ["asha", "asha"], ["officer", "officer"], ["admin", "admin"], ["system", "system"],
  ].map(([k, lbl]) => h("option", { value: k }, lbl)));
  const tbody = h("tbody");
  const verLine = h("p", { class: "muted" });

  const load = async () => {
    const qs = new URLSearchParams({ limit: "150" });
    if (actSel.value) qs.set("action", actSel.value);
    if (roleSel.value) qs.set("actor_role", roleSel.value);
    const [rows, ver] = await Promise.all([api("/api/audit?" + qs.toString()), api("/api/audit/verify")]);
    verLine.className = ver.ok ? "ok" : "error";
    verLine.textContent = ver.ok ? `Chain verified: ${ver.checked} entries, none altered.` : `Chain BROKEN at entry ${ver.broken_at}. Investigate immediately.`;
    clear(tbody);
    rows.forEach((r) => tbody.append(h("tr", null, h("td", null, r.id), h("td", null, fmtDateTime(r.ts)), h("td", null, r.actor_role), h("td", null, r.action.replace(/_/g, " ")), h("td", { class: "mono" }, r.ref || "–"), h("td", { class: "mono small" }, JSON.stringify(r.details)))));
  };
  actSel.addEventListener("change", load);
  roleSel.addEventListener("change", load);
  await load();

  return h("section", { class: "page wide" },
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, "Audit trail"),
      h("div", { class: "row", style: "margin:0" },
        h("button", { type: "button", class: "btn btn-quiet", onclick: (e) => withProgress(e.currentTarget, load) }, "↻ Refresh"),
        h("button", { type: "button", class: "btn btn-secondary", onclick: () => downloadCsv("/api/admin/export/audit.csv", "asha-saathi-audit.csv") }, "Export Audit CSV"))),
    verLine,
    h("p", { class: "muted small" }, "Entries hold no names, phone numbers or readings. People appear as pseudonymous references."),
    h("div", { class: "row" }, actSel, roleSel),
    h("table", { class: "table" }, h("thead", null, h("tr", null, ["#", "Time", "Who", "Action", "Subject", "Details"].map((x) => h("th", null, x)))), tbody));
}

export async function stats(ctx) {
  const [s, phcs, series, claims] = await Promise.all([api("/api/stats"), api("/api/stats/phcs"), api("/api/stats/timeseries?days=7"), api("/api/stats/nhm-claims")]);
  const card = (label, value) => h("div", { class: "stat" }, h("strong", null, value ?? "–"), h("span", null, label));
  const l = s.visits_7d_by_level;
  const ch = s.visits_7d_by_channel || {};
  const o = s.outcomes || {};
  return h("section", { class: "page wide" },
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, "Programme at a glance"),
      h("div", { class: "row", style: "margin:0" },
        ctx ? h("button", { type: "button", class: "btn btn-quiet", onclick: (e) => withProgress(e.currentTarget, () => ctx.render()) }, "↻ Refresh") : null,
        h("button", { type: "button", class: "btn btn-secondary", onclick: () => downloadCsv("/api/admin/export/referrals.csv", "asha-saathi-referrals.csv") }, "Download Referrals CSV"),
        h("button", { type: "button", class: "btn btn-secondary", onclick: () => downloadCsv("/api/admin/export/hmis.csv", "asha-saathi-hmis-monthly.csv") }, "HMIS Monthly CSV"),
        h("button", { type: "button", class: "btn btn-quiet", onclick: () => downloadCsv("/api/admin/export/weekly-summary.json", "asha-saathi-weekly-summary.json") }, "Weekly Summary JSON"))),
    h("div", { class: "stats" }, card("Women registered", s.women), card("Overdue revisits", s.overdue_revisits), card("Waiting for review", s.pending), card("Referral decisions", s.decided),
      card("Median minutes to decide", s.median_minutes_to_decision), card("SLA met (%)", s.sla_compliance_pct != null ? `${s.sla_compliance_pct}%` : "–"),
      card("Escalated (no reply in time)", s.escalated_total), card("Consent withdrawals", s.consent_withdrawals)),
    h("div", { class: "split", style: "margin-top:.75rem" },
      programChartSvg(series),
      slaGaugeSvg(s.sla_compliance_pct)),
    h("h2", null, "Visits in the last 7 days"), h("div", { class: "stats" }, card("Low", l.low), card("Watch", l.watch), card("High", l.high)),
    h("h2", null, "Visits by channel (7 days)"), h("div", { class: "stats" }, card("ASHA App", ch.app || 0), card("Voice / Dictation", ch.voice || 0), card("Basic Phone SMS", ch.sms || 0), card("Basic Phone IVR", ch.ivr || 0), card("WhatsApp", ch.whatsapp || 0)),
    h("h2", null, "30-Day NHM & HBNC Claim Activity"),
    h("div", { class: "stats" }, card("ANC Visits (30d)", claims.anc_visits), card("4+ ANC Cohorts", claims.anc4_completed_cohorts), card("HBNC / PNC Visits", claims.hbnc_pnc_visits), card("Deliveries", claims.deliveries_recorded), card("Est. Incentive Tally", `₹${claims.estimated_incentive_inr}`)),
    h("p", { class: "muted small" }, claims.disclaimer),
    Object.keys(o).length ? [h("h2", null, "Referral outcomes"), h("div", { class: "stats" }, Object.entries(o).map(([k, v]) => card(OUTCOME_LABELS[k] || k, v)))] : null,
    phcs.length ? [
      h("h2", null, "PHC & Block Performance"),
      h("table", { class: "table" },
        h("thead", null, h("tr", null, ["PHC", "Block / District", "Women", "Visits (7d)", "High Risk (7d)", "Pending", "Escalated", "SLA %", "Median (min)", "Followed up"].map((x) => h("th", null, x)))),
        h("tbody", null, phcs.map((p) => h("tr", null,
          h("td", null, p.name),
          h("td", null, [p.block, p.district].filter(Boolean).join(" · ") || "–"),
          h("td", null, p.women),
          h("td", null, p.visits_7d),
          h("td", null, p.high_risk_7d),
          h("td", null, p.pending),
          h("td", { class: p.escalated_total ? "error" : "" }, p.escalated_total),
          h("td", null, p.sla_compliance_pct != null ? `${p.sla_compliance_pct}%` : "–"),
          h("td", null, p.median_minutes_to_decision ?? "–"),
          h("td", null, p.arrived_or_treated))))),
    ] : null);
}

export async function outbox(ctx) {
  const rows = await api("/api/outbox");
  return h("section", { class: "page wide" },
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, "SMS outbox"),
      h("button", { class: "btn btn-secondary", onclick: async () => {
        const r = await api("/api/admin/outbox/retry", { method: "POST" });
        toast(`Requeued ${r.requeued}, sent ${r.sent}`, "ok");
        ctx.render();
      } }, "Retry failed SMS")),
    h("p", { class: "muted" }, "Numbers are masked; messages carry no clinical readings."),
    h("table", { class: "table" }, h("thead", null, h("tr", null, ["Time", "To", "Purpose", "Status", "Ref / Error", "Message"].map((x) => h("th", null, x)))),
      h("tbody", null, rows.map((m) => h("tr", null, h("td", null, fmtDateTime(m.at)), h("td", { class: "mono" }, m.to), h("td", null, m.purpose), h("td", null, `${m.status} (${m.attempts})`),
        h("td", { class: "mono small" }, m.last_error || m.provider_ref || "–"), h("td", null, m.body))))));
}

export async function adminView(ctx) {
  const [phcs, villages, users, sys, invites, syncDiag] = await Promise.all([
    api("/api/admin/phcs"), api("/api/admin/villages"), api("/api/admin/users"), api("/api/admin/system"), api("/api/admin/invites"), api("/api/admin/sync-diagnostics"),
  ]);
  const root = h("section", { class: "page wide" });

  const uName = h("input", { class: "input", placeholder: "username (e.g. asha3)" });
  const uFull = h("input", { class: "input", placeholder: "Full name" });
  const uPass = h("input", { class: "input", type: "password", placeholder: "Password (8+ chars)" });
  const uRole = h("select", { class: "input" }, ["asha", "officer", "fru_staff", "admin"].map((r) => h("option", { value: r }, r)));
  const uPhc = h("select", { class: "input" }, h("option", { value: "" }, "All PHCs (Admin / District FRU)"), phcs.map((p) => h("option", { value: p.id }, p.name)));
  const uPhone = h("input", { class: "input", placeholder: "Mobile (for SMS alerts)" });
  const uLang = h("select", { class: "input" }, [["mr", "Marathi"], ["hi", "Hindi"], ["en", "English"]].map(([k, l]) => h("option", { value: k }, l)));
  const uErr = h("p", { class: "error" });

  const vName = h("input", { class: "input", placeholder: "New village name" });
  const vPhc = h("select", { class: "input" }, phcs.map((p) => h("option", { value: p.id }, p.name)));

  const pName = h("input", { class: "input", placeholder: "PHC name" });
  const pBlock = h("input", { class: "input", placeholder: "Block" });
  const pDist = h("input", { class: "input", placeholder: "District" });
  const pCoord = h("input", { class: "input", placeholder: "Block coordinator name" });
  const pPhone = h("input", { class: "input", placeholder: "Coordinator mobile (for SLA alerts)" });
  const pSla = h("input", { class: "input num", type: "number", min: 5, max: 240, placeholder: "SLA mins (default 30)" });
  const pDeskPhone = h("input", { class: "input", placeholder: "PHC emergency/desk phone (e.g. 104)" });
  const pFruName = h("input", { class: "input", placeholder: "Nearest FRU / Hospital name" });
  const pFruPhone = h("input", { class: "input", placeholder: "FRU phone (e.g. 102)" });
  const pHours = h("input", { class: "input", value: "24x7 Labor Room · OPD 09:00–17:00", placeholder: "Working hours" });
  let pBlood = false;
  const probeBox = h("div", { class: "chips", style: "margin:.5rem 0 0" });

  const renderProbeChips = (rep) => {
    clear(probeBox);
    if (!rep) return;
    const mkChip = (label, ok, extra) => h("span", { class: "chip " + (ok ? "ok" : "chip-due") }, `${label}: ${extra}`);
    probeBox.append(
      mkChip("SMS (" + rep.sms.provider + ")", rep.sms.configured && rep.sms.reachable !== false, rep.sms.missing?.length ? "missing " + rep.sms.missing.join(",") : rep.sms.reachable === true ? "reachable" : "ready"),
      mkChip("WhatsApp (" + (rep.whatsapp?.provider || "mock") + ")", (rep.whatsapp?.configured ?? true), rep.whatsapp?.missing?.length ? "missing " + rep.whatsapp.missing.join(",") : "ready"),
      mkChip("PHC (" + rep.phc.provider + ")", rep.phc.configured && rep.phc.reachable !== false, rep.phc.missing?.length ? "missing " + rep.phc.missing.join(",") : rep.phc.reachable === true ? "reachable" : "ready"),
      mkChip("ABDM (" + rep.abdm.provider + ")", rep.abdm.configured && rep.abdm.reachable !== false, rep.abdm.missing?.length ? "missing " + rep.abdm.missing.join(",") : rep.abdm.reachable === true ? "reachable" : "ready"),
      mkChip("Whisper", rep.whisper.installed, rep.whisper.installed ? rep.whisper.model : "not installed"),
    );
  };

  const invRole = h("select", { class: "input" }, [["asha", "asha"], ["officer", "officer"], ["fru_staff", "fru_staff"]].map(([k, l]) => h("option", { value: k }, l)));
  const invPhc = h("select", { class: "input" }, phcs.map((p) => h("option", { value: p.id }, p.name)));
  const invDays = h("select", { class: "input" }, [[1, "1 day"], [7, "7 days"], [30, "30 days"]].map(([k, l]) => h("option", { value: k, selected: k === 7 }, l)));
  const invResult = h("div", { class: "hidden" });

  root.append(
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, "Admin & Operations"),
      h("button", { class: "btn btn-secondary", onclick: async () => {
        const r = await api("/api/sla/run", { method: "POST" });
        toast(`SLA check ran: ${r.escalated} escalated`, "ok");
      } }, "Run SLA Escalation Check")),
    h("h2", null, "System Readiness & Adapters"),
    sys.ephemeral_db_warning ? h("p", { class: "error", role: "alert" }, "Production is running on ephemeral SQLite. Attach managed PostgreSQL (DATABASE_URL) using render.yaml so records survive restarts.") : null,
    h("div", { class: "stats" },
      h("div", { class: "stat" }, h("strong", null, `${sys.version} · ${sys.environment}`), h("span", null, `DB: ${sys.db_dialect} · SLA ${sys.sla_minutes}m`)),
      h("div", { class: "stat" }, h("strong", { class: sys.audit_chain.ok ? "ok" : "error" }, sys.audit_chain.ok ? "Verified" : "BROKEN"), h("span", null, `Audit chain (${sys.audit_chain.checked} entries)`)),
      h("div", { class: "stat" }, h("strong", null, `${sys.adapters.sms} / ${sys.adapters.phc} / ${sys.adapters.abdm} / ${sys.adapters.whatsapp || "mock"}`), h("span", null, "Adapters (SMS / PHC / ABDM / WA)")),
      h("div", { class: "stat" }, h("strong", null, `${sys.outbox.sent} sent · ${sys.outbox.queued} queued`), h("span", null, `Worker: ${sys.background_worker ? "on" : "off"} · Redis: ${sys.redis_configured ? (sys.redis_ok ? "connected" : "fallback") : "memory"} · ML: ${sys.risk_model_present ? "on" : "off"}`)),
      h("div", { class: "stat" }, h("strong", null, String(sys.webauthn_credentials ?? 0)), h("span", null, "Enrolled Biometric Passkeys"))),
    h("div", { class: "row", style: "margin:.6rem 0" },
      h("button", { type: "button", class: "btn btn-secondary", onclick: (e) => withProgress(e.currentTarget, async () => {
        try {
          const rep = await api("/api/admin/adapters/probe?live=true", { method: "POST" });
          renderProbeChips(rep);
          toast("Adapter readiness probe finished", "ok");
        } catch (err) { toast(err.message, "err"); }
      }) }, "🔍 Run Live Adapter Probe"),
      h("button", { type: "button", class: "btn btn-quiet", onclick: (e) => withProgress(e.currentTarget, async () => {
        try {
          const dlt = await api("/api/admin/dlt-check");
          const dlg = h("dialog", { class: "dialog" },
            h("h2", null, "DLT SMS Template Validator"),
            h("p", { class: "small muted" }, `Provider: ${dlt.sms_provider} · Sender: ${dlt.msg91_sender_id || "n/a"} · MSG91 Template ID: ${dlt.msg91_template_configured ? "set" : "not set"}`),
            h("table", { class: "table" },
              h("thead", null, h("tr", null, ["Key", "Lang", "Chars", "Encoding", "Segments", "Valid"].map((x) => h("th", null, x)))),
              h("tbody", null, dlt.templates.map((tRow) => h("tr", null,
                h("td", { class: "mono small" }, tRow.key), h("td", null, tRow.lang), h("td", null, tRow.chars),
                h("td", null, tRow.encoding), h("td", null, tRow.segments), h("td", { class: tRow.ok ? "ok" : "error" }, tRow.ok ? "OK" : "Too long"))))),
            h("button", { type: "button", class: "btn btn-primary", style: "margin-top:.75rem", onclick: () => dlg.close() }, "Close"));
          dlg.addEventListener("close", () => dlg.remove());
          document.body.append(dlg);
          dlg.showModal();
        } catch (err) { toast(err.message, "err"); }
      }) }, "📋 DLT SMS Check")),
    probeBox,
    h("h2", null, "Users (ASHAs, Officers, Admins)"),
    h("div", { class: "card", style: "flex-direction:column;align-items:stretch" },
      h("div", { class: "row" }, uName, uFull, uPass, uRole, uPhc, uPhone, uLang),
      uErr,
      h("button", { class: "btn btn-primary", onclick: async () => {
        uErr.textContent = "";
        try {
          await api("/api/admin/users", { method: "POST", body: {
            username: uName.value, full_name: uFull.value, password: uPass.value, role: uRole.value,
            phc_id: uRole.value === "admin" ? null : (uPhc.value ? Number(uPhc.value) : (uRole.value === "fru_staff" ? null : phcs[0]?.id ?? null)), phone: uPhone.value || null, language: uLang.value,
          } });
          toast("User created", "ok"); ctx.render();
        } catch (e) { uErr.textContent = e.message; }
      } }, "Create user")),
    h("table", { class: "table" },
      h("thead", null, h("tr", null, ["ID", "Username", "Name", "Role", "PHC", "Lang", "Status", "Action"].map((x) => h("th", null, x)))),
      h("tbody", null, users.map((u) => h("tr", null,
        h("td", null, u.id), h("td", { class: "mono" }, u.username), h("td", null, u.full_name), h("td", null, u.role),
        h("td", null, phcs.find((p) => p.id === u.phc_id)?.name || "–"), h("td", null, u.language),
        h("td", { class: u.active ? "ok" : "error" }, u.active ? "Active" : "Disabled"),
        h("td", null, h("div", { class: "row", style: "margin:0;gap:.35rem" },
          h("button", { class: "btn btn-quiet", onclick: async () => {
            try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body: { active: !u.active } }); toast("Updated", "ok"); ctx.render(); }
            catch (e) { toast(e.message, "err"); }
          } }, u.active ? "Disable" : "Enable"),
          h("button", { class: "btn btn-quiet", onclick: async () => {
            try { await api(`/api/admin/users/${u.id}/revoke`, { method: "POST" }); toast(`Revoked active sessions for ${u.username}`, "ok"); }
            catch (e) { toast(e.message, "err"); }
          } }, "Revoke"))))))),
    h("h2", null, "Villages"),
    h("div", { class: "row" }, vName, vPhc, h("button", { class: "btn btn-secondary", onclick: async () => {
      try { await api("/api/admin/villages", { method: "POST", body: { name: vName.value, phc_id: Number(vPhc.value) } }); toast("Village added", "ok"); ctx.render(); }
      catch (e) { toast(e.message, "err"); }
    } }, "Add village")),
    h("div", { class: "chips" }, villages.map((v) => h("span", { class: "chip" }, `${v.name} (PHC #${v.phc_id})`))),
    h("h2", null, "PHCs & Block Coordinators"),
    h("div", { class: "card", style: "flex-direction:column;align-items:stretch" },
      h("div", { class: "row" }, pName, pBlock, pDist, pCoord, pPhone),
      h("div", { class: "row" }, pSla, pDeskPhone, pFruName, pFruPhone, pHours),
      h("label", { class: "choice", style: "margin:.2rem 0 .6rem" }, h("input", { type: "checkbox", onchange: (e) => (pBlood = e.target.checked) }), "24x7 Blood Bank at FRU"),
      h("button", { class: "btn btn-secondary", onclick: async () => {
        try {
          await api("/api/admin/phcs", { method: "POST", body: {
            name: pName.value, block: pBlock.value, district: pDist.value, coordinator_name: pCoord.value, coordinator_phone: pPhone.value || null,
            sla_minutes: pSla.value ? Number(pSla.value) : null, phc_phone: pDeskPhone.value, fru_name: pFruName.value, fru_phone: pFruPhone.value,
            working_hours: pHours.value, blood_bank: pBlood,
          } });
          toast("PHC added", "ok"); ctx.render();
        } catch (e) { toast(e.message, "err"); }
      } }, "Add PHC")),
    h("table", { class: "table" },
      h("thead", null, h("tr", null, ["ID", "PHC", "Block / District", "SLA", "PHC / FRU Phones", "Coordinator", "Action"].map((x) => h("th", null, x)))),
      h("tbody", null, phcs.map((p) => h("tr", null,
        h("td", null, p.id),
        h("td", null, p.name),
        h("td", null, [p.block, p.district].filter(Boolean).join(" · ") || "–"),
        h("td", null, `${p.sla_minutes || sys.sla_minutes}m`),
        h("td", { class: "small" }, [p.phc_phone ? `PHC ${p.phc_phone}` : null, p.fru_phone ? `FRU ${p.fru_phone}` : null, p.blood_bank ? "Blood Bank" : null].filter(Boolean).join(" · ") || "–"),
        h("td", null, (p.coordinator_name || "–") + (p.has_coordinator_phone ? " ✓" : "")),
        h("td", null, h("button", { class: "btn btn-quiet", onclick: () => {
          const cName = h("input", { class: "input", value: p.coordinator_name || "" });
          const cPhone = h("input", { class: "input", placeholder: "New 10-digit mobile (optional)" });
          const cSla = h("input", { class: "input num", type: "number", min: 5, max: 240, value: p.sla_minutes ?? "" });
          const cPhcPhone = h("input", { class: "input", value: p.phc_phone || "" });
          const cFruName = h("input", { class: "input", value: p.fru_name || "" });
          const cFruPhone = h("input", { class: "input", value: p.fru_phone || "" });
          const cHours = h("input", { class: "input", value: p.working_hours || "" });
          const cAdvice = h("textarea", { class: "input", rows: 3, placeholder: "One quick advice template per line", value: (p.custom_advice || []).join("\n") });
          let cBlood = Boolean(p.blood_bank);
          const dlg = h("dialog", { class: "dialog" },
            h("h2", null, `Edit ${p.name}`),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "Coordinator name"), cName),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "Alert phone"), cPhone),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "SLA response window (minutes)"), cSla),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "PHC desk phone"), cPhcPhone),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "Nearest FRU / Hospital"), cFruName),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "FRU phone"), cFruPhone),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "Working hours"), cHours),
            h("label", { class: "field" }, h("span", { class: "field-label" }, "Custom Quick Advice Templates (one per line)"), cAdvice),
            h("label", { class: "choice" }, h("input", { type: "checkbox", checked: cBlood, onchange: (e) => (cBlood = e.target.checked) }), "24x7 Blood Bank at FRU"),
            h("div", { class: "row" },
              h("button", { class: "btn btn-quiet", onclick: () => dlg.close() }, "Cancel"),
              h("button", { class: "btn btn-primary", onclick: async () => {
                const body = {
                  coordinator_name: cName.value,
                  phc_phone: cPhcPhone.value,
                  fru_name: cFruName.value,
                  fru_phone: cFruPhone.value,
                  working_hours: cHours.value,
                  blood_bank: cBlood,
                  custom_advice: cAdvice.value.split("\n").map((s) => s.trim()).filter(Boolean),
                };
                if (cSla.value.trim()) body.sla_minutes = Number(cSla.value);
                if (cPhone.value.trim()) body.coordinator_phone = cPhone.value.trim();
                try { await api(`/api/admin/phcs/${p.id}`, { method: "PATCH", body }); dlg.close(); toast("PHC updated", "ok"); ctx.render(); }
                catch (e) { toast(e.message, "err"); }
              } }, "Save")));
          dlg.addEventListener("close", () => dlg.remove());
          document.body.append(dlg); dlg.showModal();
        } }, "Edit")))))),
    h("h2", null, "PHC Onboarding Invite Codes"),
    h("div", { class: "card", style: "flex-direction:column;align-items:stretch" },
      h("div", { class: "row" }, invRole, invPhc, invDays, h("button", {
        type: "button",
        class: "btn btn-primary",
        onclick: async () => {
          try {
            const res = await api("/api/admin/invites", { method: "POST", body: { role: invRole.value, phc_id: Number(invPhc.value), expires_days: Number(invDays.value) } });
            invResult.className = "invite-banner";
            invResult.textContent = "";
            invResult.append(
              h("div", null, h("span", { class: "small muted" }, "Share once with worker: "), h("strong", { class: "mono" }, res.invite_code)),
              h("button", { type: "button", class: "btn btn-quiet", onclick: async () => {
                try { await navigator.clipboard?.writeText(res.invite_code); toast("Invite code copied", "ok"); } catch {}
              } }, "Copy"));
            toast("Invite code generated", "ok");
          } catch (e) { toast(e.message, "err"); }
        },
      }, "Generate Invite Code")),
      invResult),
    h("table", { class: "table" },
      h("thead", null, h("tr", null, ["ID", "Hint", "Role", "PHC", "Status", "Expires"].map((x) => h("th", null, x)))),
      h("tbody", null, invites.map((inv) => h("tr", null,
        h("td", null, inv.id), h("td", { class: "mono" }, inv.code_hint), h("td", null, inv.role),
        h("td", null, inv.phc_name || `PHC #${inv.phc_id}`),
        h("td", { class: inv.status === "active" ? "ok" : "muted" }, inv.status),
        h("td", null, fmtDate(inv.expires_at)))))),
    h("h2", null, "Offline Sync Batch Diagnostics"),
    h("p", { class: "muted small" }, `SMS Outbox: ${syncDiag.sms_queued} queued · ${syncDiag.sms_failed} failed. Zero patient data shown here.`),
    syncDiag.recent_batches?.length ? h("table", { class: "table" },
      h("thead", null, h("tr", null, ["Time", "ASHA", "Total", "OK", "Dup", "Failed", "First Error"].map((x) => h("th", null, x)))),
      h("tbody", null, syncDiag.recent_batches.slice(0, 20).map((b) => h("tr", null,
        h("td", null, fmtDateTime(b.ts)), h("td", { class: "mono" }, b.username),
        h("td", null, b.total_ops), h("td", { class: "ok" }, b.ok_ops), h("td", null, b.dup_ops),
        h("td", { class: b.failed_ops ? "error" : "" }, b.failed_ops),
        h("td", { class: "mono small" }, b.first_error || "–"))))) : h("p", { class: "empty" }, "No sync batches logged yet."),
  );
  return root;
}

export async function simulatorView() {
  const smsFrom = h("input", { class: "input", value: "9000000001", placeholder: "Sender phone (e.g. 9000000001)" });
  const smsText = h("input", { class: "input", placeholder: "VISIT <CODE> BP 150/100 HB 8.5 WK 34 SYM headache" });
  const smsOut = h("pre", { class: "note mono small", style: "white-space:pre-wrap" }, "Send an SMS command to preview the basic-phone reply.");

  const ivrFrom = h("input", { class: "input", value: "9000000001", placeholder: "Caller phone" });
  const ivrAction = h("select", { class: "input" }, ["welcome", "screen", "status", "withdraw"].map((a) => h("option", { value: a }, a)));
  const ivrCode = h("input", { class: "input", placeholder: "Woman 8-char code (e.g. ABCD2345)" });
  const ivrDigits = h("input", { class: "input", value: "1", placeholder: "DTMF (1=bleed, 2=headache, 8=PNC bleed, 9=newborn)" });
  const ivrConfirm = h("select", { class: "input" }, [["", "Read-back first (no confirm)"], ["1", "1 = Confirm & save"]].map(([v, lbl]) => h("option", { value: v }, lbl)));
  const ivrLang = h("select", { class: "input" }, [["mr", "Marathi"], ["hi", "Hindi"], ["en", "English"]].map(([v, lbl]) => h("option", { value: v }, lbl)));
  const ivrType = h("select", { class: "input" }, [["anc", "ANC (Pregnancy)"], ["pnc", "PNC (Postnatal)"]].map(([v, lbl]) => h("option", { value: v }, lbl)));
  const ivrPncDays = h("input", { class: "input", type: "number", min: 0, max: 42, placeholder: "PNC day (0–42)" });
  const ivrOut = h("pre", { class: "note mono small", style: "white-space:pre-wrap" }, "Trigger an IVR call step to preview voice prompts / TwiML.");

  const waFrom = h("input", { class: "input", value: "9000000001", placeholder: "WhatsApp sender phone" });
  const waText = h("input", { class: "input", value: "HELP", placeholder: "HELP | VISIT <CODE> BP 150/100 | STATUS <CODE>" });
  const waOut = h("pre", { class: "note mono small", style: "white-space:pre-wrap" }, "Send a WhatsApp command to preview the bot reply.");

  return h("section", { class: "page wide" },
    h("h1", null, "Basic-Phone Simulator (SMS, WhatsApp & IVR)"),
    h("p", { class: "muted" }, "Live demo & training console for feature phones and low-bandwidth channels. Uses the real backend pipelines."),
    h("div", { class: "split" },
      h("div", { class: "card", style: "flex-direction:column;align-items:stretch" },
        h("h2", null, "SMS Gateway"),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "From phone"), smsFrom),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "Message"), smsText),
        h("div", { class: "chips" },
          [["VISIT (High BP)", "VISIT ABCD2345 BP 152/102 HB 8.5 WK 34 SYM headache"], ["VISIT (PNC Day 4)", "VISIT ABCD2345 PNC 4 BP 118/76 HB 10.5"], ["STATUS", "STATUS ABCD2345"], ["WITHDRAW", "WITHDRAW ABCD2345"]].map(([lbl, cmd]) =>
            h("button", { type: "button", class: "chip-toggle", onclick: () => { smsText.value = cmd; } }, lbl))),
        h("button", { class: "btn btn-primary", onclick: async () => {
          try {
            const r = await api("/api/admin/sim/sms", { method: "POST", body: { from: smsFrom.value, text: smsText.value } });
            smsOut.textContent = JSON.stringify(r, null, 2);
          } catch (e) { smsOut.textContent = e.message; }
        } }, "Send simulated SMS"),
        smsOut),
      h("div", { class: "card", style: "flex-direction:column;align-items:stretch" },
        h("h2", null, "IVR Voice Call (DTMF)"),
        h("div", { class: "row" }, ivrFrom, ivrLang),
        h("div", { class: "row" }, ivrAction, ivrCode),
        h("div", { class: "row" }, ivrDigits, ivrConfirm),
        h("div", { class: "row" }, ivrType, ivrPncDays),
        h("div", { class: "row" },
          h("button", { class: "btn btn-primary", onclick: async () => {
            try {
              const r = await api("/api/admin/sim/ivr?format=json", { method: "POST", body: {
                from: ivrFrom.value, action: ivrAction.value, code: ivrCode.value, digits: ivrDigits.value,
                confirm: ivrConfirm.value, lang: ivrLang.value, visit_type: ivrType.value,
                postpartum_days: ivrPncDays.value ? Number(ivrPncDays.value) : null, call_sid: "SIM-" + Date.now(),
              } });
              ivrOut.textContent = JSON.stringify(r, null, 2);
            } catch (e) { ivrOut.textContent = e.message; }
          } }, "Run IVR (JSON)"),
          h("button", { class: "btn btn-secondary", onclick: async () => {
            try {
              const r = await api("/api/admin/sim/ivr?format=twiml", { method: "POST", raw: true, body: {
                from: ivrFrom.value, action: ivrAction.value, code: ivrCode.value, digits: ivrDigits.value,
                confirm: ivrConfirm.value, lang: ivrLang.value, visit_type: ivrType.value,
                postpartum_days: ivrPncDays.value ? Number(ivrPncDays.value) : null, call_sid: "SIM-" + Date.now(),
              } });
              ivrOut.textContent = await r.text();
            } catch (e) { ivrOut.textContent = e.message; }
          } }, "Preview TwiML XML")),
        ivrOut)),
    h("div", { class: "card", style: "flex-direction:column;align-items:stretch;margin-top:.85rem" },
      h("h2", null, "WhatsApp Bot Channel"),
      h("div", { class: "row" }, waFrom, waText),
      h("button", { class: "btn btn-secondary", onclick: async () => {
        try {
          const r = await api("/api/admin/sim/whatsapp", { method: "POST", body: { from: waFrom.value, text: waText.value } });
          waOut.textContent = JSON.stringify(r, null, 2);
        } catch (e) { waOut.textContent = e.message; }
      } }, "Send WhatsApp Message"),
      waOut));
}
